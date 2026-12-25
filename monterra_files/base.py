# Monterra Files – shared helpers: settings, translation, formatting, icons
# License: GPL-3.0-or-later
import copy
import json
import locale
import os
import re
import sys
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango  # noqa: E402

from . import netdrive  # noqa: E402

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "monterra-files")

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    pass


def _language():
    for name in GLib.get_language_names():
        if name[:2] in ("de", "es", "en"):
            return name[:2]
        if name == "C":
            break
    return "en"


LANG = _language()
_TEXTS = {}
if LANG != "en":
    try:
        with open(os.path.join(HERE, "lang", LANG + ".json"), encoding="utf-8") as f:
            _TEXTS = json.load(f)
    except (OSError, ValueError):
        pass


def _(s):
    return _TEXTS.get(s) or s


def ngettext(one, many, n):
    return _(one if n == 1 else many) % n


def debug(*args):
    if os.environ.get("MONTERRA_FILES_DEBUG"):
        print("[monterra-files]", *args, file=sys.stderr)


# --------------------------------------------------------------------- settings
DEFAULTS = {
    "view": "grid", "sort": "name", "reverse": False, "folders_first": True, "favorites_first": True,
    "group": "none", "show_hidden": False, "remember_folder_view": True,
    "icon_size": 80, "compact_size": 24, "list_size": 24, "item_info": False,
    "columns": ["mtime", "size", "type"], "column_widths": {},
    "glass_side": 0, "glass_main": 10, "glass_menu": 25,
    "sidebar": True, "sidebar_mode": "places", "sidebar_width": 216, "sidebar_collapsed": [],
    "sidebar_hidden": [], "pathbar": True, "statusbar": True, "preview": False, "menubar": False,
    "dual_vertical": False, "start_dual": False, "last_tabs": [],
    "start": "home", "single_click": False, "slow_click_rename": True, "tooltips": True,
    "confirm_trash": False, "confirm_delete": True, "show_delete": True,
    "exec_text": "ask", "thumbnails": "local", "thumb_limit": 512, "item_counts": "local",
    "date_format": "relative", "si_units": True, "new_folder_tab_end": False,
    "parallel": False, "disabled_actions": [], "tag_names": {},
    "tagged": [], "servers": [], "width": 1080, "height": 680, "maximized": False,
    "folders": {}, "recent_dests": [], "search_case": False, "search_regex": False,
    "terminal": "",
}


class Settings:
    """One small JSON file; written half a second after the last change."""

    def __init__(self):
        self.path = os.path.join(CONFIG_DIR, "settings.json")
        self.data = copy.deepcopy(DEFAULTS)      # lists are changed in place
        self._timer = 0
        self._listeners = []
        try:
            with open(self.path, encoding="utf-8") as f:
                stored = json.load(f)
            for k, v in stored.items():
                if k in DEFAULTS and (isinstance(v, type(DEFAULTS[k])) or
                                      (isinstance(v, (int, float)) and isinstance(DEFAULTS[k], (int, float)))):
                    self.data[k] = v
        except FileNotFoundError:
            self._import_nemo()
        except (OSError, ValueError, AttributeError):
            pass

    def _import_nemo(self):
        """First start: take over the basic habits from the existing file manager."""
        src = Gio.SettingsSchemaSource.get_default()
        if not src or not src.lookup("org.nemo.preferences", True):
            return
        g = Gio.Settings.new("org.nemo.preferences")
        keys = set(g.list_keys())
        if "show-hidden-files" in keys:
            self.data["show_hidden"] = g.get_boolean("show-hidden-files")
        if "sort-directories-first" in keys:
            self.data["folders_first"] = g.get_boolean("sort-directories-first")
        if "click-policy" in keys:
            self.data["single_click"] = g.get_string("click-policy") == "single"

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        if self.data.get(k) == v and not isinstance(v, (dict, list)):
            return
        self.data[k] = v
        self.touch()
        for fn in list(self._listeners):
            fn(k)

    def touch(self):
        if not self._timer:
            self._timer = GLib.timeout_add(500, self.save)

    def listen(self, fn):
        self._listeners.append(fn)

    def unlisten(self, fn):
        if fn in self._listeners:
            self._listeners.remove(fn)

    def save(self):
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = 0
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({k: v for k, v in self.data.items() if v != DEFAULTS[k]}, f, indent=1, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as e:
            debug("settings:", e)
        return False

    # view settings of a single folder
    def folder(self, uri):
        return self.data["folders"].get(uri, {}) if self.data["remember_folder_view"] else {}

    def set_folder(self, uri, **kw):
        if not self.data["remember_folder_view"]:
            return
        f = self.data["folders"]
        entry = f.pop(uri, {})
        entry.update(kw)
        f[uri] = entry
        while len(f) > 400:
            f.pop(next(iter(f)))
        self.touch()


settings = Settings()


# --------------------------------------------------------------------- formatting
def fmt_size(n):
    if n is None or n < 0:
        return "–"
    return GLib.format_size_full(n, GLib.FormatSizeFlags.DEFAULT if settings["si_units"]
                                 else GLib.FormatSizeFlags.IEC_UNITS)


def local_time(ts):
    """GLib.DateTime, or None when there is no date or a damaged one"""
    try:
        return GLib.DateTime.new_from_unix_local(int(ts)) if ts else None
    except (TypeError, OverflowError):
        return None


def fmt_date(ts, style=None):
    d = local_time(ts)
    if d is None:
        return "–"
    style = style or settings["date_format"]
    if style == "iso":
        return d.format("%Y-%m-%d %H:%M")
    if style == "locale":
        return d.format("%x, %R")
    if style == "relative":
        now = GLib.DateTime.new_now_local()
        a = (now.get_year(), now.get_day_of_year())
        if (d.get_year(), d.get_day_of_year()) == a:
            return _("Today, %s") % d.format("%H:%M")
        y = now.add_days(-1)
        if (d.get_year(), d.get_day_of_year()) == (y.get_year(), y.get_day_of_year()):
            return _("Yesterday, %s") % d.format("%H:%M")
    return d.format({"de": "%-d. %b %Y, %H:%M", "es": "%-d %b %Y, %H:%M"}.get(LANG, "%b %-d, %Y, %H:%M"))


def fmt_duration(sec):
    sec = int(sec)
    if sec < 60:
        return ngettext("%d second", "%d seconds", max(1, sec))
    if sec < 3600:
        return ngettext("%d minute", "%d minutes", round(sec / 60))
    return _("%d h %d min") % (sec // 3600, sec % 3600 // 60)


_num = re.compile(r"(\d+)")


def natural_key(name):
    """Sort key: ignores case, numbers by value (Photo 2 before Photo 10)."""
    parts = _num.split(name.casefold().lstrip("."))
    out = []
    for i, p in enumerate(parts):
        if i % 2:
            out.append((0, int(p) if len(p) < 40 else 0, p))
        elif p:
            try:
                out.append((1, locale.strxfrm(p), ""))
            except (OSError, ValueError):
                out.append((1, p, ""))
    return tuple((a, b, c) if a == 0 else (a, 0, b) for a, b, c in out)


def split_ext(name):
    """'archive.tar.gz' -> ('archive', '.tar.gz')"""
    low = name.lower()
    for c in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst", ".tar.lz", ".tar.lzma"):
        if low.endswith(c) and len(name) > len(c):
            return name[:-len(c)], name[-len(c):]
    stem, ext = os.path.splitext(name)
    if not stem or len(ext) > 12 or " " in ext:
        return name, ""
    return stem, ext


def xdg_dir(kind):
    p = GLib.get_user_special_dir(kind)
    if p and netdrive.remote(p):
        return p                        # looking could take minutes
    return p if p and os.path.isdir(p) and os.path.realpath(p) != os.path.realpath(GLib.get_home_dir()) else None


# --------------------------------------------------------------------- small widgets
def tidy(menu):
    """Room for check marks only in the menus that have some"""
    items = menu.get_children()
    menu.set_reserve_toggle_size(any(isinstance(i, Gtk.CheckMenuItem) for i in items))
    for i in items:
        if i.get_submenu():
            tidy(i.get_submenu())


def css(widget, *classes):
    c = widget.get_style_context()
    for x in classes:
        c.add_class(x)
    return widget


def label(text="", *classes, xalign=0.0, wrap=False, ellipsize=None, **kw):
    lab = Gtk.Label(label=text, xalign=xalign, **kw)
    if wrap:
        lab.set_line_wrap(True)
        lab.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if ellipsize:
        lab.set_ellipsize(ellipsize)
    return css(lab, *classes)


def sym(name, size=16):
    """Own symbolic icon, coloured by the theme."""
    img = Gtk.Image.new_from_icon_name("monterra-files-%s-symbolic" % name, Gtk.IconSize.MENU)
    img.set_pixel_size(size)
    return img


def icon_button(name, tooltip, cb=None):
    b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False)
    b.add(sym(name))
    b.set_tooltip_text(tooltip)
    b.get_accessible().set_name(tooltip)
    css(b, "mf-tool")
    if cb:
        b.connect("clicked", lambda *_a: cb())
    return b


def clear(box):
    for ch in box.get_children():
        box.remove(ch)
        ch.destroy()


def rgba(text):
    c = Gdk.RGBA()
    c.parse(text)
    return c


def is_dark(widget):
    ok, bg = widget.get_style_context().lookup_color("theme_base_color")
    if not ok:
        fg = widget.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        return fg.red + fg.green + fg.blue > 1.5
    return bg.red + bg.green + bg.blue < 1.5


def theme_color(widget, name, fallback):
    ok, c = widget.get_style_context().lookup_color(name)
    return c if ok else rgba(fallback)


def rounded(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -1.5708, 0)
    cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
    cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
    cr.arc(x + r, y + r, r, 3.1416, 4.7124)
    cr.close_path()


TAGS = [("red", "#FF5F57", "Red"), ("orange", "#FF9F0A", "Orange"), ("yellow", "#FFD60A", "Yellow"),
        ("green", "#30D158", "Green"), ("blue", "#0A84FF", "Blue"), ("purple", "#BF5AF2", "Purple"),
        ("grey", "#98989D", "Grey")]
TAG_COLORS = {k: c for k, c, _n in TAGS}


def tag_name(key):
    return settings["tag_names"].get(key) or _({k: n for k, _c, n in TAGS}.get(key, key))


def error_dialog(parent, title, text=""):
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.ERROR,
                          buttons=Gtk.ButtonsType.CLOSE, text=title)
    if text:
        d.format_secondary_text(text)
    d.connect("response", lambda w, _r: w.destroy())
    d.show()


def confirm(parent, title, text, ok, destructive=True):
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.QUESTION,
                          buttons=Gtk.ButtonsType.NONE, text=title)
    d.format_secondary_text(text)
    d.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
    b = d.add_button(ok, Gtk.ResponseType.OK)
    css(b, "destructive-action" if destructive else "suggested-action")
    d.set_default_response(Gtk.ResponseType.OK)
    r = d.run()
    d.destroy()
    return r == Gtk.ResponseType.OK


def spawn(argv, cwd=None, parent=None, env=None):
    """Start a program independently of the file manager."""
    import subprocess
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=True,
                             stdin=subprocess.DEVNULL)
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, p.pid, lambda *_a: None)
    except (OSError, ValueError) as e:
        error_dialog(parent, _("“%s” could not be started") % argv[0], str(e))


def now():
    return time.monotonic()
