# Monterra Files – icons and preview pictures (shared cache ~/.cache/thumbnails)
# License: GPL-3.0-or-later
import collections
import glob
import hashlib
import os
import shlex
import shutil
import subprocess
import tempfile
import threading

import cairo

from . import netdrive
from .base import Gdk, GdkPixbuf, Gio, GLib, Gtk, debug, settings
from .model import theme_lookup

CACHE = os.path.join(GLib.get_user_cache_dir(), "thumbnails")
SIZES = (("normal", 128), ("large", 256), ("x-large", 512), ("xx-large", 1024))


class IconCache:
    """Icons as cairo surfaces in the exact size, sharp on HiDPI."""

    def __init__(self):
        self.cache = {}
        self.theme = None

    def _hook(self):
        self.theme = Gtk.IconTheme.get_default()
        self.theme.connect("changed", lambda *_a: self.cache.clear())

    def get(self, gicon, size, scale):
        if self.theme is None:
            self._hook()
        key = (gicon.to_string() or id(gicon), size, scale)
        s = self.cache.get(key)
        if s is None:
            s = self._load(gicon, size, scale)
            if len(self.cache) > 1500:
                self.cache.clear()
            self.cache[key] = s
        return s

    def _load(self, gicon, size, scale):
        for ic in (gicon, Gio.ThemedIcon.new("text-x-generic")):
            info = theme_lookup(ic, size, scale)
            if info:
                try:
                    return info.load_surface(None)
                except GLib.Error:
                    pass
        return cairo.ImageSurface(cairo.Format.ARGB32, size * scale, size * scale)

    def named(self, name, size, scale):
        return self.get(Gio.ThemedIcon.new(name), size, scale)


icons = IconCache()


def surface_size(s, scale):
    return s.get_width() / scale, s.get_height() / scale


class Thumbnailers:
    """Programs from /usr/share/thumbnailers"""

    def __init__(self):
        self.by_mime = None

    def _read(self):
        self.by_mime = {}
        dirs = [os.path.join(d, "thumbnailers") for d in [GLib.get_user_data_dir()] + GLib.get_system_data_dirs()]
        for d in reversed(dirs):
            for p in glob.glob(os.path.join(glob.escape(d), "*.thumbnailer")):
                kf = GLib.KeyFile()
                try:
                    kf.load_from_file(p, GLib.KeyFileFlags.NONE)
                    ex = kf.get_string("Thumbnailer Entry", "Exec")
                    mimes = kf.get_string("Thumbnailer Entry", "MimeType").split(";")
                    argv = shlex.split(ex)
                except (GLib.Error, ValueError):
                    continue
                try:
                    t = kf.get_string("Thumbnailer Entry", "TryExec")
                except GLib.Error:
                    t = argv[0]
                if not shutil.which(t):
                    continue
                for m in mimes:
                    if m:
                        self.by_mime[m.strip()] = argv

    def find(self, ctype):
        if self.by_mime is None:
            self._read()
        return self.by_mime.get(ctype)


thumbnailers = Thumbnailers()
_pixbuf_mimes = None


def pixbuf_can(ctype):
    global _pixbuf_mimes
    if _pixbuf_mimes is None:
        _pixbuf_mimes = {m for f in GdkPixbuf.Pixbuf.get_formats() for m in f.get_mime_types()}
    return ctype in _pixbuf_mimes


def load_scaled(path, w, h):
    """Picture scaled into w × h (never enlarged), turned the right way up. Runs in a thread."""
    fmt, iw, ih = GdkPixbuf.Pixbuf.get_file_info(path)
    if fmt is not None and iw * ih > 400_000_000:
        raise ValueError("picture too large")
    if fmt is not None and not fmt.is_scalable() and iw <= w and ih <= h:
        pb = GdkPixbuf.Pixbuf.new_from_file(path)
    else:
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, w, h, True)
    return pb.apply_embedded_orientation() or pb


def make_thumbnail(item_uri, path, mtime, ctype, bucket, size):
    """Creates and stores a preview. Returns the pixbuf or None."""
    name = hashlib.md5(item_uri.encode()).hexdigest() + ".png"
    out = os.path.join(CACHE, bucket, name)
    pb = None
    ext = thumbnailers.find(ctype)
    try:
        if pixbuf_can(ctype):
            pb = load_scaled(path, size, size)
        elif ext:
            fd, tmp = tempfile.mkstemp(suffix=".png", prefix="monterra-files-")
            os.close(fd)
            try:
                sub = {"%u": item_uri, "%i": path, "%o": tmp, "%s": str(size)}
                argv = []
                for a in ext:
                    for k, v in sub.items():
                        a = a.replace(k, v)
                    argv.append(a)
                subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=40, preexec_fn=lambda: os.nice(10))
                if os.path.getsize(tmp):
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(tmp, size, size, True)
            finally:
                os.unlink(tmp)
    except (GLib.Error, OSError, ValueError, subprocess.SubprocessError) as e:
        debug("preview:", path, e)
    try:
        if pb is None:
            out = os.path.join(CACHE, "fail", "monterra-files", name)
        d = CACHE                       # every level only for the user, as the standard asks
        for part in [""] + os.path.relpath(os.path.dirname(out), CACHE).split(os.sep):
            d = os.path.join(d, part) if part else d
            if not os.path.isdir(d):
                os.makedirs(os.path.dirname(d), exist_ok=True)
                try:
                    os.mkdir(d, 0o700)
                except FileExistsError:
                    pass
        tmp = "%s.%d.tmp" % (out, threading.get_ident())
        img = pb or GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 1, 1)
        img.savev(tmp, "png", ["tEXt::Thumb::URI", "tEXt::Thumb::MTime", "tEXt::Software"],
                  [item_uri, str(int(mtime)), "Monterra Files"])
        os.chmod(tmp, 0o600)
        os.replace(tmp, out)
    except (GLib.Error, OSError) as e:
        debug("preview not stored:", e)
    return pb


def cached_thumbnail(item_uri, mtime, bucket):
    p = os.path.join(CACHE, bucket, hashlib.md5(item_uri.encode()).hexdigest() + ".png")
    if not os.path.exists(p):
        return None
    try:
        pb = GdkPixbuf.Pixbuf.new_from_file(p)
    except GLib.Error:
        return None
    m = pb.get_option("tEXt::Thumb::MTime")
    return pb if m is not None and m.split(".")[0] == str(int(mtime)) else None


class Thumbs:
    """Preview pictures. get() answers at once with a surface or None and calls back when a picture is ready."""

    WORKERS = 3

    def __init__(self):
        self.mem = collections.OrderedDict()       # (uri, mtime, px) -> surface or False
        self.bytes = 0
        self.want = collections.OrderedDict()      # newest wish first
        self.cond = threading.Condition()
        self.threads = 0
        self.busy = {}                             # key -> everybody who waits for it

    def possible(self, item):
        if item.is_dir or item.broken or settings["thumbnails"] == "never" or item.size <= 0:
            return False
        if settings["thumbnails"] == "local" and not item.target.is_native():
            return False
        if item.path and not netdrive.usable(item.path):
            return False
        c = item.ctype
        if c.startswith("image/") and item.size > settings["thumb_limit"] * 1_000_000:
            return False
        return (pixbuf_can(c) or thumbnailers.find(c) is not None) and item.path is not None and \
            not item.path.startswith(CACHE)

    def get(self, item, size, scale, cb):
        px = size * scale
        key = (item.target_uri, item.mtime, px)
        s = self.mem.get(key)
        if s is not None:
            self.mem.move_to_end(key)
            return s or None
        if not self.possible(item):
            return None
        with self.cond:
            if key in self.busy:
                self.busy[key].add(cb)
            else:                                  # the same picture can be shown in two places
                self.want[key] = (item, size, scale, self.want[key][3] | {cb} if key in self.want else {cb})
                self.want.move_to_end(key)
                while len(self.want) > 600:
                    self.want.popitem(last=False)
                if self.threads < self.WORKERS:
                    self.threads += 1
                    threading.Thread(target=self._run, daemon=True).start()
                self.cond.notify()
        return None

    def _run(self):
        while True:
            with self.cond:
                while not self.want:
                    self.cond.wait()
                key, (item, size, scale, cbs) = self.want.popitem(last=True)
                self.busy[key] = cbs
            pb = None
            try:
                pb = self._make(item, size * scale)
            except Exception as e:      # one broken file must not stop the previews
                debug("preview:", e)
            GLib.idle_add(self._done, key, pb, scale)

    def _make(self, item, px):
        uri, path = item.target_uri, item.path
        idx = next((n for n, (_b, s) in enumerate(SIZES) if s >= px), len(SIZES) - 1)
        for b, _s in SIZES[idx:]:
            pb = cached_thumbnail(uri, item.mtime, b)
            if pb:
                break
        else:
            if cached_thumbnail(uri, item.mtime, "fail/monterra-files"):
                return None
            pb = make_thumbnail(uri, path, item.mtime, item.ctype, *SIZES[idx])
        if pb and (pb.get_width() > px or pb.get_height() > px):
            f = min(px / pb.get_width(), px / pb.get_height())
            pb = pb.scale_simple(max(1, round(pb.get_width() * f)), max(1, round(pb.get_height() * f)),
                                 GdkPixbuf.InterpType.BILINEAR)
        return pb

    def _done(self, key, pb, scale):
        with self.cond:
            cbs = self.busy.pop(key)
        s = Gdk.cairo_surface_create_from_pixbuf(pb, scale, None) if pb else False
        self.mem[key] = s
        if s:
            self.bytes += s.get_width() * s.get_height() * 4
        while self.bytes > 96_000_000 and len(self.mem) > 1:
            _k, old = self.mem.popitem(last=False)
            if old:
                self.bytes -= old.get_width() * old.get_height() * 4
        for cb in cbs:
            cb()
        return False


thumbs = Thumbs()


def item_surface(item, size, scale, cb, preview=True):
    """(surface, is_picture)"""
    if preview:
        s = thumbs.get(item, size, scale, cb)
        if s:
            return s, True
    return icons.get(item.icon, size, scale), False
