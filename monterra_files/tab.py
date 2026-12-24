# Monterra Files – one tab: location, history, view and what belongs to it
# License: GPL-3.0-or-later
import time

from .base import (Gdk, Gio, GLib, Gtk, _, clear, css, fmt_date, label, ngettext, settings, split_ext,
                   sym)
from . import model, netdrive
from .grid import GridView
from .rows import ColumnsView, GalleryView, ListView

VIEWS = [("grid", "Icons"), ("list", "List"), ("compact", "Compact"), ("columns", "Columns"), ("gallery", "Gallery")]
ZOOM = {"grid": ("icon_size", [32, 48, 64, 80, 96, 128, 160, 192, 256]),
        "compact": ("compact_size", [16, 20, 24, 32, 48, 64]),
        "list": ("list_size", [16, 20, 24, 32, 48, 64]),
        "columns": ("list_size", [16, 20, 24, 32, 48]),
        "gallery": ("icon_size", [48, 64, 80, 96, 128])}


class Tab(Gtk.Box):
    def __init__(self, pane, uri):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.pane, self.win, self.app = pane, pane.win, pane.win.app
        self.uri = uri
        self.back, self.forward = [], []
        self.directory = None
        self.view = None
        self.view_name = None
        self.wanted_at = 0
        self.wanted = None              # addresses to select after loading
        self.rename_next = False
        self.query = None
        self.before_search = None
        self._slow = 0
        self._type = ["", 0]
        self._zoom_acc = 0
        self._selt = 0
        self.bars = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.pack_start(self.bars, False, False, 0)
        self.overlay = Gtk.Overlay()
        self.pack_start(self.overlay, True, True, 0)
        self.holder = Gtk.Box()
        self.overlay.add(self.holder)
        self.empty = css(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, halign=Gtk.Align.CENTER,
                                 valign=Gtk.Align.CENTER), "mf-empty")
        self.empty.set_no_show_all(True)
        self.overlay.add_overlay(self.empty)
        self.overlay.set_overlay_pass_through(self.empty, True)
        self.spinner = Gtk.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, no_show_all=True)
        self.spinner.set_size_request(28, 28)
        self.overlay.add_overlay(self.spinner)
        self.overlay.set_overlay_pass_through(self.spinner, True)
        self.renamer = None
        self._trash = None              # the buttons in the bar of the trash: restore, empty
        self._late = False              # the folder changed while a name was being edited
        self._mounting = None           # directory a drive was already mounted for
        self.show_all()

    # ------------------------------------------------------------ location
    @property
    def can_drop(self):
        return self.query is None and (model.is_real(self.uri) or self.uri == model.TRASH)

    @property
    def writable(self):
        return self.query is None and model.is_real(self.uri)

    def title(self):
        if self.query is not None:
            return _("Search: %s") % (self.query.text or self.query.content or "…")
        return model.location_title(self.uri)

    def browse(self, uri, select=None, history=True):
        """Shows another location"""
        if uri.startswith("file:"):
            f = Gio.File.new_for_uri(uri)
            uri = f.get_uri()
        if self.query is not None:
            self.leave_search(reload=False)
        if history and self.directory is not None and uri != self.uri:
            self.back.append((self.uri, [i.uri for i in self.selected()]))
            self.forward.clear()
        self.wanted, self.wanted_at = select, time.monotonic()
        self.uri = uri
        self._open(model.open_directory(uri))

    def _open(self, directory):
        self.cancel_rename()
        if self.directory is not None:
            self.directory.close()
        self.directory = directory
        directory.connect("changed", self._changed)
        directory.connect("loaded", self._loaded)
        directory.connect("failed", self._failed)
        directory.connect("gone", self._gone)
        self.apply_view()
        if self.view_name != "columns":
            self.view.unselect()
        self.empty.hide()
        self.show_bars()
        GLib.timeout_add(250, self._spin, directory)
        directory.load()
        self.win.location_changed(self)

    def _spin(self, d):
        if d is self.directory and d.loading and not d.items:
            self.spinner.show()
            self.spinner.start()
        return False

    def go(self, d):
        a, b = (self.back, self.forward) if d < 0 else (self.forward, self.back)
        if not a:
            return
        uri, sel = a.pop()
        b.append((self.uri, [i.uri for i in self.selected()]))
        self.browse(uri, sel, history=False)

    def go_to(self, n):
        """n < 0: that many steps back"""
        for _i in range(abs(n) - 1):
            a, b = (self.back, self.forward) if n < 0 else (self.forward, self.back)
            b.append((self.uri, []))
            self.uri = a.pop()[0]
        self.go(-1 if n < 0 else 1)

    def up(self):
        if self.query is not None:
            self.leave_search()
            return
        p = Gio.File.new_for_uri(self.uri).get_parent() if not self.uri.startswith("monterra-") else None
        if p:
            self.browse(p.get_uri(), [self.uri])

    def soft_location(self, uri):
        """The column view moved on without reloading"""
        if uri != self.uri:
            self.back.append((self.uri, []))
            self.forward.clear()
            self.uri = uri
            self.win.location_changed(self)

    def directories(self):
        """Everything this tab shows: the folder, unfolded folders, columns"""
        out = [self.directory] if self.directory else []
        if self.view_name == "list":
            out += self.view.subs.values()
        elif self.view_name == "columns":
            out += [c.dir for c in self.view.cols]
        return out

    def reload(self):
        for d in self.directories():
            d.load()

    # ------------------------------------------------------------ loading
    def visible_items(self, items):
        if settings["show_hidden"] or self.uri == model.TRASH or self.query is not None and self.query.hidden:
            return list(items)
        return [i for i in items if not i.hidden]

    def sorting(self):
        f = settings.folder(self.uri)
        if "sort" in f:
            return f["sort"], f.get("reverse", False)
        if self.uri == model.RECENT:
            return "mtime", False
        if self.uri == model.TRASH:
            return "trashed", False
        return settings["sort"], settings["reverse"]

    def grouping(self):
        return settings.folder(self.uri).get("group", settings["group"])

    def columns(self):
        f = settings.folder(model.SEARCH if self.query is not None else self.uri).get("columns")
        if f:
            return f
        if self.uri == model.TRASH:
            return ["origin", "trashed", "size"]
        if self.query is not None or self.uri.startswith("monterra-"):
            return ["where", "mtime", "size"]
        return settings["columns"]

    def arrange_plain(self, items):
        s, rev = self.sorting()
        star = set(model.starred().uris()) if settings["favorites_first"] and self.uri != model.STARRED else ()
        return model.sort_items(self.visible_items(items), s, rev, settings["folders_first"], star)

    def _changed(self, d):
        if d is not self.directory:
            return
        if self.renamer:                    # do not rebuild below the text field
            self._late = True
            return
        self.refresh()
        if settings["sidebar_mode"] == "tree" and self is self.win.tab:
            self.win.places.later()

    def refresh(self):
        if self.view is None or self.directory is None:
            return
        self.spinner.stop()
        self.spinner.hide()
        items = self.arrange_plain(self.directory.items.values())
        by = self.grouping()
        self.view.set_items(model.group_items(items, by))
        if self.view_name == "list":
            self.view.refresh_subs()
        self.select_wanted()
        self.show_empty()
        self._trash_buttons()
        self.win.status_changed(self)

    def select_wanted(self):
        """Selects files that were announced before they appeared"""
        if not self.wanted:
            return
        have = {i.uri for i in self.view.items}
        if any(u in have for u in self.wanted):
            wanted, self.wanted = self.wanted, None
            self.select(wanted)
            if self.rename_next:
                self.rename_next = False
                GLib.timeout_add(60, lambda: self.start_rename() and False)
        elif not self.directory.loading and time.monotonic() - self.wanted_at > 6:
            self.wanted, self.rename_next = None, False

    def _loaded(self, d):
        if d is self.directory:
            self.show_empty()
            self.win.status_changed(self)

    def _failed(self, d, err):
        if d is not self.directory:
            return
        self.spinner.stop()
        self.spinner.hide()
        E = Gio.IOErrorEnum
        q = Gio.io_error_quark()
        if err.matches(q, E.NOT_MOUNTED) and self._mounting is not d:
            self._mounting = d              # only once, otherwise it could go on for ever
            self.app.mount_location(self.uri, self.win, lambda ok, msg: self._mounted(d, ok, msg))
            return
        if err.matches(q, E.NOT_DIRECTORY):
            f = Gio.File.new_for_uri(self.uri)
            self.browse(f.get_parent().get_uri(), [f.get_uri()], history=False)
            return
        self.view.set_items([])
        self.show_empty(err)
        self.win.status_changed(self)

    def column_failed(self, err):
        if not err.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
            self.app.toast(self.win, err.message)

    def _mounted(self, d, ok, msg):
        if d is not self.directory:
            return
        if ok:
            d.load()
        else:
            self.show_empty(GLib.Error(msg or _("Not connected")))

    def _gone(self, d):
        if d is not self.directory:
            return
        f = Gio.File.new_for_uri(self.uri)
        while f.get_parent() and not (netdrive.usable(f.get_path()) and f.query_exists(None)):
            f = f.get_parent()
        self.browse(f.get_uri(), history=False)

    def show_empty(self, err=None):
        clear(self.empty)
        d = self.directory
        vis = bool(self.view.items) if self.view_name != "columns" else True
        if vis and err is None or d.loading:
            self.empty.hide()
            return
        if err is not None:
            icon, t = "warning", _("This location cannot be shown")
            sub = err.message
        elif self.query is not None:
            icon, t, sub = "search", _("Nothing found"), _("Try another word or a different folder.")
        elif self.uri == model.TRASH:
            icon, t, sub = "trash", _("The trash is empty"), ""
        else:
            icon, t = "folder", _("This folder is empty")
            n = len(d.items)
            sub = ngettext("%d hidden item", "%d hidden items", n) if n else ""
        im = sym(icon, 56)
        self.empty.pack_start(im, False, False, 0)
        self.empty.pack_start(label(t, "mf-empty-title", xalign=0.5), False, False, 0)
        if sub:
            l = label(sub, "mf-dim", xalign=0.5, wrap=True, justify=Gtk.Justification.CENTER)
            l.set_max_width_chars(50)
            self.empty.pack_start(l, False, False, 0)
        for w in self.empty.get_children():
            w.show_all()
        self.empty.show()

    # ------------------------------------------------------------ view
    def apply_view(self):
        """Builds the view that belongs to the current location"""
        name = settings.folder(self.uri).get("view") or settings["view"]
        if name not in ZOOM:
            name = "grid"
        if name == self.view_name:
            if name == "list":
                self.view.build_columns()
            return
        focus = self.win.get_focus()
        had = self.view is not None and focus is not None and (focus is self.view.root or
                                                               focus.is_ancestor(self.view.root))
        if self.view is not None:
            self.view.destroy_view()
            self.view.root.destroy()
        self.view_name = name
        self.view = {"grid": lambda: GridView(self, "grid"), "compact": lambda: GridView(self, "compact"),
                     "list": lambda: ListView(self), "columns": lambda: ColumnsView(self),
                     "gallery": lambda: GalleryView(self)}[name]()
        self.view.set_zoom(self.get_zoom())
        self.holder.pack_start(self.view.root, True, True, 0)
        self.view.root.show_all()
        if had or focus is None:
            self.view.grab_focus()

    def set_view(self, name):
        if name == self.view_name:
            return
        sel = [i.uri for i in self.selected()]
        settings["view"] = name
        settings.set_folder(self.uri, view=name)
        self.show_view(sel)
        self.view.grab_focus()

    def reset_view(self):
        """Forgets what was set for this folder only"""
        settings["folders"].pop(self.uri, None)
        settings.touch()
        self.show_view([i.uri for i in self.selected()])

    def show_view(self, sel):
        """The view changed; sel stays selected"""
        if self.query is None and self.directory.uri != self.uri:
            # the column view has moved on to a deeper folder in the meantime
            self.wanted, self.wanted_at = sel, time.monotonic()
            self._open(model.open_directory(self.uri))
            return
        self.apply_view()
        self.refresh()
        if sel:
            self.select(sel)
        self.win.view_changed(self)

    def get_zoom(self):
        key, steps = ZOOM[self.view_name]
        return min(steps, key=lambda s: abs(s - settings[key]))

    def set_zoom(self, size):
        key, _steps = ZOOM[self.view_name]
        settings[key] = size
        self.view.set_zoom(size)
        self.win.zoom_changed(self)

    def zoom(self, d):
        _k, steps = ZOOM[self.view_name]
        i = steps.index(self.get_zoom()) + d if d else steps.index(
            min(steps, key=lambda s: abs(s - {"grid": 80, "gallery": 64}.get(self.view_name, 24))))
        self.set_zoom(steps[max(0, min(len(steps) - 1, i))])

    def zoom_scroll(self, ev):
        ok, _dx, dy = ev.get_scroll_deltas()
        if not ok:
            dy = {Gdk.ScrollDirection.UP: -1, Gdk.ScrollDirection.DOWN: 1}.get(ev.get_scroll_direction()[1], 0)
        self._zoom_acc += dy
        if abs(self._zoom_acc) >= 1:
            self.zoom(-1 if self._zoom_acc > 0 else 1)
            self._zoom_acc = 0
        return True

    def sort_by(self, key, reverse=None):
        s, rev = self.sorting()
        rev = (not rev if s == key else False) if reverse is None else reverse
        if model.is_real(self.uri):
            settings["sort"], settings["reverse"] = key, rev
        settings.set_folder(self.uri, sort=key, reverse=rev)
        self.refresh()

    def group_by(self, key):
        settings["group"] = key
        settings.set_folder(self.uri, group=key)
        self.refresh()

    def toggle_column(self, key):
        cols = list(self.columns())
        if key in cols:
            cols.remove(key)
        else:
            order = [k for k, _t in model.COLUMNS]
            cols = sorted(cols + [key], key=order.index)
        if model.is_real(self.uri) and self.query is None:
            settings["columns"] = cols
        settings.set_folder(model.SEARCH if self.query is not None else self.uri, columns=cols)
        self.view.build_columns()

    # ------------------------------------------------------------ search
    def search(self, query):
        """query: SearchQuery; the results replace the folder until leave_search()"""
        if self.query is None:
            self.before_search = [i.uri for i in self.selected()]
        self.query = query
        self._open(model.SearchDirectory(query))

    def leave_search(self, reload=True):
        if self.query is None:
            return
        self.query = None
        self.win.sync_search(self)
        if reload:
            self.wanted = self.before_search
            self._open(model.open_directory(self.uri))

    # ------------------------------------------------------------ bars above the view
    def show_bars(self):
        clear(self.bars)
        self._trash = None
        if self.query is not None:
            self.bars.pack_start(self.win.search_bar(self), False, False, 0)
        elif self.uri == model.TRASH:
            b = css(Gtk.Box(spacing=8), "mf-bar")
            b.pack_start(label(_("Trash"), "mf-bar-title"), True, True, 0)
            r = Gtk.Button(label=_("Restore"))
            r.connect("clicked", lambda *_a: self.win.run("restore"))
            e = css(Gtk.Button(label=_("Empty trash")), "destructive-action")
            e.connect("clicked", lambda *_a: self.win.run("empty_trash"))
            self._trash = r, e
            self._trash_buttons()
            b.pack_end(e, False, False, 0)
            b.pack_end(r, False, False, 0)
            self.bars.pack_start(b, False, False, 0)
        elif self.uri == model.NETWORK:
            b = css(Gtk.Box(spacing=8), "mf-bar")
            b.pack_start(label(_("Network"), "mf-bar-title"), True, True, 0)
            c = Gtk.Button(label=_("Connect to server …"))
            c.connect("clicked", lambda *_a: self.win.run("connect"))
            b.pack_end(c, False, False, 0)
            self.bars.pack_start(b, False, False, 0)
        elif self.uri.startswith("admin:"):
            b = css(Gtk.Box(spacing=8), "mf-bar", "mf-admin")
            b.pack_start(sym("shield"), False, False, 0)
            b.pack_start(label(_("You are working with administrator rights in this folder.")), True, True, 0)
            self.bars.pack_start(b, False, False, 0)
        self.bars.show_all()

    # ------------------------------------------------------------ selection
    def selected(self):
        return self.view.selected() if self.view else []

    def select(self, uris, scroll=True):
        self.view.select(uris, scroll)

    def select_later(self, uris, rename=False):
        """Selects files that are just being created"""
        have = {i.uri for i in self.view.items}
        if uris and all(u in have for u in uris):
            self.select(uris)
            if rename:
                self.start_rename()
            return
        self.wanted, self.rename_next, self.wanted_at = list(uris), rename, time.monotonic()

    def selection_changed(self):
        self.cancel_slow()
        if not self._selt:                  # many changes at once while the rubber band moves
            self._selt = GLib.idle_add(self._sel_idle)

    def _sel_idle(self):
        self._selt = 0
        if self.view_name == "gallery" and self.view:
            self.view.selection()
        self._trash_buttons()
        self.win.selection_changed(self)
        return False

    def _trash_buttons(self):
        if self._trash:
            self._trash[0].set_sensitive(bool(self.selected()))
            self._trash[1].set_sensitive(bool(self.directory.items))

    def focused(self):
        self.win.set_active_pane(self.pane)

    def move_selection(self, ev):
        """An arrow key pressed in the preview window"""
        w = self.view
        w = {"grid": lambda: w, "compact": lambda: w, "gallery": lambda: w.grid, "list": lambda: w.tv,
             "columns": lambda: w.active.rows}[self.view_name]()
        if isinstance(w, GridView):
            w.do_key_press_event(ev)
        else:
            w.step(-1 if ev.keyval in (Gdk.KEY_Up, Gdk.KEY_Left) else 1)

    def type_ahead(self, ch):
        """Typing a name selects the file"""
        t = time.monotonic()
        buf, last = self._type
        buf = ch if t - last > 1.0 else buf + ch
        self._type = [buf, t]
        items = self.view.items
        k = buf.casefold()
        cand = [i for i in items if i.display.casefold().startswith(k)]
        if len(buf) > 1 and not cand and len(set(k)) == 1:       # same letter again: next file
            cand = [i for i in items if i.display.casefold().startswith(k[0])]
            sel = self.selected()
            if sel and sel[0] in cand:
                n = cand.index(sel[0]) + 1
                cand = cand[n:] + cand[:n]
        if not cand:
            cand = [i for i in items if k in i.display.casefold()]
        if cand:
            self.select([cand[0].uri])

    def tooltip(self, i):
        lines = [i.display, i.kind]
        if i.size_text != "–":
            lines.append(_("Size: %s") % i.size_text)
        lines.append(_("Modified: %s") % fmt_date(i.mtime))
        if self.query is not None or not model.is_real(self.uri):
            lines.append(_("Location: %s") % model.column_text(i, "origin" if self.uri == model.TRASH else "where"))
        return "\n".join(lines)

    # ------------------------------------------------------------ actions of the views
    def activate(self, items, where=None):
        self.cancel_slow()
        self.app.open_items(items, self, where)

    def context_menu(self, ev):
        self.cancel_slow()
        self.focused()
        self.win.context_menu(self, ev)

    def drop(self, uris, dest, action):
        self.app.drop(uris, dest, action, self)

    def toggle_tag(self, key, items=None):
        """Gives the files this tag instead of their old one; if all have it already, takes it away"""
        items = items or self.selected()
        if not items:
            return
        model.set_tag(items, "" if all(i.tag == key for i in items) else key)
        self.view.update_items()
        self.app.refresh_items([i.uri for i in items])
        self.win.selection_changed(self)

    # ------------------------------------------------------------ renaming in place
    def slow_click(self, item):
        if settings["slow_click_rename"] and self.can_rename([item]):
            t = Gtk.Settings.get_default().get_property("gtk-double-click-time")

            def go():
                self._slow = 0
                s = self.selected()
                if len(s) == 1 and s[0].uri == item.uri:
                    self.start_rename()
                return False
            self.cancel_slow()
            self._slow = GLib.timeout_add(t + 150, go)

    def cancel_slow(self):
        if self._slow:
            GLib.source_remove(self._slow)
            self._slow = 0

    def can_rename(self, items):
        return bool(items) and all(not i.uri.startswith(("trash:", "recent:", "network:", "computer:")) and
                                   (not i.info.has_attribute("access::can-rename") or
                                    i.info.get_attribute_boolean("access::can-rename")) for i in items)

    def start_rename(self):
        s = self.selected()
        if len(s) != 1 or not self.can_rename(s) or self.renamer:
            return
        item = s[0]
        r = self.view.item_rect(item.uri)
        if not r:
            return
        x, y, w, h, center = r
        base = self.view.root if self.view_name in ("columns", "gallery") else \
            self.view.tv if self.view_name == "list" else self.view
        ox, oy = base.translate_coordinates(self.overlay, x, y)
        e = css(Gtk.Entry(text=item.display, has_frame=False), "mf-rename")
        if center:
            e.set_alignment(0.5)
        want = e.create_pango_layout(item.display).get_pixel_size()[0] + 30
        aw = self.overlay.get_allocated_width()
        width = min(max(w, want if center else w, 110), 420, aw - 8)
        ox = max(4, min(aw - width - 4, ox + ((w - width) // 2 if center else 0)))
        e.set_size_request(width, -1)
        e.set_width_chars(1)
        e.set_halign(Gtk.Align.START)
        e.set_valign(Gtk.Align.START)
        e.set_margin_start(max(0, ox))
        self.renamer, self._late = e, False
        self.overlay.add_overlay(e)
        e.show()
        nat = e.get_preferred_height()[1]
        e.set_margin_top(max(0, int(oy + min(h, 22) / 2 - nat / 2)))
        e.grab_focus()
        stem = item.display if item.is_dir else split_ext(item.display)[0]
        e.select_region(0, len(stem))
        done = [False]

        def finish(ok, focus=True):
            if done[0]:
                return False
            done[0] = True
            name = e.get_text().strip()
            self.renamer = None
            e.destroy()
            if focus:
                self.view.grab_focus()
            if self._late:
                self.refresh()
            if ok and name and name != item.display:
                self.app.rename(item, name, self)
            return False

        def key(_w, ev):
            if ev.keyval == Gdk.KEY_Escape:
                finish(False)
                return True
            if ev.keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):      # next file
                items = self.view.items
                uris = [i.uri for i in items]
                n = uris.index(item.uri) + (1 if ev.keyval == Gdk.KEY_Tab else -1) if item.uri in uris else -1
                finish(True)
                if 0 <= n < len(items):
                    self.select([items[n].uri])
                    GLib.timeout_add(350, lambda: self.start_rename() and False)
                return True
            return False
        self._finish_rename = finish
        e.connect("activate", lambda *_a: finish(True))
        e.connect("key-press-event", key)
        e.connect("focus-out-event", lambda *_a: GLib.idle_add(finish, self.win.is_active(), False) and False)

    def cancel_rename(self):
        if self.renamer:
            self._finish_rename(False)

    def close(self):
        if self._selt:
            GLib.source_remove(self._selt)
            self._selt = 0
        self.cancel_slow()
        self.cancel_rename()
        if self.view:
            self.view.destroy_view()
        if self.directory:
            self.directory.close()
