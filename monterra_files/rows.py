# Monterra Files – list view, column view and gallery
# License: GPL-3.0-or-later
from .base import Gdk, GLib, Gtk, Pango, TAG_COLORS, _, css, rounded, settings, theme_color, tidy
from . import dnd, model
from .grid import GridView
from .preview import BigPreview, InfoPanel
from .thumbs import item_surface


def scroll_back(sw, pos):
    """After GTK has measured the new contents. The view can be closed by then."""
    def go():
        if sw.get_vscrollbar():
            sw.get_vadjustment().set_value(pos)
        return False
    GLib.idle_add(go)


class Head:
    """Title row of a group"""
    is_dir = False
    uri = None

    def __init__(self, title):
        self.title = title


class Rows(Gtk.TreeView):
    """Tree view with rounded selection, dragging and rubber band. Column 0 of the model is the item."""

    def __init__(self, owner, tab, store, zebra=False, arrows=False):
        super().__init__(model=store)
        self.owner, self.tab, self.zebra = owner, tab, zebra
        self.icon = 20
        self.top = []                   # objects of the top level, in the order of the model
        self.index = {}                 # address -> position in it
        self.press = None
        self.drop_path = None
        self.quiet = False              # the selection is being put together
        self.lit = False                # selection in the accent colour, see Window._focus_moved
        self._opened = False            # GTK already took this double click
        self._redraw = 0
        css(self, "mf-rows")
        self.set_enable_search(False)
        self.set_rubber_banding(True)
        self.set_has_tooltip(True)
        self.set_activate_on_single_click(False)
        self.selection = self.get_selection()
        self.selection.set_mode(Gtk.SelectionMode.MULTIPLE)
        self.selection.set_select_function(lambda _s, _m, p, _c, *_a: isinstance(self._object(p), model.FileItem))
        self.name_col = Gtk.TreeViewColumn(_("Name"))
        self.name_col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        self.name_col.set_expand(True)
        self.name_col.set_resizable(not arrows)
        self.name_col.set_min_width(140)
        self.r_icon = Gtk.CellRendererPixbuf(xpad=4)
        self.r_name = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE, xpad=3)
        self.name_col.pack_start(self.r_icon, False)
        self.name_col.pack_start(self.r_name, True)
        self.name_col.set_cell_data_func(self.r_icon, self._icon)
        self.name_col.set_cell_data_func(self.r_name, self._name)
        if arrows:
            r = Gtk.CellRendererText(xpad=8, scale=1.25)
            self.name_col.pack_end(r, False)
            self.name_col.set_cell_data_func(r, self._arrow)
        self.append_column(self.name_col)
        dnd.make_source(self)
        self.dest = dnd.Dest(self, self._drop_target, self._drop_mark, tab.drop, hover=self._drop_hover)
        self.connect("draw", self._draw_rows)
        self.connect("button-press-event", self._press)
        self.connect("button-release-event", self._release)
        self.connect("motion-notify-event", self._motion)
        self.connect("row-activated", self._activated)
        self.connect("key-press-event", self._keys)
        self.connect("query-tooltip", self._tooltip)
        self.connect("focus-in-event", lambda *_a: tab.focused() and False)
        self.connect("scroll-event", lambda _w, ev: tab.zoom_scroll(ev)
                     if ev.state & Gdk.ModifierType.CONTROL_MASK else False)
        self.connect("style-updated", lambda *_a: self.set_icon(self.icon))
        self.connect("destroy", self._free)
        self.set_icon(self.icon)

    def _free(self, *_a):
        """Python cannot see functions that GTK keeps: without this every closed view would stay in memory"""
        for c in {self.name_col, *self.get_columns()}:
            c.clear()
        self.selection.set_select_function(lambda *_a: True)

    def set_lit(self, on):
        self.lit = on
        c = self.get_style_context()
        (c.add_class if on else c.remove_class)("mf-lit")
        self.queue_draw()

    def set_icon(self, size):
        self.icon = size
        h = max(size + 6, self.create_pango_layout("Xg").get_pixel_size()[1] + 9)
        self.r_icon.set_fixed_size(size + 8, h)
        self.r_name.set_fixed_size(-1, h)
        self.columns_autosize()

    # ------------------------------------------------------------ cells
    def _ready(self):
        if not self._redraw:
            def fire():
                self._redraw = 0
                self.queue_draw()
                return False
            self._redraw = GLib.timeout_add(60, fire)

    def _icon(self, _c, r, m, it, *_a):
        o = m[it][0]
        if isinstance(o, model.FileItem):
            r.set_visible(True)
            r.set_property("surface", item_surface(o, self.icon, self.get_scale_factor(), self._ready)[0])
            r.set_sensitive(o.uri not in self.tab.app.cut_uris)
        else:
            r.set_visible(False)

    def _name(self, _c, r, m, it, *_a):
        o = m[it][0]
        if isinstance(o, model.FileItem):
            t = GLib.markup_escape_text(o.display)
            if o.tag:
                t += '  <span foreground="%s">●</span>' % TAG_COLORS.get(o.tag, "#999")
            if o.is_link:
                t += ' <span alpha="55%">↗</span>'
            r.set_property("markup", t)
            r.set_property("sensitive", o.uri not in self.tab.app.cut_uris and not o.hidden)
        elif isinstance(o, Head):
            r.set_property("markup", "<b>%s</b>" % GLib.markup_escape_text(o.title))
            r.set_property("sensitive", False)
        else:
            r.set_property("markup", '<span alpha="55%%">%s</span>' % GLib.markup_escape_text(o or _("Loading …")))
            r.set_property("sensitive", True)

    def _arrow(self, _c, r, m, it, *_a):
        r.set_property("markup", '<span alpha="65%">›</span>' if m[it][0] and m[it][0].is_dir else "")

    def _draw_rows(self, _w, cr):
        win = self.get_bin_window()
        if not win or not Gtk.cairo_should_draw_window(cr, win):
            return False
        cr.save()
        Gtk.cairo_transform_to_window(cr, self, win)
        w = self.get_allocated_width()
        fg = theme_color(self, "theme_text_color", "#222")
        soft = fg.copy()
        soft.alpha = 0.035
        grey = fg.copy()
        grey.alpha = 0.13
        acc = theme_color(self, "theme_selected_bg_color", "#007AFF")
        rng = self.get_visible_range()
        h = self.r_name.get_fixed_size()[1]
        if rng:
            m, path, end = self.get_model(), rng[0], rng[1]
            it = m.get_iter(path)
            prev = False
            while it is not None:
                path = m.get_path(it)
                r = self.get_background_area(path, None)
                h = r.height or h
                sel = self.selection.path_is_selected(path)
                if self.zebra and r.y // max(1, h) % 2 and not sel:
                    Gdk.cairo_set_source_rgba(cr, soft)
                    rounded(cr, 6, r.y, w - 12, r.height, 6)
                    cr.fill()
                if sel:
                    Gdk.cairo_set_source_rgba(cr, acc if self.lit else grey)
                    nx = self._next(m, it)
                    below = nx is not None and self.selection.iter_is_selected(nx)
                    cr.save()
                    cr.rectangle(0, r.y, w, r.height)
                    cr.clip()
                    rounded(cr, 6, r.y - (8 if prev else 0), w - 12, r.height + (8 if prev else 0) + (8 if below else 0), 6)
                    cr.fill()
                    cr.restore()
                if self.drop_path is not None and path == self.drop_path:
                    Gdk.cairo_set_source_rgba(cr, acc)
                    cr.set_line_width(2)
                    rounded(cr, 7, r.y + 1, w - 14, r.height - 2, 6)
                    cr.stroke()
                prev = sel
                if path == end or r.y > self.get_allocated_height() + 40:
                    break
                it = self._next(m, it)
        cr.restore()
        return False

    def _next(self, m, it):
        if m.iter_has_child(it) and self.row_expanded(m.get_path(it)):
            return m.iter_children(it)
        while it is not None:
            n = m.iter_next(it)
            if n is not None:
                return n
            it = m.iter_parent(it)
        return None

    def _previous(self, m, it):
        n = m.iter_previous(it)
        if n is None:
            return m.iter_parent(it)
        while m.iter_has_child(n) and self.row_expanded(m.get_path(n)):
            n = m.iter_nth_child(n, m.iter_n_children(n) - 1)
        return n

    def step(self, d):
        """Selects the file above or below; titles of groups are skipped"""
        m, p = self.get_model(), self.get_cursor()[0]
        it = m.get_iter(p) if p is not None else None
        while it is not None:
            it = self._previous(m, it) if d < 0 else self._next(m, it)
            if it is not None and isinstance(m[it][0], model.FileItem):
                self.set_cursor(m.get_path(it), None, False)
                return True
        return False

    def _keys(self, _w, ev):
        """GTK would stop at titles of groups and lose the selection there"""
        if ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.MOD1_MASK):
            return False
        k = Gdk.keyval_name(ev.keyval).replace("KP_", "")
        if k in ("Up", "Down") and self.selection.count_selected_rows():
            self.step(-1 if k == "Up" else 1)
            return True
        if k == "Home" and self.top:
            self.set_cursor(Gtk.TreePath.new_first(), None, False)
            self._off_title()
            return True
        if k in ("End", "Page_Up", "Page_Down"):
            GLib.idle_add(self._off_title)
        return False

    def _off_title(self):
        p = self.get_cursor()[0]
        if p is not None and not isinstance(self.get_model()[p][0], model.FileItem):
            self.step(1) or self.step(-1)
        return False

    # ------------------------------------------------------------ mouse
    def object_at(self, x, y):
        p = self.get_path_at_pos(int(x), int(y))
        return (p[0], p[1], self.get_model()[p[0]][0]) if p else (None, None, None)

    def _on_name(self, path, col, x):
        """Pointer on icon or name (not on the empty rest of the row)?"""
        if col is not self.name_col:
            return False
        a = self.get_cell_area(path, col)
        o = self.get_model()[path][0]
        w = self.create_pango_layout(o.display).get_pixel_size()[0]
        return a.x <= x <= a.x + self.icon + 8 + min(w + 12, a.width)

    def _expander(self, path, x):
        a = self.get_cell_area(path, self.name_col)
        return x < a.x

    def _press(self, _w, ev):
        if ev.window != self.get_bin_window() or ev.button in (8, 9):
            return False
        path, col, o = self.object_at(ev.x, ev.y)
        M = Gdk.ModifierType
        mods = ev.state & (M.CONTROL_MASK | M.SHIFT_MASK)
        self.press = None
        if ev.button == 3 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.grab_focus()
            if not isinstance(o, model.FileItem):
                self.selection.unselect_all()
                o = None
            elif not self.selection.path_is_selected(path):
                self.set_cursor(path, None, False)
            self.owner.rows_context(self, ev, o)
            return True
        if ev.button == 2 and isinstance(o, model.FileItem):
            self.tab.activate([o], "tab")
            return True
        if ev.type == Gdk.EventType.DOUBLE_BUTTON_PRESS and ev.button == 1:
            # GTK misses it on icon and name, because those clicks are handled below
            if isinstance(o, model.FileItem) and not (self._opened or mods or settings["single_click"] or
                                                      self._expander(path, ev.x)):
                self.owner.rows_activate(self, o)
            return True
        if ev.type != Gdk.EventType.BUTTON_PRESS or ev.button != 1:
            return False
        self._opened = False
        if path is None:
            if not mods:
                self.selection.unselect_all()
                self.owner.rows_blank(self)
            return False
        if not isinstance(o, model.FileItem):
            return False
        if self._expander(path, ev.x):
            return False
        if mods & M.SHIFT_MASK:
            return False                    # GTK selects the range
        focus = self.has_focus()
        self.grab_focus()
        sel = self.selection.path_is_selected(path)
        self.press = {"x": ev.x, "y": ev.y, "path": path, "collapse": sel and not mods, "ctrl": bool(mods), "off": sel and mods,
                      "was": sel and self.selection.count_selected_rows() == 1 and focus and self._on_name(path, col, ev.x)}
        if mods and not sel:                # one more; the cursor goes there too, for Shift afterwards
            self.quiet = True
            others = self.selection.get_selected_rows()[1]
            self.set_cursor(path, None, False)
            self._select_rows(others)
            self.quiet = False
            self.selection.emit("changed")
        elif not sel:
            self.set_cursor(path, None, False)
        return True

    def _motion(self, _w, ev):
        p = self.press
        if p and ev.state & Gdk.ModifierType.BUTTON1_MASK:
            if self.drag_check_threshold(int(p["x"]), int(p["y"]), int(ev.x), int(ev.y)):
                self.press = None
                items = self.selected()
                if items:
                    wx, wy = self.convert_bin_window_to_widget_coords(int(p["x"]), int(p["y"]))
                    dnd.begin(self, ev, items, wx, wy)
            return True
        return False

    def _release(self, _w, ev):
        p, self.press = self.press, None
        if not p:
            return False
        path, _c, o = self.object_at(ev.x, ev.y)
        if path is None or path != p["path"] or not isinstance(o, model.FileItem):
            return True
        if p["ctrl"]:
            if p["off"]:
                self.selection.unselect_path(path)
            return True
        if p["collapse"] and self.selection.count_selected_rows() > 1:
            self.selection.unselect_all()
            self.set_cursor(path, None, False)
        elif p["was"] and not settings["single_click"]:
            self.tab.slow_click(o)
        if settings["single_click"]:
            self.owner.rows_activate(self, o)
        return True

    def _activated(self, _w, path, _c):
        o = self.get_model()[path][0]
        if isinstance(o, model.FileItem):
            self.press = None
            self._opened = True
            self.owner.rows_activate(self, o)

    def _tooltip(self, _w, x, y, keyboard, tip):
        if not settings["tooltips"] or keyboard:
            return False
        bx, by = self.convert_widget_to_bin_window_coords(x, y)
        path, _c, o = self.object_at(bx, by)
        if by < 0 or not isinstance(o, model.FileItem):
            return False
        tip.set_text(self.tab.tooltip(o))
        self.set_tooltip_row(tip, path)
        return True

    # ------------------------------------------------------------ selection
    def set_top(self, objects):
        """Has to be called whenever the top level of the model gets new contents"""
        self.top = objects
        self.index = {o.uri: n for n, o in enumerate(objects) if o.uri}

    def _object(self, path):
        i = path.get_indices()              # looking into the model takes GTK much longer
        return self.top[i[0]] if len(i) == 1 else self.get_model()[path][0]

    def selected(self):
        out = map(self._object, self.selection.get_selected_rows()[1])
        return [o for o in out if isinstance(o, model.FileItem)]

    def find(self, uris):
        """{address: path} of the visible model rows"""
        out = {u: Gtk.TreePath.new_from_indices([self.index[u]]) for u in uris if u in self.index}
        subs = getattr(self.owner, "subs", None)        # unfolded folders
        if subs and len(out) < len(uris):
            m = self.get_model()

            def walk(it):
                while it is not None:
                    o = m[it][0]
                    if isinstance(o, model.FileItem) and o.uri in uris:
                        out[o.uri] = m.get_path(it)
                    if m.iter_has_child(it):
                        walk(m.iter_children(it))
                    it = m.iter_next(it)
            for u in subs:
                if u in self.index:
                    walk(m.iter_children(m.get_iter(Gtk.TreePath.new_from_indices([self.index[u]]))))
        return out

    def select_uris(self, uris, scroll=True):
        found = self.find(set(uris))
        self.selection.unselect_all()
        if not found:
            return
        paths = sorted(found.values()) if len(found) > 1 else list(found.values())
        if scroll:
            pos = self.get_vadjustment().get_value()
            self.set_cursor(paths[0], None, False)
            # right after filling GTK does not know the heights yet and would put the row at the very top
            GLib.idle_add(self._show_row, next(iter(found)), pos, priority=GLib.PRIORITY_HIGH_IDLE + 26)
        self._select_rows(paths)

    def _select_rows(self, paths):
        """paths: sorted. Neighbours together, that is much faster with many files"""
        path, subs = Gtk.TreePath.new_from_indices, getattr(self.owner, "subs", None)
        rows = [p.get_indices() for p in paths] + [[-1]]
        a = b = rows[0]
        for i in rows[1:]:              # the contents of an unfolded folder do not belong to it
            if i[:-1] != b[:-1] or i[-1] != b[-1] + 1 or subs and self.row_expanded(path(b)):
                self.selection.select_range(path(a), path(b))
                a = i
            b = i

    def _show_row(self, uri, pos):
        """Scrolls only as far as needed"""
        p = self.find({uri}).get(uri) if self.get_realized() else None      # the view can be closed by now
        if p is not None:
            self.get_vadjustment().set_value(pos)
            self.scroll_to_cell(p, None, False, 0, 0)
        return False

    def name_rect(self, uri):
        p = self.find({uri}).get(uri)
        if p is None:
            return None
        self.scroll_to_cell(p, None, False, 0, 0)
        a = self.get_cell_area(p, self.name_col)
        x, y = self.convert_bin_window_to_widget_coords(a.x, a.y)
        return x + self.icon + 8, y, a.width - self.icon - 14, a.height, False

    # ------------------------------------------------------------ drop
    def _drop_target(self, x, y):
        bx, by = self.convert_widget_to_bin_window_coords(x, y)
        path, _c, o = self.object_at(bx, by) if by >= 0 else (None, None, None)
        if isinstance(o, model.FileItem) and o.is_dir:
            return o.target_uri, path
        return self.owner.rows_location(self), None

    def _drop_mark(self, path):
        self.drop_path = path
        self.queue_draw()

    def _drop_hover(self, path):
        o = self.get_model()[path][0]
        if isinstance(o, model.FileItem):
            self.owner.rows_hover(self, path, o)


class ListView:
    """Table with columns; folders can be unfolded in place."""
    _inner = False              # unfolded by the program, not by the user

    def __init__(self, tab):
        self.tab = tab
        self.store = Gtk.TreeStore(object)
        self.tv = Rows(self, tab, self.store, zebra=True)
        self.root = Gtk.ScrolledWindow()
        self.root.add(self.tv)
        css(self.root, "mf-view", "mf-list")
        self.subs = {}              # address -> Directory of an unfolded folder
        self.keys = []
        self.groups = []
        self._busy = False
        self.cols = {}
        self.heads = {}             # title buttons of the columns -> signal
        self._fitw = 0
        self.build_columns()
        self.tv.set_fixed_height_mode(True)
        self.tv.name_col.set_clickable(True)
        self.tv.name_col.connect("clicked", lambda *_a: tab.sort_by("name"))
        self.tv.selection.connect("changed", lambda *_a: None if self._busy or self.tv.quiet else tab.selection_changed())
        self.tv.connect("test-expand-row", self._expand)
        self.tv.connect("row-collapsed", self._collapsed)
        self.tv.connect("key-press-event", self._key)
        self.root.connect("size-allocate", self._fit)

    def _fit(self, _w, a):
        """In narrow panes the last columns make room for the name"""
        if a.width == self._fitw:
            return
        self._fitw = a.width

        def go():
            left = self._fitw - 190
            for n, c in enumerate(self.cols.values()):
                left -= c.get_fixed_width()
                c.set_visible(left >= 0 or n == 0)
            self.tv.name_col.set_fixed_width(-1)        # takes the rest by itself
            return False
        GLib.idle_add(go)

    # ------------------------------------------------------------ columns
    def build_columns(self):
        for c in self.cols.values():
            self.heads.pop(c.get_button(), None)
            self.tv.remove_column(c)
        self.cols = {}
        names = dict(model.COLUMNS)
        for key in self.tab.columns():
            if key not in names:
                continue
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, xpad=8)
            if key == "size":
                r.set_property("xalign", 1.0)
            col = Gtk.TreeViewColumn(_(names[key]), r)
            col.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
            col.set_fixed_width(settings["column_widths"].get(key, {"size": 105, "ext": 90, "perms": 110, "owner": 100,
                                                                    "group": 100, "mtime": 150}.get(key, 165)))
            col.set_resizable(True)
            col.set_clickable(True)
            col.set_min_width(50)
            if key == "size":
                col.set_alignment(1.0)
            col.set_cell_data_func(r, self._cell, key)
            col.connect("clicked", lambda _c, k=key: self.tab.sort_by(k))
            col.connect("notify::width", self._width, key)
            self.tv.append_column(col)
            self.cols[key] = col
        for col in [self.tv.name_col] + list(self.cols.values()):
            b = col.get_button()
            if b and b not in self.heads:
                self.heads[b] = b.connect("button-press-event", self._header_menu)
        self._fitw = 0
        self.root.queue_resize()
        self.show_sort()

    def _width(self, col, _p, key):
        w = col.get_width()
        if w > 40 and col.get_fixed_width() == w and self.tv.get_realized():
            if settings["column_widths"].get(key, 0) != w:
                settings["column_widths"][key] = w
                settings.touch()

    def _header_menu(self, _b, ev):
        if ev.button != 3:
            return False
        m = Gtk.Menu()
        shown = self.tab.columns()
        for key, title in model.COLUMNS:
            if key in ("trashed", "origin") and not self.tab.uri.startswith(model.TRASH):
                continue
            i = Gtk.CheckMenuItem(label=_(title), active=key in shown)
            i.connect("toggled", lambda _i, k=key: self.tab.toggle_column(k))
            m.append(i)
        m.show_all()
        tidy(m)
        m.attach_to_widget(self.tv, None)
        m.popup_at_pointer(ev)
        return True

    def show_sort(self):
        s, rev = self.tab.sorting()
        for key, col in [("name", self.tv.name_col)] + list(self.cols.items()):
            col.set_sort_indicator(key == s)
            col.set_sort_order(Gtk.SortType.DESCENDING if rev else Gtk.SortType.ASCENDING)

    def _cell(self, _c, r, m, it, key):
        o = m[it][0]
        if not isinstance(o, model.FileItem):
            r.set_property("text", "")
            return
        if key == "tags":
            r.set_property("markup", '<span foreground="%s">●</span>' % TAG_COLORS.get(o.tag, "#999") if o.tag else "")
            return
        if key == "size" and o.is_dir:
            model.counter.want(o, self.tv._ready)
        r.set_property("markup", '<span alpha="%d%%">%s</span>' % (
            95 if self.tv.selection.iter_is_selected(it) else 72, GLib.markup_escape_text(model.column_text(o, key))))

    # ------------------------------------------------------------ contents
    def set_items(self, groups):
        self.groups = groups
        keys = [(t, [i.uri for i in l]) for t, l in groups]
        m = self.store
        if keys == self.keys and not self.subs:
            it = m.get_iter_first()             # same files, only new data
            for t, l in groups:
                if t:
                    it = m.iter_next(it)
                for o in l:
                    m.set_value(it, 0, o)
                    it = m.iter_next(it)
            self.tv.set_top(self._top(groups))
            self.show_sort()
            return
        first = not self.keys
        self.keys = keys
        self._busy = True
        sel = {i.uri for i in self.selected()}
        cur = self.tv.get_cursor()[0]
        cur = m[cur][0].uri if cur is not None and m[cur][0] is not None else None
        pos = self.root.get_vadjustment().get_value()
        self.tv.set_model(None)
        m.clear()
        self.tv.set_top(self._top(groups))
        opened = []
        for t, l in groups:
            if t:
                m.append(None, [Head(t)])
            for o in l:
                it = m.append(None, [o])
                if o.is_dir:
                    m.append(it, [None])
                    if o.uri in self.subs:
                        opened.append((it, o))
        gone = set(self.subs) - {o.uri for _t, l in groups for o in l}
        self.tv.set_model(m)
        for it, o in opened:
            self._fill(it, o.uri)
        for u in gone:                          # nested ones were filled again by _fill
            if not self.tv.find({u}):
                self.subs.pop(u).close()
        if sel:
            self.tv.select_uris(sel, scroll=False)
        if cur:
            p = self.tv.find({cur}).get(cur)
            if p is not None and not sel:
                self.tv.set_cursor(p, None, False)
                self.tv.selection.unselect_all()
        self._busy = False
        self.show_sort()
        if not first:
            scroll_back(self.root, pos)
        if sel != {i.uri for i in self.selected()}:
            self.tab.selection_changed()

    @staticmethod
    def _top(groups):
        out = []
        for t, l in groups:
            out += [Head(t)] + l if t else l
        return out

    def _fill(self, it, uri):
        """Children of an unfolded folder"""
        m, d = self.store, self.subs[uri]
        while m.iter_has_child(it):
            m.remove(m.iter_children(it))
        items = self.tab.arrange_plain(d.items.values())
        for o in items:
            c = m.append(it, [o])
            if o.is_dir:
                m.append(c, [None])
        if not items:
            m.append(it, [_("Loading …") if d.loading else _("Empty")])
        self._inner = True
        self.tv.expand_row(m.get_path(it), False)
        self._inner = False
        c = m.iter_children(it)
        while c is not None:
            o = m[c][0]
            if isinstance(o, model.FileItem) and o.uri in self.subs:
                self._fill(c, o.uri)
            c = m.iter_next(c)

    def _expand(self, _tv, it, _path):
        o = self.store[it][0]
        if self._inner or not isinstance(o, model.FileItem):
            return False
        if o.uri not in self.subs:
            d = model.open_directory(o.target_uri)
            self.subs[o.uri] = d
            d.connect("changed", self._sub_changed, o.uri)
            d.connect("failed", self._sub_failed, o.uri)
            d.load()
        GLib.idle_add(self._sub_changed, None, o.uri)
        return False

    def _sub_failed(self, d, _e, uri):
        self._sub_changed(d, uri)

    def _sub_changed(self, _d, uri):
        if uri not in self.subs:
            return False
        p = self.tv.find({uri}).get(uri)
        if p is not None:
            self._busy = True
            sel = {i.uri for i in self.selected()}
            self._fill(self.store.get_iter(p), uri)
            self.tv.select_uris(sel, scroll=False)
            self._busy = False
            if sel != {i.uri for i in self.selected()}:
                self.tab.selection_changed()
        return False

    def _collapsed(self, _tv, it, _path):
        o = self.store[it][0]
        for u in [u for u in self.subs if u == o.uri or u.startswith(o.uri + "/")]:
            self.subs.pop(u).close()
        while self.store.iter_has_child(it):
            self.store.remove(self.store.iter_children(it))
        self.store.append(it, [None])
        self.tab.selection_changed()

    def refresh_subs(self):
        for u in list(self.subs):
            self._sub_changed(None, u)

    def _key(self, _w, ev):
        p = self.tv.get_cursor()[0]
        if p is None or ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            return False
        if ev.keyval == Gdk.KEY_Right:
            self.tv.expand_row(p, False)
            return True
        if ev.keyval == Gdk.KEY_Left:
            if not self.tv.collapse_row(p) and p.get_depth() > 1:
                p.up()
                self.tv.set_cursor(p, None, False)
            return True
        return False

    # ------------------------------------------------------------ interface used by Rows and Tab
    def rows_context(self, _r, ev, _o):
        self.tab.context_menu(ev)

    def rows_activate(self, _r, o):
        self.tab.activate([o])

    def rows_blank(self, _r):
        pass

    def rows_location(self, _r):
        return self.tab.uri if self.tab.can_drop else None

    def rows_hover(self, _r, path, _o):
        self.tv.expand_row(path, False)

    @property
    def items(self):
        return [i for _t, l in self.groups for i in l]

    def selected(self):
        return self.tv.selected()

    def select(self, uris, scroll=True):
        self._busy = True
        self.tv.select_uris(uris, scroll)
        self._busy = False
        self.tab.selection_changed()

    def unselect(self):
        self.tv.selection.unselect_all()

    def item_rect(self, uri):
        return self.tv.name_rect(uri)

    def grab_focus(self):
        self.tv.grab_focus()

    def set_zoom(self, size):
        self.tv.set_icon(size)

    def update_items(self):
        self.tv.queue_draw()

    def destroy_view(self):
        for d in self.subs.values():
            d.close()
        self.subs = {}
        for c in self.cols.values():
            c.clear()
        for b, sig in self.heads.items():
            b.disconnect(sig)
        self.cols, self.heads = {}, {}


class Column:
    """One column of the column view"""

    def __init__(self, view, uri):
        self.view, self.uri = view, uri
        self.store = Gtk.ListStore(object)
        self.rows = Rows(view, view.tab, self.store, arrows=True)
        self.rows.column = self
        self.rows.set_headers_visible(False)
        self.rows.set_icon(view.icon)
        self.rows.set_fixed_height_mode(True)
        self.sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.sw.add(self.rows)
        self.sw.set_size_request(view.width, -1)
        self.box = Gtk.Box()
        self.box.pack_start(self.sw, False, False, 0)
        grip = css(Gtk.EventBox(), "mf-grip")
        grip.set_size_request(5, -1)
        grip.add(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER))
        grip.connect("button-press-event", self._grip)
        grip.connect("motion-notify-event", self._drag)
        grip.connect("realize", lambda w: w.get_window().set_cursor(Gdk.Cursor.new_from_name(w.get_display(), "col-resize")))
        self.box.pack_start(grip, False, False, 0)
        self.box.show_all()
        self.busy = False
        self.dir = model.open_directory(uri)
        self.sig = self.dir.connect("changed", lambda *_a: self.fill())
        self.rows.selection.connect("changed", lambda *_a: None if self.busy or self.rows.quiet else view.col_selected(self))
        self.rows.connect("key-press-event", view._key, self)
        self.dir.connect("failed", lambda _d, e: view.tab.column_failed(e))
        self.dir.load()

    def _grip(self, _w, ev):
        self.x0, self.w0 = ev.x_root, self.sw.get_allocated_width()
        return True

    def _drag(self, _w, ev):
        w = int(max(140, min(700, self.w0 + ev.x_root - self.x0)))
        self.sw.set_size_request(w, -1)
        return True

    def fill(self):
        self.busy = True
        sel = {i.uri for i in self.rows.selected()}
        pos = self.sw.get_vadjustment().get_value()
        self.rows.set_model(None)
        self.store.clear()
        items = self.view.tab.arrange_plain(self.dir.items.values())
        for i in items:
            self.store.append([i])
        self.rows.set_top(items)
        self.rows.set_model(self.store)
        self.rows.select_uris(sel, scroll=False)
        self.busy = False
        if pos:
            scroll_back(self.sw, pos)
        if sel != {i.uri for i in self.rows.selected()}:
            self.view.col_selected(self)        # the open folder is gone: so are the columns behind it
        elif self is self.view.active:
            self.view.tab.selection_changed()
        if self is self.view.active:
            self.view.tab.select_wanted()

    def close(self):
        self.dir.disconnect(self.sig)
        self.dir.close()
        self.box.destroy()


class ColumnsView:
    """Folders side by side"""

    def __init__(self, tab):
        self.tab = tab
        self.icon = 18
        self.width = 232
        self.cols = []
        self.root = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER)
        css(self.root, "mf-view", "mf-columns")
        self.box = Gtk.Box()
        vp = Gtk.Viewport(shadow_type=Gtk.ShadowType.NONE)
        vp.add(self.box)
        self.root.add(vp)
        self.info = InfoPanel(tab)
        self.info.root.set_no_show_all(True)
        self.info.root.set_size_request(280, -1)
        self.box.pack_end(self.info.root, True, True, 0)
        self.active = None

    def set_items(self, _groups):
        """The tab has (re)loaded its folder"""
        uri = self.tab.uri
        k = next((n for n, c in enumerate(self.cols) if c.uri == uri), None)
        if k is not None:
            if self.active is None or self.cols.index(self.active) > k:
                self._cut(k + 1)
                self.active = self.cols[k]
            for c in self.cols:
                c.fill()
            return
        self._cut(0)
        self._add(uri)

    def _add(self, uri):
        c = Column(self, uri)
        self.cols.append(c)
        self.box.pack_start(c.box, False, False, 0)
        self.active = c
        GLib.timeout_add(40, self._to_end)
        return c

    def _to_end(self):
        if self.root.get_hscrollbar():      # not when the view is closed already
            a = self.root.get_hadjustment()
            a.set_value(a.get_upper())
        return False

    def _cut(self, n):
        for c in self.cols[n:]:
            c.close()
        del self.cols[n:]

    def col_selected(self, c):
        if c not in self.cols:
            return
        sel = c.rows.selected()
        self.active = c
        self._cut(self.cols.index(c) + 1)
        one = sel[0] if len(sel) == 1 else None
        if one and one.is_dir:
            self.info.root.hide()
            self._add(one.target_uri)
            self.active = c
        elif one:
            self.info.root.set_no_show_all(False)
            self.info.show([one])
            self.info.root.show_all()
            GLib.timeout_add(40, self._to_end)
        else:
            self.info.root.hide()
        for o in self.cols:
            if o is not c and o.rows.selection.count_selected_rows() > 1:
                o.busy = True
                o.rows.selection.unselect_all()
                o.busy = False
        self.tab.soft_location(c.uri)
        self.tab.selection_changed()

    def _key(self, _w, ev, c):
        if ev.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            return False
        n = self.cols.index(c)
        if ev.keyval == Gdk.KEY_Right:
            if n + 1 < len(self.cols):
                r = self.cols[n + 1].rows
                r.grab_focus()
                if len(r.get_model()):
                    r.set_cursor(Gtk.TreePath.new_first(), None, False)
            return True
        if ev.keyval == Gdk.KEY_Left:
            if n:
                p = self.cols[n - 1]
                p.rows.grab_focus()
                self.col_selected(p)
            return True
        return False

    def rows_context(self, r, ev, o):
        if o is None:
            self.active = r.column
            self._cut(self.cols.index(r.column) + 1)
            self.tab.soft_location(r.column.uri)
        self.tab.context_menu(ev)

    def rows_activate(self, _r, o):
        if not o.is_dir:
            self.tab.activate([o])

    def rows_blank(self, r):
        self.col_selected(r.column)

    def rows_location(self, r):
        return r.column.uri if model.is_real(r.column.uri) else None

    def rows_hover(self, r, path, _o):
        r.set_cursor(path, None, False)

    @property
    def items(self):
        return self.active.rows.top if self.active else []

    def selected(self):
        return self.active.rows.selected() if self.active else []

    def select(self, uris, scroll=True):
        c = self.active
        if c:
            c.busy = True                   # not once for every file
            c.rows.select_uris(uris, scroll)
            c.busy = False
            self.col_selected(c)

    def unselect(self):
        if self.active:
            self.active.rows.selection.unselect_all()

    def item_rect(self, uri):
        if not self.active:
            return None
        r = self.active.rows.name_rect(uri)
        if not r:
            return None
        x, y = self.active.rows.translate_coordinates(self.root, r[0], r[1])
        return (x, y) + r[2:]

    def grab_focus(self):
        if self.active:
            self.active.rows.grab_focus()

    def set_zoom(self, size):
        self.icon = size
        for c in self.cols:
            c.rows.set_icon(size)

    def update_items(self):
        for c in self.cols:
            c.rows.queue_draw()

    def destroy_view(self):
        self._cut(0)


class GalleryView:
    """Large preview above a film strip, details on the right"""

    def __init__(self, tab):
        self.tab = tab
        self.root = css(Gtk.Box(), "mf-view")
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.big = BigPreview()
        left.pack_start(self.big.root, True, True, 0)
        self.grid = GridView(tab, "strip")
        self.grid.icon = 64
        self.grid.root.set_size_request(-1, 104)
        css(self.grid.root, "mf-strip")
        left.pack_start(self.grid.root, False, False, 0)
        self.root.pack_start(left, True, True, 0)
        self.root.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)
        self.info = InfoPanel(tab, picture=False)
        self.info.root.set_size_request(250, -1)
        self.root.pack_start(self.info.root, False, False, 0)
        self.shown = None

    @property
    def items(self):
        return self.grid.items

    def set_items(self, groups):
        self.grid.set_items([(None, [i for _t, l in groups for i in l])])
        if self.grid.items and not self.grid.sel:
            first = next((n for n, i in enumerate(self.grid.items) if not i.is_dir), 0)
            self.grid.select_only(first)
        elif not self.grid.items:
            self.big.show(None)
        self.selection()

    def selection(self):
        s = self.grid.selected()
        it = s[0] if s else None
        if it is not self.shown:
            self.shown = it
            self.big.show(it)
        self.info.show(s)

    def selected(self):
        return self.grid.selected()

    def select(self, uris, scroll=True):
        self.grid.select(uris, scroll)

    def unselect(self):
        pass

    def item_rect(self, uri):
        r = self.grid.item_rect(uri)
        if not r:
            return None
        x, y = self.grid.translate_coordinates(self.root, r[0], r[1])
        return x - 40, y + r[3] - 30, 150, 28, True

    def grab_focus(self):
        self.grid.grab_focus()

    def set_zoom(self, size):
        self.grid.set_zoom(min(size, 128))
        self.grid.root.set_size_request(-1, min(size, 128) + 40)

    def update_items(self):
        self.grid.queue_draw()

    def destroy_view(self):
        self.big.show(None)
