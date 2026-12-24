# Monterra Files – drag and drop for all views
# License: GPL-3.0-or-later
import cairo
from gi.repository import PangoCairo

from .base import Gdk, Gio, GLib, Gtk, rounded, theme_color
from . import model, netdrive
from .thumbs import icons

URI_LIST = 0
TARGETS = [Gtk.TargetEntry.new("text/uri-list", 0, URI_LIST)]
ACT = Gdk.DragAction
ALL = ACT.COPY | ACT.MOVE | ACT.LINK | ACT.ASK

current = []            # addresses being dragged from one of our own windows
_fs = {}                # address -> file system, only for the length of one drag


def filesystem(uri):
    if uri not in _fs:
        drive = netdrive.remote(Gio.File.new_for_uri(uri).get_path())
        if drive:
            _fs[uri] = drive
            return drive
        try:
            _fs[uri] = Gio.File.new_for_uri(uri).query_info("id::filesystem", 0, None) \
                .get_attribute_string("id::filesystem")
        except GLib.Error:
            _fs[uri] = None
    return _fs[uri]


def begin(widget, event, items, x, y, press_button=1):
    """Starts dragging the items."""
    global current
    uris = [i.target_uri for i in items]
    current = uris
    tl = Gtk.TargetList.new([])
    tl.add_uri_targets(URI_LIST)
    tl.add_text_targets(1)
    ctx = widget.drag_begin_with_coordinates(tl, ALL, press_button, event, x, y)
    if ctx is None:
        current = []
        return
    Gtk.drag_set_icon_surface(ctx, drag_picture(widget, items))


def drag_picture(widget, items):
    scale, size, pad = widget.get_scale_factor(), 48, 10
    s = cairo.ImageSurface(cairo.Format.ARGB32, (size + 2 * pad) * scale, (size + 2 * pad) * scale)
    s.set_device_scale(scale, scale)
    cr = cairo.Context(s)
    for n, it in reversed(list(enumerate(items[:3]))):
        ic = icons.get(it.icon, size - 6, scale)
        cr.set_source_surface(ic, pad + n * 4 - 3, pad + n * 4 - 3)
        cr.paint_with_alpha(1.0 if n == 0 else 0.6)
    if len(items) > 1:
        lay = widget.create_pango_layout(str(len(items)))
        w, h = lay.get_pixel_size()
        bw = max(w + 10, h + 2)
        rounded(cr, size + 2 * pad - bw, 0, bw, h + 2, 99)
        Gdk.cairo_set_source_rgba(cr, theme_color(widget, "theme_selected_bg_color", "#007AFF"))
        cr.fill()
        Gdk.cairo_set_source_rgba(cr, theme_color(widget, "theme_selected_fg_color", "#FFF"))
        cr.move_to(size + 2 * pad - bw + (bw - w) / 2, 1)
        PangoCairo.show_layout(cr, lay)
    s.set_device_offset(-pad * scale, -pad * scale)
    return s


def drag_data_get(_w, _ctx, data, info, _t):
    if info == URI_LIST:
        data.set_uris(current)
    else:
        data.set_text("\n".join(Gio.File.new_for_uri(u).get_parse_name() for u in current), -1)


def drag_end(*_a):
    global current
    current = []
    _fs.clear()


def make_source(widget):
    widget.connect("drag-data-get", drag_data_get)
    widget.connect("drag-end", drag_end)


def pick_action(uris, dest, mods, possible):
    M = Gdk.ModifierType
    ctrl, shift, alt = mods & M.CONTROL_MASK, mods & M.SHIFT_MASK, mods & M.MOD1_MASK
    if dest.startswith((model.TRASH, model.STARRED, model.TAGGED)):
        want = ACT.MOVE if dest.startswith(model.TRASH) else ACT.LINK
    elif alt or mods & M.BUTTON2_MASK:
        want = ACT.ASK
    elif ctrl and shift:
        want = ACT.LINK
    elif ctrl:
        want = ACT.COPY
    elif shift:
        want = ACT.MOVE
    else:
        parents = {u.rstrip("/").rsplit("/", 1)[0] for u in uris[:50]}
        a = filesystem(dest)
        same = a is not None and bool(parents) and all(filesystem(p + "/") == a for p in parents)
        want = ACT.MOVE if same or uris and uris[0].startswith("trash:") else ACT.COPY
    if possible & want:
        return want
    for a in (ACT.COPY, ACT.MOVE, ACT.LINK):
        if possible & a:
            return a
    return ACT(0)


class Dest:
    """target(x, y) -> (address or None, object for the highlight); show(object) draws the highlight;
    drop(uris, address, action)"""

    def __init__(self, widget, target, show, drop, hover=None):
        self.w, self.target, self.show, self.drop, self.hover = widget, target, show, drop, hover
        self.uris = None
        self.pending = False
        self.mark = None
        self.timer = 0
        widget.drag_dest_set(Gtk.DestDefaults(0), TARGETS, ALL)
        widget.connect("drag-motion", self.motion)
        widget.connect("drag-leave", self.leave)
        widget.connect("drag-drop", self.dropped)
        widget.connect("drag-data-received", self.received)

    def _mods(self):
        win = self.w.get_window()
        dev = self.w.get_display().get_default_seat().get_pointer()
        return win.get_device_position(dev)[3] if win and dev else Gdk.ModifierType(0)

    def _set_mark(self, m):
        if m is self.mark:
            return
        self.mark = m
        self.show(m)
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if m is not None and self.hover:
            self.timer = GLib.timeout_add(900, self._hovered)

    def _hovered(self):
        self.timer = 0
        if self.mark is not None:
            self.hover(self.mark)
        return False

    def decide(self, ctx, x, y):
        uri, mark = self.target(x, y)
        uris = current or self.uris
        if uris and uri:
            f = Gio.File.new_for_uri(uri)
            for u in uris:
                s = Gio.File.new_for_uri(u)
                if s.equal(f) or f.has_prefix(s):
                    return None, None, ACT(0)
        if uri is None:
            return None, None, ACT(0)
        act = pick_action(uris or [], uri, self._mods(), ctx.get_actions())
        if act == ACT.MOVE and uris and not uri.startswith(("monterra", "trash:")) and \
                all((p := Gio.File.new_for_uri(u).get_parent()) and p.equal(Gio.File.new_for_uri(uri)) for u in uris):
            return None, None, ACT(0)          # already there
        return uri, mark, act

    def motion(self, w, ctx, x, y, t):
        t_ = w.drag_dest_find_target(ctx, None)
        if t_ is None:
            return False
        if not current and self.uris is None and not self.pending:
            w.drag_get_data(ctx, t_, t)
        _uri, mark, act = self.decide(ctx, x, y)
        self._set_mark(mark)
        Gdk.drag_status(ctx, act, t)
        return True

    def leave(self, *_a):
        self._set_mark(None)
        if not self.pending:
            GLib.idle_add(self._forget)

    def _forget(self):
        if not self.pending:
            self.uris = None
            if not current:
                _fs.clear()
        return False

    def dropped(self, w, ctx, _x, _y, t):
        t_ = w.drag_dest_find_target(ctx, None)
        if t_ is None:
            return False
        self.pending = True
        w.drag_get_data(ctx, t_, t)
        return True

    def received(self, _w, ctx, x, y, data, _info, t):
        self.uris = [u for u in (data.get_uris() or []) if u]
        if not self.pending:
            return
        self.pending = False
        uri, _m, act = self.decide(ctx, x, y)
        self._set_mark(None)
        uris, self.uris = self.uris, None
        ok = bool(uris and uri and act)
        ctx.finish(ok, False, t)
        if ok:
            GLib.idle_add(lambda: self.drop(uris, uri, act) and False)
