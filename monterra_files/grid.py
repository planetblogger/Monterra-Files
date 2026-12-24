# Monterra Files – icon view, compact view and film strip
# License: GPL-3.0-or-later
#
# One widget draws only what is visible. Even folders with tens of thousands of
# files stay fast, because there is no widget per file.
from gi.repository import GObject, PangoCairo

from .base import Gdk, GLib, Gtk, Pango, TAG_COLORS, css, rgba, rounded, settings, theme_color
from . import dnd, model
from .thumbs import icons, item_surface, surface_size

PAD = 14
HEADER = 38

NO_HYPHENS = Pango.AttrList()               # a hyphen at the line break would look like a part of the name
NO_HYPHENS.insert(Pango.attr_insert_hyphens_new(False))


class GridView(Gtk.DrawingArea, Gtk.Scrollable):
    __gtype_name__ = "MonterraGridView"
    __gproperties__ = {
        "hscroll-policy": (Gtk.ScrollablePolicy, "", "", Gtk.ScrollablePolicy.MINIMUM, GObject.ParamFlags.READWRITE),
        "vscroll-policy": (Gtk.ScrollablePolicy, "", "", Gtk.ScrollablePolicy.MINIMUM, GObject.ParamFlags.READWRITE),
        "hadjustment": (Gtk.Adjustment, "", "", GObject.ParamFlags.READWRITE),
        "vadjustment": (Gtk.Adjustment, "", "", GObject.ParamFlags.READWRITE),
    }

    def __init__(self, tab, mode="grid"):
        super().__init__()
        self.tab, self.mode = tab, mode
        self.icon = 48
        self.items, self.groups, self.index = [], [], {}
        self.sel, self.cursor, self.anchor = set(), None, None
        self.hadj = self.vadj = None
        self._hid = {}
        self.drop_item = None
        self.band = None            # rubber band (x0, y0, x1, y1) in content coordinates
        self.press = None
        self.cols = self.rows = 1
        self.cw = self.ch = 100
        self.total = 0
        self._auto = 0
        self._colors = None
        self._redraw = 0
        css(self, "mf-canvas")
        self.set_can_focus(True)
        self.lit = False                # selection in the accent colour, see Window._focus_moved
        self.set_has_tooltip(True)
        E = Gdk.EventMask
        self.add_events(E.BUTTON_PRESS_MASK | E.BUTTON_RELEASE_MASK | E.POINTER_MOTION_MASK | E.KEY_PRESS_MASK |
                        E.SMOOTH_SCROLL_MASK | E.SCROLL_MASK | E.FOCUS_CHANGE_MASK | E.LEAVE_NOTIFY_MASK)
        dnd.make_source(self)
        self.dest = dnd.Dest(self, self._drop_target, self._drop_mark, tab.drop,
                             hover=lambda i: tab.browse(i.target_uri) if i else None)
        self.root = Gtk.ScrolledWindow()
        self.root.add(self)
        self.root.set_policy(Gtk.PolicyType.NEVER if mode == "grid" else Gtk.PolicyType.AUTOMATIC,
                             Gtk.PolicyType.AUTOMATIC if mode == "grid" else Gtk.PolicyType.NEVER)
        css(self.root, "mf-view")

    # ------------------------------------------------------------ scrolling
    def do_get_property(self, p):
        return {"hadjustment": self.hadj, "vadjustment": self.vadj}.get(p.name, Gtk.ScrollablePolicy.MINIMUM)

    def do_set_property(self, p, v):
        if p.name not in ("hadjustment", "vadjustment"):
            return
        attr = p.name[0] + "adj"
        old = getattr(self, attr)
        if old is not None and attr in self._hid:
            old.disconnect(self._hid.pop(attr))
        setattr(self, attr, v)
        if v is not None:
            self._hid[attr] = v.connect("value-changed", lambda *_a: self.queue_draw())
            self._configure()

    def do_get_border(self):
        return False, Gtk.Border()

    @property
    def horizontal(self):
        return self.mode != "grid"

    @property
    def adj(self):
        return self.hadj if self.horizontal else self.vadj

    def _configure(self):
        if self.hadj is None or self.vadj is None:
            return
        a = self.get_allocation()
        for adj, page, total in ((self.hadj, a.width, self.total if self.horizontal else a.width),
                                 (self.vadj, a.height, a.height if self.horizontal else self.total)):
            total = max(total, page)
            adj.configure(min(adj.get_value(), total - page), 0, total, 60, page * 0.9, page)

    def scroll_to(self, i):
        if i is None or i >= len(self.items) or self.adj is None:
            return
        x, y, w, h = self.rect(i)
        if self.horizontal:
            self.adj.clamp_page(x - PAD, x + w + PAD)
        else:
            top = y - 8 - (HEADER if self.groups and self.groups[0][0] and self._row_in_group(i) == 0 else 0)
            self.adj.clamp_page(top, y + h + 8)

    # ------------------------------------------------------------ layout
    def do_size_allocate(self, a):
        old = self.get_allocation()
        self.set_allocation(a)
        if self.get_realized() and self.get_window():
            self.get_window().move_resize(a.x, a.y, a.width, a.height)
        if (old.width, old.height) != (a.width, a.height) or not self.total:
            first = self._first_visible() if self.items else None
            self.relayout()
            if first is not None and old.width > 1 and self.adj.get_value() > 0:
                x, y, _w, _h = self.rect(first)
                self.adj.set_value(x - PAD if self.horizontal else y - 8)

    def _first_visible(self):
        r = self._visible()
        return r[0] if r else None

    def set_items(self, groups):
        """groups: [(title or None, [items])]"""
        old = self.items
        cur = old[self.cursor].uri if self.cursor is not None and self.cursor < len(old) else None
        anc = old[self.anchor].uri if self.anchor is not None and self.anchor < len(old) else None
        self.groups = [[t, l, 0, 0] for t, l in groups if l]
        self.items = [i for g in self.groups for i in g[1]]
        self.index = {it.uri: n for n, it in enumerate(self.items)}
        i = self.press["i"] if self.press else None
        if i is not None and (i >= len(self.items) or self.items[i].uri != old[i].uri):
            self.press = None               # the pressed file has moved away
        n = len(self.sel)
        self.sel = {u for u in self.sel if u in self.index}
        self.cursor = self.index.get(cur)
        self.anchor = self.index.get(anc)
        self.relayout()
        if n != len(self.sel):
            self.tab.selection_changed()

    def _metrics(self):
        lay = self.create_pango_layout("Xg")
        self.line = lay.get_pixel_size()[1]
        if self.mode == "compact":
            self.ch = max(self.icon, self.line) + 8
            names = sorted(self.items, key=lambda i: len(i.display), reverse=True)[:8]
            w = 0
            for i in names:
                lay.set_text(i.display, -1)
                w = max(w, lay.get_pixel_size()[0])
            self.cw = min(max(w, 90), 320) + self.icon + 30
        elif self.mode == "strip":
            self.cw, self.ch = self.icon + 18, self.icon + 16
        else:
            info = self.line if settings["item_info"] else 0
            self.cw = max(self.icon + 34, 108)
            self.ch = self.icon + 18 + 2 * self.line + info + 8

    def relayout(self):
        for i in self.items:
            i.layout = None
        self._colors = None
        a = self.get_allocation()
        self._metrics()
        if self.mode == "grid":
            w = max(1, a.width - 2 * PAD)
            self.cols = max(1, w // self.cw)
            self.step = w / self.cols
            y, start = 8, 0
            for g in self.groups:
                if g[0]:
                    y += HEADER
                g[2], g[3] = y, start
                y += -(-len(g[1]) // self.cols) * self.ch
                start += len(g[1])
            self.total = y + PAD
        else:
            self.rows = max(1, (a.height - 12) // self.ch) if self.mode == "compact" else 1
            x, start = PAD, 0
            for g in self.groups:
                g[2], g[3] = x, start
                x += -(-len(g[1]) // self.rows) * self.cw
                start += len(g[1])
            self.total = x + PAD
        self._configure()
        self.queue_draw()

    def _group(self, i):
        g = self.groups[0]
        for h in self.groups:
            if h[3] > i:
                break
            g = h
        return g

    def _row_in_group(self, i):
        return (i - self._group(i)[3]) // self.cols

    def rect(self, i):
        g = self._group(i)
        k = i - g[3]
        if self.mode == "grid":
            return int(PAD + (k % self.cols) * self.step), g[2] + (k // self.cols) * self.ch, int(self.step), self.ch
        y = 6 + (k % self.rows) * self.ch
        if self.mode == "strip":
            y = max(0, (self.get_allocated_height() - self.ch) // 2)
        return g[2] + (k // self.rows) * self.cw, y, self.cw, self.ch

    def _visible(self, lo=None, hi=None):
        """Indices in the visible (or given) range."""
        if self.adj is None:
            return []
        if lo is None:
            lo, hi = self.adj.get_value(), self.adj.get_value() + self.adj.get_page_size()
        step, per = (self.ch, self.cols) if self.mode == "grid" else (self.cw, self.rows)
        out = []
        for g in self.groups:
            n = len(g[1])
            a = max(0, int((lo - g[2]) // step)) * per
            b = min(n, (int((hi - g[2]) // step) + 1) * per)
            if a < b:
                out.extend(range(g[3] + a, g[3] + b))
        return out

    def icon_rect(self, i):
        x, y, w, h = self.rect(i)
        if self.mode == "compact":
            return x + 6, y + (h - self.icon) // 2, self.icon, self.icon
        return x + (w - self.icon) // 2, y + 8, self.icon, self.icon

    def label_rect(self, i):
        x, y, w, h = self.rect(i)
        if self.mode == "compact":
            return x + self.icon + 11, y + 2, w - self.icon - 17, h - 4
        _lay, lw, lh = self._layout(self.items[i], w)
        left = (w - lw) // 2 - 6
        if self.items[i].tag:
            left = max(left, 9)             # room for the dot
        return x + left, y + self.icon + 15, lw + 12, lh + 4

    def _layout(self, item, w):
        if item.layout is None:
            lay = self.create_pango_layout(item.display)
            if self.mode == "compact":
                lay.set_width((w - self.icon - 28) * Pango.SCALE)
                lay.set_height(-1)
            else:
                lay.set_width((w - (22 if item.tag else 14)) * Pango.SCALE)     # with room for the dot of the tag
                lay.set_wrap(Pango.WrapMode.WORD_CHAR)
                lay.set_height(-2)
                lay.set_alignment(Pango.Alignment.CENTER)
                lay.set_attributes(NO_HYPHENS)
            lay.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            _ink, log = lay.get_pixel_extents()
            item.layout = (lay, log.width, log.height)
        return item.layout

    # ------------------------------------------------------------ drawing
    def _thumb_ready(self):
        if not self._redraw:
            def fire():
                self._redraw = 0
                self.queue_draw()
                return False
            self._redraw = GLib.timeout_add(40, fire)

    def do_style_updated(self):
        Gtk.DrawingArea.do_style_updated(self)
        self._colors = None
        if self.items:
            self.relayout()

    def colors(self):
        if self._colors is None:
            fg = theme_color(self, "theme_text_color", "#222")
            dim, soft, faint = fg.copy(), fg.copy(), fg.copy()
            dim.alpha, soft.alpha, faint.alpha = 0.6, 0.11, 0.14
            self._colors = {"fg": fg, "dim": dim, "soft": soft, "grey": faint,
                            "acc": theme_color(self, "theme_selected_bg_color", "#007AFF"),
                            "acc_fg": theme_color(self, "theme_selected_fg_color", "#FFF")}
        return self._colors

    def do_draw(self, cr):
        a = self.get_allocation()
        Gtk.render_background(self.get_style_context(), cr, 0, 0, a.width, a.height)
        if self.adj is None:
            return False
        off = self.adj.get_value()
        ox, oy = (int(-off), 0) if self.horizontal else (0, int(-off))
        c = self.colors()
        src = Gdk.cairo_set_source_rgba
        if self.mode == "grid" and self.groups and self.groups[0][0]:
            for n, g in enumerate(self.groups):
                y = g[2] + oy - HEADER
                if -HEADER < y < a.height:
                    lay = self.create_pango_layout(g[0])
                    fd = self.get_style_context().get_font(Gtk.StateFlags.NORMAL).copy()
                    fd.set_weight(Pango.Weight.BOLD)
                    lay.set_font_description(fd)
                    if n:
                        src(cr, c["soft"])
                        cr.rectangle(PAD + 8, y + 5, a.width - 2 * PAD - 16, 1)
                        cr.fill()
                    src(cr, c["dim"])
                    cr.move_to(PAD + 8, y + 14)
                    PangoCairo.show_layout(cr, lay)
        focus = self.lit or self.press is not None
        cut = self.tab.app.cut_uris
        for i in self._visible():
            self._draw_item(cr, i, ox, oy, c, focus, cut)
        if self.band:
            x0, y0, x1, y1 = self.band
            x, y, w, h = min(x0, x1) + ox, min(y0, y1) + oy, abs(x1 - x0), abs(y1 - y0)
            col = c["acc"].copy()
            col.alpha = 0.16
            rounded(cr, x + .5, y + .5, w, h, 4)
            src(cr, col)
            cr.fill_preserve()
            col.alpha = 0.7
            src(cr, col)
            cr.set_line_width(1)
            cr.stroke()
        return False

    def _draw_item(self, cr, i, ox, oy, c, focus, cut):
        it = self.items[i]
        src = Gdk.cairo_set_source_rgba
        scale = self.get_scale_factor()
        selected, dropping = it.uri in self.sel, self.drop_item is it
        x, y, w, h = self.rect(i)
        x, y = x + ox, y + oy
        ix, iy, iw, ih = self.icon_rect(i)
        ix, iy = ix + ox, iy + oy
        dimmed = it.uri in cut or it.hidden
        if self.mode == "compact":
            if selected or dropping:
                rounded(cr, x + 1, y + 1, w - 6, h - 2, 7)
                src(cr, c["acc"] if focus or dropping else c["grey"])
                cr.fill()
        elif selected or dropping:
            rounded(cr, ix - 6, iy - 5, iw + 12, ih + 10, 9)
            if self.mode == "strip" or dropping:
                src(cr, c["acc"] if focus or dropping else c["dim"])
                cr.set_line_width(2.5)
                cr.stroke_preserve()
            src(cr, c["soft"])
            cr.fill()
        surf, pic = item_surface(it, self.icon, scale, self._thumb_ready)
        sw, sh = surface_size(surf, scale)
        sx, sy = ix + (iw - sw) / 2, iy + (ih - sh) / 2
        sx, sy = round(sx * scale) / scale, round(sy * scale) / scale
        cr.save()
        if pic and self.icon > 30:
            rounded(cr, sx, sy, sw, sh, 4)
            cr.clip()
        cr.set_source_surface(surf, sx, sy)
        cr.paint_with_alpha(0.45 if dimmed else 1.0)
        cr.restore()
        if pic and self.icon > 30:
            rounded(cr, sx + .5, sy + .5, sw - 1, sh - 1, 4)
            cr.set_line_width(1)
            src(cr, c["soft"])
            cr.stroke()
        if self.icon >= 32:
            es = 16 if self.icon < 96 else 24 if self.icon < 160 else 32
            for n, name in enumerate(it.emblems[:3]):
                e = icons.named(name, es, scale)
                cr.set_source_surface(e, int(min(sx + sw, ix + iw) - es + 3 - n * (es + 2)), int(sy + sh - es + 3))
                cr.paint()
        if self.mode == "strip":
            return
        lx, ly, lw, lh = self.label_rect(i)
        lx, ly = lx + ox, ly + oy
        lay, tw, th = self._layout(it, w)
        on = focus or dropping
        if self.mode == "compact":
            src(cr, c["acc_fg"] if (selected and on) or dropping else c["dim"] if dimmed else c["fg"])
            cr.move_to(lx, y + (h - th) / 2)
            PangoCairo.show_layout(cr, lay)
            if it.tag:
                self._dot(cr, it, lx + tw + 9, y + h / 2)
            return
        if selected or dropping:
            rounded(cr, lx, ly, lw, lh, 5)
            src(cr, c["acc"] if on else c["grey"])
            cr.fill()
        src(cr, c["acc_fg"] if (selected and on) or dropping else c["dim"] if dimmed else c["fg"])
        cr.move_to(lx + 6 - (lay.get_width() / Pango.SCALE - tw) / 2, ly + 2)
        PangoCairo.show_layout(cr, lay)
        if it.tag:
            self._dot(cr, it, lx - 4, ly + 2 + self.line / 2)
        if settings["item_info"]:
            model.counter.want(it, self._thumb_ready)
            t = it.size_text
            if t != "–":
                il = self.create_pango_layout(t)
                il.set_width((w - 14) * Pango.SCALE)
                il.set_alignment(Pango.Alignment.CENTER)
                il.set_ellipsize(Pango.EllipsizeMode.END)
                fd = self.get_style_context().get_font(Gtk.StateFlags.NORMAL).copy()
                fd.set_size(int(fd.get_size() * 0.9))
                il.set_font_description(fd)
                src(cr, c["dim"])
                cr.move_to(x + 7, ly + lh + 1)
                PangoCairo.show_layout(cr, il)

    def _dot(self, cr, it, x, y):
        cr.arc(x, y, 4.2, 0, 6.2832)
        Gdk.cairo_set_source_rgba(cr, rgba(TAG_COLORS.get(it.tag, "#999")))
        cr.fill()

    # ------------------------------------------------------------ hit test
    def _content(self, x, y):
        off = self.adj.get_value()
        return (x + off, y) if self.horizontal else (x, y + off)

    def item_at(self, x, y, exact=True):
        """Index at window position; exact = only on the icon or the name."""
        cx, cy = self._content(x, y)
        pos = cx if self.horizontal else cy
        for i in self._visible(pos, pos):
            rx, ry, rw, rh = self.rect(i)
            if not (rx <= cx < rx + rw and ry <= cy < ry + rh):
                continue
            if not exact or self.mode == "compact":
                return i
            for r, m in ((self.icon_rect(i), 5), (self.label_rect(i), 2) if self.mode == "grid" else ((0, 0, 0, 0), 0)):
                if r[0] - m <= cx < r[0] + r[2] + m and r[1] - m <= cy < r[1] + r[3] + m:
                    return i
            return None
        return None

    # ------------------------------------------------------------ mouse
    def do_button_press_event(self, ev):
        T = Gdk.EventType
        self.grab_focus()
        M = Gdk.ModifierType
        ctrl, shift = ev.state & M.CONTROL_MASK, ev.state & M.SHIFT_MASK
        i = self.item_at(ev.x, ev.y)
        if ev.button in (8, 9):
            return False
        if ev.type == T.DOUBLE_BUTTON_PRESS:
            if ev.button == 1 and i is not None and not settings["single_click"] and not ctrl and not shift:
                self.press = None
                self.tab.activate([self.items[i]])
            return True
        if ev.type != T.BUTTON_PRESS:
            return True
        self.press = {"x": ev.x, "y": ev.y, "i": i, "button": ev.button, "collapse": False, "drag": False,
                      "was": self.sel == {self.items[i].uri} if i is not None else False, "mods": ctrl or shift}
        if ev.button == 3:
            if i is None:
                self.unselect()
            elif self.items[i].uri not in self.sel:
                self.select_only(i)
            self.press = None
            self.tab.context_menu(ev)
            return True
        if ev.button == 2:
            if i is not None:
                self.tab.activate([self.items[i]], "tab")
            self.press = None
            return True
        if i is None:
            cx, cy = self._content(ev.x, ev.y)
            self.press["base"] = set(self.sel) if ctrl or shift else set()
            self.press["toggle"] = bool(ctrl)
            self.press["c"] = (cx, cy)
            if not ctrl and not shift:
                self.unselect()
            return True
        uri = self.items[i].uri
        if shift and self.anchor is not None:
            self._range(self.anchor, i, add=bool(ctrl))
        elif ctrl:
            self.sel.symmetric_difference_update({uri})
            self.cursor = self.anchor = i
            self._sel_changed()
        elif uri in self.sel:
            self.press["collapse"] = True
            self.cursor = i
        else:
            self.select_only(i)
        return True

    def do_motion_notify_event(self, ev):
        p = self.press
        if p is None:
            if settings["single_click"]:
                hand = self.item_at(ev.x, ev.y) is not None
                self.get_window().set_cursor(Gdk.Cursor.new_from_name(self.get_display(), "pointer") if hand else None)
            return False
        if not ev.state & Gdk.ModifierType.BUTTON1_MASK:
            self._end_band()
            return False
        if p["i"] is None:
            if self.band is None and not self.drag_check_threshold(int(p["x"]), int(p["y"]), int(ev.x), int(ev.y)):
                return True
            self._pointer = (ev.x, ev.y)
            self._band_to(ev.x, ev.y)
            if not self._auto:
                self._auto = GLib.timeout_add(30, self._autoscroll)
        elif self.drag_check_threshold(int(p["x"]), int(p["y"]), int(ev.x), int(ev.y)):
            items = self.selected()
            self.press = None
            if items:
                dnd.begin(self, ev, items, int(p["x"]), int(p["y"]))
        return True

    def do_button_release_event(self, ev):
        p, self.press = self.press, None
        if p is None:
            return False
        if self.band or p["i"] is None:
            self._end_band()
            self.queue_draw()
            return True
        if ev.button == 1 and p["i"] < len(self.items):
            if p["collapse"]:
                self.select_only(p["i"])
            if settings["single_click"] and not p["mods"]:
                self.tab.activate([self.items[p["i"]]])
            elif p["was"] and not p["mods"]:
                r, (cx, cy) = self.label_rect(p["i"]), self._content(ev.x, ev.y)
                if r[0] <= cx < r[0] + r[2] and r[1] <= cy < r[1] + r[3] and self.mode != "strip":
                    self.tab.slow_click(self.items[p["i"]])
        self.queue_draw()
        return True

    def _end_band(self):
        self.band = self.press = None
        if self._auto:
            GLib.source_remove(self._auto)
            self._auto = 0

    def _autoscroll(self):
        if self.band is None:
            self._auto = 0
            return False
        x, y = self._pointer
        pos, page = (x, self.adj.get_page_size()) if self.horizontal else (y, self.adj.get_page_size())
        d = pos if pos < 0 else pos - page if pos > page else 0
        if d:
            self.adj.set_value(self.adj.get_value() + max(-60, min(60, d)))
            self._band_to(x, y)
        return True

    def _band_to(self, x, y):
        cx, cy = self._content(x, y)
        x0, y0 = self.press["c"]
        self.band = (x0, y0, cx, cy)
        lx, hx, ly, hy = min(x0, cx), max(x0, cx), min(y0, cy), max(y0, cy)
        hit = set()
        for i in self._visible(lx, hx) if self.horizontal else self._visible(ly, hy):
            rects = [self.icon_rect(i)] + ([self.label_rect(i)] if self.mode != "strip" else [])
            if any(r[0] < hx and r[0] + r[2] > lx and r[1] < hy and r[1] + r[3] > ly for r in rects):
                hit.add(self.items[i].uri)
                self.cursor = i
        new = self.press["base"] ^ hit if self.press["toggle"] else self.press["base"] | hit
        if new != self.sel:
            self.sel = new
            self._sel_changed()
        self.queue_draw()

    def do_scroll_event(self, ev):
        if ev.state & Gdk.ModifierType.CONTROL_MASK:
            return self.tab.zoom_scroll(ev)
        if self.horizontal:                 # the wheel moves sideways
            ok, dx, dy = ev.get_scroll_deltas()
            if not ok:
                d = ev.get_scroll_direction()[1]
                dy, dx = {Gdk.ScrollDirection.UP: -1, Gdk.ScrollDirection.DOWN: 1}.get(d, 0), 0
            if abs(dy) > abs(dx):
                self.adj.set_value(self.adj.get_value() + dy * 90)
                return True
        return False

    def do_query_tooltip(self, x, y, _keyboard, tip):
        if not settings["tooltips"] or self.press:
            return False
        i = self.item_at(x, y)
        if i is None:
            return False
        tip.set_text(self.tab.tooltip(self.items[i]))
        r = Gdk.Rectangle()
        off = self.adj.get_value()
        rx, ry, r.width, r.height = self.rect(i)
        r.x, r.y = (int(rx - off), ry) if self.horizontal else (rx, int(ry - off))
        tip.set_tip_area(r)
        return True

    # ------------------------------------------------------------ keyboard
    def do_key_press_event(self, ev):
        k = ev.keyval
        M = Gdk.ModifierType
        ctrl, shift = ev.state & M.CONTROL_MASK, ev.state & M.SHIFT_MASK
        if ev.state & M.MOD1_MASK or not self.items:
            return False
        K = Gdk
        n = len(self.items)
        cur = self.cursor
        vis = max(1, int(self.adj.get_page_size() // (self.ch if self.mode == "grid" else self.cw)))
        if self.mode == "grid":
            side, line, per = 1, self.cols, self.cols
        else:
            side, line, per = self.rows, 1, self.rows
        moves = {K.KEY_Left: -side, K.KEY_KP_Left: -side, K.KEY_Right: side, K.KEY_KP_Right: side,
                 K.KEY_Up: -line, K.KEY_KP_Up: -line, K.KEY_Down: line, K.KEY_KP_Down: line,
                 K.KEY_Page_Up: -vis * per, K.KEY_KP_Page_Up: -vis * per,
                 K.KEY_Page_Down: vis * per, K.KEY_KP_Page_Down: vis * per}
        if self.mode == "strip":
            moves[K.KEY_Up] = moves[K.KEY_Down] = 0
        if k in moves:
            if cur is None:
                new = 0
            elif self.mode == "grid" and abs(moves[k]) != 1:
                new = self._vertical(cur, moves[k] // self.cols)
            else:
                new = cur + moves[k]
                if not 0 <= new < n:
                    new = max(0, min(n - 1, new)) if abs(moves[k]) > 1 or self.mode != "compact" else cur
        elif k in (K.KEY_Home, K.KEY_KP_Home):
            new = 0
        elif k in (K.KEY_End, K.KEY_KP_End):
            new = n - 1
        elif k == K.KEY_space and ctrl and cur is not None:
            self.sel.symmetric_difference_update({self.items[cur].uri})
            self._sel_changed()
            return True
        else:
            return False
        if shift:
            if self.anchor is None:
                self.anchor = cur if cur is not None else 0
            self._range(self.anchor, new)
        elif ctrl:
            self.cursor = new
            self.queue_draw()
        else:
            self.select_only(new)
        self.scroll_to(new)
        return True

    def _vertical(self, i, rows):
        """Up and down across group borders, same column."""
        for _n in range(abs(rows)):
            g = self._group(i)
            gi = self.groups.index(g)
            k = i - g[3] + (self.cols if rows > 0 else -self.cols)
            if 0 <= k < len(g[1]):
                i = g[3] + k
            elif rows > 0:
                last_row = (len(g[1]) - 1) // self.cols
                if (i - g[3]) // self.cols < last_row:
                    i = g[3] + len(g[1]) - 1
                elif gi + 1 < len(self.groups):
                    h = self.groups[gi + 1]
                    i = h[3] + min(len(h[1]) - 1, (i - g[3]) % self.cols)
            elif gi:
                h = self.groups[gi - 1]
                r = (len(h[1]) - 1) // self.cols * self.cols
                i = h[3] + min(len(h[1]) - 1, r + (i - g[3]) % self.cols)
        return i

    def set_lit(self, on):
        self.lit = on
        self.queue_draw()

    def do_focus_in_event(self, _ev):
        self.tab.focused()
        return False

    # ------------------------------------------------------------ selection
    def _sel_changed(self):
        self.queue_draw()
        self.tab.selection_changed()

    def _range(self, a, b, add=False):
        new = {self.items[i].uri for i in range(min(a, b), max(a, b) + 1)}
        self.sel = self.sel | new if add else new
        self.cursor = b
        self._sel_changed()

    def select_only(self, i):
        new = {self.items[i].uri}
        self.cursor = self.anchor = i
        if new != self.sel:
            self.sel = new
            self._sel_changed()
        self.queue_draw()

    def unselect(self):
        if self.sel:
            self.sel = set()
            self._sel_changed()

    def selected(self):
        return [i for i in self.items if i.uri in self.sel] if self.sel else []

    def select(self, uris, scroll=True):
        self.sel = {u for u in uris if u in self.index}
        ix = sorted(self.index[u] for u in self.sel)
        if ix:
            self.cursor = self.anchor = ix[0]
            if scroll:
                self.scroll_to(ix[0])
        self._sel_changed()

    def item_rect(self, uri):
        """Rectangle of the name inside the widget, for renaming"""
        i = self.index.get(uri)
        if i is None:
            return None
        self.scroll_to(i)
        x, y, w, h = self.label_rect(i)
        off = int(self.adj.get_value())
        x, y = (x - off, y) if self.horizontal else (x, y - off)
        if self.mode == "grid":
            r = self.rect(i)
            x, w = r[0], r[2]
        return x, y, w, h, self.mode == "grid"

    # ------------------------------------------------------------ drop
    def _drop_target(self, x, y):
        i = self.item_at(x, y)
        if i is not None and self.items[i].is_dir:
            return self.items[i].target_uri, self.items[i]
        return (self.tab.uri, None) if self.tab.can_drop else (None, None)

    def _drop_mark(self, m):
        self.drop_item = m
        self.queue_draw()

    def set_zoom(self, size):
        if size != self.icon:
            self.icon = size
            keep = min((self.index[u] for u in self.sel), default=self._first_visible()) if self.items else None
            self.relayout()
            self.scroll_to(keep)

    def update_items(self):
        self.queue_draw()

    def destroy_view(self):
        self._end_band()
