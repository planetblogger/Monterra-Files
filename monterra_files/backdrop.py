# Monterra Files – blur behind the transparent window
# License: GPL-3.0-or-later
#
# Cinnamon cannot blur what lies behind a window. So the program does it itself: it puts
# together the desktop picture and the windows below, very small (160 pixels wide), blurs
# that in the background and paints it, enlarged, at the right place of the screen.
# While other windows lie below, it checks every 0.75 seconds whether they have changed;
# the blur is only calculated again when they really did.
# Wayland does not let programs see their position or other windows. There the window is really
# transparent, and the Cinnamon extension in the folder “extension” blurs what lies behind.
import ctypes
import threading
from itertools import accumulate

import cairo

from .base import Gdk, GdkPixbuf, Gio, GLib, debug, rgba

SMALL = 160         # width of the working picture
RADIUS = 3          # fixed strength: about 35 pixels on a screen 1920 pixels wide
EVERY = 750         # ms between two looks at the windows below
HINT = Gdk.WindowTypeHint


def _box(line, r):
    """Moving average over one row of values, the edges repeat"""
    n = len(line)
    s = list(accumulate([line[0]] * (r + 1) + line + [line[-1]] * r))
    d = 2 * r + 1
    return [(s[i + d] - s[i]) // d for i in range(n)]


def blur(raw, w, h, r=RADIUS):
    """Three box filters one after the other are nearly a Gaussian blur. raw: 4 bytes per pixel"""
    out = bytearray(w * h * 4)
    for i in range(3):
        ch = [v * 16 for v in raw[i::4]]
        rows = [ch[y * w:(y + 1) * w] for y in range(h)]
        for _turn in range(2):                       # rows, then columns
            for n, line in enumerate(rows):
                for _p in range(3):
                    line = _box(line, r)
                rows[n] = line
            rows = [list(c) for c in zip(*rows)]
        out[i::4] = bytes(min(255, (v + 8) // 16) for row in rows for v in row)
    return out


def _pixels(s):
    s.flush()
    w, h, stride, raw = s.get_width(), s.get_height(), s.get_stride(), bytes(s.get_data())
    return raw if stride == w * 4 else b"".join(raw[y * stride:y * stride + w * 4] for y in range(h))


def picture(buf, w, h):
    return cairo.ImageSurface.create_for_data(buf, cairo.Format.RGB24, w, h, w * 4)


class Wallpaper:
    """The desktop picture, small, for every screen size"""

    def __init__(self):
        self.gs, self.pics, self.listeners = None, {}, []
        src = Gio.SettingsSchemaSource.get_default()
        for name in ("org.cinnamon.desktop.background", "org.gnome.desktop.background"):
            if src and src.lookup(name, True):
                self.gs = Gio.Settings.new(name)
                self.gs.connect("changed", self._changed)
                break

    def _changed(self, *_a):
        self.pics.clear()
        for fn in list(self.listeners):
            fn()

    def get(self, size):
        if size not in self.pics:
            try:
                self.pics[size] = self._make(size)
            except (GLib.Error, OSError, ValueError, TypeError) as e:
                debug("desktop picture:", e)
                self.pics[size] = None
        return self.pics[size]

    def _make(self, size):
        if self.gs is None:
            return None
        g = self.gs
        uri, how, color = (g.get_string(k) for k in ("picture-uri", "picture-options", "primary-color"))
        (sw, sh), w = size, SMALL
        h = max(1, round(w * sh / sw))
        s = cairo.ImageSurface(cairo.Format.RGB24, w, h)
        cr = cairo.Context(s)
        c = rgba(color or "#000000")
        cr.set_source_rgb(c.red, c.green, c.blue)
        cr.paint()
        path = Gio.File.new_for_uri(uri).get_path() if "://" in uri else uri
        if path and how != "none":
            _f, iw, ih = GdkPixbuf.Pixbuf.get_file_info(path)
            if iw and ih:
                if how == "stretched":
                    fx, fy = w / iw, h / ih
                elif how in ("centered", "wallpaper"):
                    fx = fy = w / sw
                else:
                    fx = fy = (min if how == "scaled" else max)(w / iw, h / ih)
                pw, ph = max(1, round(iw * fx)), max(1, round(ih * fy))
                pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, pw, ph, False)
                Gdk.cairo_set_source_pixbuf(cr, pb, (w - pw) / 2, (h - ph) / 2)
                if how == "wallpaper":
                    cr.get_source().set_extend(cairo.Extend.REPEAT)
                cr.paint()
        return s


_wallpaper = None
_gdk = None


def wallpaper():
    global _wallpaper
    if _wallpaper is None:
        _wallpaper = Wallpaper()
    return _wallpaper


def _hidden(win):
    """Minimised windows can still have contents. Is the state “hidden” set?"""
    global _gdk
    if _gdk is None:
        _gdk = ctypes.CDLL("libgdk-3.so.0")
        _gdk.gdk_atom_intern.restype = ctypes.c_void_p
        _gdk.gdk_atom_intern.argtypes = [ctypes.c_char_p, ctypes.c_int]
        P = ctypes.POINTER
        _gdk.gdk_property_get.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                                          ctypes.c_int, P(ctypes.c_void_p), P(ctypes.c_int), P(ctypes.c_int),
                                          P(ctypes.c_void_p)]
        _gdk.g_free.argtypes = [ctypes.c_void_p]
    atom = _gdk.gdk_atom_intern
    typ, fmt, n, data = ctypes.c_void_p(), ctypes.c_int(), ctypes.c_int(), ctypes.c_void_p()
    if not _gdk.gdk_property_get(hash(win), atom(b"_NET_WM_STATE", 0), atom(b"ATOM", 0), 0, 256, 0, ctypes.byref(typ),
                                 ctypes.byref(fmt), ctypes.byref(n), ctypes.byref(data)) or not data.value:
        return False
    vals = ctypes.cast(data, ctypes.POINTER(ctypes.c_void_p))[:n.value // ctypes.sizeof(ctypes.c_void_p)]
    _gdk.g_free(data)
    return atom(b"_NET_WM_STATE_HIDDEN", 0) in vals


class Backdrop:
    """What lies behind one window"""

    @staticmethod
    def possible(win):
        return "X11" in type(win.get_display()).__name__

    def __init__(self, win, redraw):
        self.win, self.redraw = win, redraw
        self.pics, self.seen, self.busy = {}, {}, set()      # by position and size of the screen
        self.dead = False
        wallpaper().listeners.append(self.look)
        self.timer = GLib.timeout_add(EVERY, self._tick)
        self.soon = 0

    def close(self):
        self.dead = True
        GLib.source_remove(self.timer)
        wallpaper().listeners.remove(self.look)

    def _tick(self):
        self.look()
        return True

    def later(self):
        """After moving or a change of the order of the windows"""
        if not self.soon and not self.dead:
            def go():
                self.soon = 0
                if not self.dead:
                    self.look()
                return False
            self.soon = GLib.timeout_add(80, go)

    def _screens(self):
        w = self.win.get_window()
        if w is None or not w.is_viewable() or w.get_state() & Gdk.WindowState.ICONIFIED:
            return []
        _ok, x, y = w.get_origin()
        a, d = self.win.get_allocation(), self.win.get_display()
        out = []
        for n in range(d.get_n_monitors()):
            g = d.get_monitor(n).get_geometry()
            if g.x < x + a.width and g.y < y + a.height and g.x + g.width > x and g.y + g.height > y:
                out.append((g.x, g.y, g.width, g.height))
        return out

    def _below(self):
        """Windows below ours on this workspace, from bottom to top: [(GdkWindow, x, y, width, height)]"""
        own, screen = self.win.get_window(), self.win.get_screen()
        desk, out = screen.get_current_desktop(), []
        for w in screen.get_window_stack() or []:
            if w.get_xid() == own.get_xid():
                return out
            if not w.is_viewable() or w.get_type_hint() in (HINT.DESKTOP, HINT.DOCK) or \
                    w.get_desktop() not in (desk, 0xffffffff) or _hidden(w):
                continue
            _ok, x, y = w.get_origin()
            _x, _y, ww, wh = w.get_geometry()
            if ww > 1 and wh > 1:
                out.append((w, x, y, ww, wh))
        # menus are never in the list, they lie above everything; a window is not in it yet
        return out if own.get_window_type() == Gdk.WindowType.TEMP else []

    def small(self):
        """The small picture for every screen the window touches: [(screen, pixels, width, height)]"""
        screens, out = self._screens(), []
        if not screens:
            return out
        disp = self.win.get_display()
        disp.error_trap_push()          # windows may vanish at any moment
        try:
            below = self._below()
            for key in screens:
                raw, w, h = self._compose(key, below)
                if raw is not None:
                    out.append((key, raw, w, h))
        except (cairo.Error, GLib.Error, TypeError) as e:
            debug("backdrop:", e)
        finally:
            disp.error_trap_pop_ignored()
        return out

    def look(self):
        """Blurs the picture when something has changed"""
        for key, raw, w, h in self.small():
            if raw != self.seen.get(key) and key not in self.busy:
                self.seen[key] = raw
                self.busy.add(key)
                threading.Thread(target=self._work, args=(key, raw, w, h), daemon=True).start()

    def _compose(self, key, below):
        gx, gy, gw, gh = key
        base = wallpaper().get((gw, gh))
        if base is None:
            return None, 0, 0
        w, h = base.get_width(), base.get_height()
        s = cairo.ImageSurface(cairo.Format.RGB24, w, h)
        cr = cairo.Context(s)
        cr.set_source_surface(base, 0, 0)
        cr.paint()
        hit = [b for b in below if b[1] < gx + gw and b[2] < gy + gh and b[1] + b[3] > gx and b[2] + b[4] > gy]
        if hit:
            # reduced to a quarter on the graphics card, only that is fetched
            q = self.win.get_window().create_similar_surface(cairo.Content.COLOR_ALPHA, max(1, gw // 4), max(1, gh // 4))
            c = cairo.Context(q)
            c.scale(0.25, 0.25)
            for b, x, y, ww, wh in hit:
                Gdk.cairo_set_source_window(c, b, x - gx, y - gy)
                c.get_source().set_filter(cairo.Filter.BILINEAR)
                c.rectangle(x - gx, y - gy, ww, wh)
                c.fill()
            q.flush()
            cr.scale(w / (gw / 4), h / (gh / 4))
            cr.set_source_surface(q, 0, 0)
            cr.get_source().set_filter(cairo.Filter.GOOD)
            cr.paint()
        return _pixels(s), w, h

    def _work(self, key, raw, w, h):
        buf = blur(raw, w, h)

        def done():
            self.busy.discard(key)
            if not self.dead:
                self.pics[key] = picture(buf, w, h)
                self.redraw()
            return False
        GLib.idle_add(done)

    def paint(self, cr, x, y):
        """cr: origin at the screen position x, y"""
        missing = False
        for key in self._screens():
            s = self.pics.get(key)
            if s is None:
                missing = True
                continue
            gx, gy, gw, gh = key
            cr.save()
            cr.rectangle(gx - x, gy - y, gw, gh)
            cr.clip()
            cr.translate(gx - x, gy - y)
            cr.scale(gw / s.get_width(), gh / s.get_height())
            cr.set_source_surface(s, 0, 0)
            cr.get_source().set_filter(cairo.Filter.BILINEAR)
            cr.get_source().set_extend(cairo.Extend.PAD)
            cr.paint()
            cr.restore()
        if missing:
            self.later()
