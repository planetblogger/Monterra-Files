# Monterra Files – sidebar: favourites, locations, tags or folder tree
# License: GPL-3.0-or-later
import os

from .base import (Gdk, Gio, GLib, Gtk, Pango, TAGS, _, clear, css, debug, fmt_size, label,
                   rgba, settings, sym, tag_name, tidy, xdg_dir)
from . import dnd, model, netdrive
from .dialogs import ask_text
from .thumbs import icons

BOOKMARKS = os.path.join(GLib.get_user_config_dir(), "gtk-3.0", "bookmarks")
D = GLib.UserDirectory
XDG = [("desktop", D.DIRECTORY_DESKTOP, "Desktop"), ("documents", D.DIRECTORY_DOCUMENTS, "Documents"),
       ("downloads", D.DIRECTORY_DOWNLOAD, "Downloads"), ("music", D.DIRECTORY_MUSIC, "Music"),
       ("pictures", D.DIRECTORY_PICTURES, "Pictures"), ("videos", D.DIRECTORY_VIDEOS, "Videos")]


class Bookmarks:
    """The bookmark file shared by all GTK programs and Nemo"""

    def __init__(self):
        self.list = []              # [(address, name or "")]
        self.listeners = []
        self.read()
        self.monitor = Gio.File.new_for_path(BOOKMARKS).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.monitor.set_rate_limit(300)
        self.monitor.connect("changed", lambda *_a: self._later())
        self._t = 0

    def _later(self):
        if not self._t:
            def go():
                self._t = 0
                old = list(self.list)
                self.read()
                if old != self.list:
                    self.tell()
                return False
            self._t = GLib.timeout_add(200, go)

    def tell(self):
        for fn in list(self.listeners):
            fn()

    def read(self):
        self.list = []
        try:
            with open(BOOKMARKS, encoding="utf-8") as f:
                for line in f:
                    u, _s, n = line.rstrip("\n").partition(" ")
                    if u:
                        self.list.append((u, n))
        except (OSError, UnicodeDecodeError):
            pass

    def write(self):
        try:
            os.makedirs(os.path.dirname(BOOKMARKS), exist_ok=True)
            real = os.path.realpath(BOOKMARKS)
            tmp = real + ".monterra"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(u + (" " + n if n else "") + "\n" for u, n in self.list)
            os.replace(tmp, real)
        except OSError as e:
            debug("bookmarks:", e)
        self.tell()

    def has(self, uri):
        return any(u == uri for u, _n in self.list)

    def add(self, uri, pos=None):
        if self.has(uri):
            return
        n = "" if uri.startswith("file:") else model.location_title(uri)
        self.list.insert(len(self.list) if pos is None else pos, (uri, n))
        self.write()

    def remove(self, uri):
        self.list = [b for b in self.list if b[0] != uri]
        self.write()

    def rename(self, uri, name):
        self.list = [(u, name if u == uri else n) for u, n in self.list]
        self.write()

    def move(self, uri, pos):
        old = next((n for n, b in enumerate(self.list) if b[0] == uri), None)
        if old is None:
            return
        b = self.list.pop(old)
        self.list.insert(pos - (1 if old < pos else 0), b)
        self.write()


_bm = None


def bookmarks():
    global _bm
    if _bm is None:
        _bm = Bookmarks()
    return _bm


class Row(Gtk.ListBoxRow):
    def __init__(self, name, icon, uri=None, volume=None, mount=None, drive=None, kind="place", tag=None):
        super().__init__(can_focus=False)
        self.uri, self.name, self.volume, self.mount, self.drive, self.kind = uri, name, volume, mount, drive, kind
        self.key = None
        css(self, "mf-place")
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        h = Gtk.Box(spacing=8)
        if tag:
            dot = Gtk.DrawingArea()
            dot.set_size_request(16, 16)

            def draw(_w, cr):
                cr.arc(8, 8, 5.5, 0, 6.2832)
                Gdk.cairo_set_source_rgba(cr, rgba(tag))
                cr.fill()
            dot.connect("draw", draw)
            h.pack_start(dot, False, False, 0)
        else:
            h.pack_start(css(sym(icon, 16), "mf-place-icon"), False, False, 0)
        self.lab = label(name, ellipsize=Pango.EllipsizeMode.END)
        h.pack_start(self.lab, True, True, 0)
        self.box = h
        v.pack_start(h, False, False, 0)
        self.v = v
        self.add(v)

    def add_eject(self, cb, tip):
        b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False, valign=Gtk.Align.CENTER)
        css(b, "mf-eject")
        b.add(sym("eject", 12))
        b.set_tooltip_text(tip)
        b.connect("clicked", lambda *_a: cb())
        self.box.pack_end(b, False, False, 0)

    def add_usage(self, frac):
        lb = css(Gtk.ProgressBar(margin_start=24, margin_top=3, margin_end=4), "mf-usage")
        if frac > 0.92:
            css(lb, "full")
        lb.set_fraction(frac)
        self.v.pack_start(lb, False, False, 0)


class Section(Gtk.ListBoxRow):
    def __init__(self, key, title, collapsed, toggle):
        super().__init__(selectable=False, activatable=False, can_focus=False)
        self.uri, self.key, self.kind = None, None, "section"
        css(self, "mf-section")
        e = Gtk.EventBox(visible_window=False)
        h = Gtk.Box()
        h.pack_start(label(title), True, True, 0)
        h.pack_end(css(sym("chevron-right" if collapsed else "chevron-down", 11), "mf-chevron"), False, False, 0)
        e.add(h)
        e.connect("button-release-event", lambda _w, ev: ev.button == 1 and toggle(key))
        self.add(e)


class Places:
    """The list in the sidebar"""

    def __init__(self, win):
        self.win = win
        self.root = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        css(self.root, "mf-places")
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.set_activate_on_single_click(True)
        self.root.add(self.list)
        self.vm = Gio.VolumeMonitor.get()
        self.sigs = [self.vm.connect(s, lambda *_a: self.later()) for s in
                     ("mount-added", "mount-removed", "mount-changed", "volume-added", "volume-removed",
                      "volume-changed", "drive-connected", "drive-disconnected", "drive-changed")]
        bookmarks().listeners.append(self.build)
        self.closed = False
        self._t = 0
        self.mark = None
        self.insert = None          # place for a dropped bookmark
        self._drag_row = None
        self.list.connect("row-activated", self._activated)
        self.list.connect("button-press-event", self._press)
        self.list.connect("button-release-event", self._release)
        self.list.connect("motion-notify-event", self._motion)
        self.dest = dnd.Dest(self.list, self._target, self._mark, self._dropped, hover=self._hover)
        dnd.make_source(self.list)
        self.usage_timer = GLib.timeout_add_seconds(60, self._usage_tick)
        self.build()

    def close(self):
        self.closed = True
        for s in self.sigs:
            self.vm.disconnect(s)
        bookmarks().listeners.remove(self.build)
        GLib.source_remove(self.usage_timer)
        if self._t:
            GLib.source_remove(self._t)
        self.list.destroy()             # GTK only takes it out of its frame, and the window would stay in memory

    def _usage_tick(self):
        if self.win.is_active():
            self.later()
        return True

    def later(self):
        if not self._t and not self.closed:
            def go():
                self._t = 0
                self.build()
                return False
            self._t = GLib.timeout_add(150, go)

    # ------------------------------------------------------------ contents
    def build(self):
        clear(self.list)
        hidden = settings["sidebar_hidden"]
        closed = settings["sidebar_collapsed"]
        add = self.list.add

        def section(key, title, rows):
            rows = [r for r in rows if r is not None]
            if not rows:
                return
            add(Section(key, title, key in closed, self._toggle))
            if key not in closed:
                for r in rows:
                    add(r)

        def place(key, *a, **kw):
            if key in hidden:
                return None
            r = Row(*a, **kw)
            r.key = key
            return r
        home = GLib.get_home_dir()
        fav = [place("recent", _("Recents"), "clock", model.RECENT),
               place("starred", _("Starred"), "star", model.STARRED) if model.starred().x else None,
               place("home", GLib.get_user_name(), "house", GLib.filename_to_uri(home, None))]
        used = set()
        for key, d, n in XDG:
            p = xdg_dir(d)
            if p:
                u = GLib.filename_to_uri(p, None)
                used.add(u)
                fav.append(place(key, _(n), key, u))
        for u, n in bookmarks().list:
            if u in used:
                continue
            r = Row(n or model.location_title(u), "folder" if u.startswith("file:") else "server", u, kind="bookmark")
            fav.append(r)
        section("favorites", _("Favourites"), fav)
        section("locations", _("Locations"), self._locations(place))
        section("tags", _("Tags"), [place("tags", tag_name(k), None, model.TAGGED + k, kind="tag", tag=c)
                                    for k, c, _n in TAGS])
        self.list.show_all()
        self.select(self.win.tab.uri if self.win.tab else None)

    def _toggle(self, key):
        c = settings["sidebar_collapsed"]
        settings["sidebar_collapsed"] = [k for k in c if k != key] if key in c else c + [key]
        GLib.idle_add(lambda: self.build() and False)

    def _locations(self, place):
        rows = [place("computer", _("Computer"), "computer", model.COMPUTER)]
        r = place("root", _("File system"), "drive", "file:///")
        if r:
            self._usage(r, "/")
            rows.append(r)
        seen = set()

        def add_volume(v):
            m = v.get_mount()
            key = v.get_identifier("unix-device") or v.get_uuid() or v.get_name()
            if key in seen or (m and m.is_shadowed()):
                return
            seen.add(key)
            if m:
                rows.append(self._mount_row(m, v))
            else:
                rows.append(self._volume_row(v))
        for d in self.vm.get_connected_drives():
            vols = d.get_volumes()
            for v in vols:
                add_volume(v)
            if not vols and d.is_media_removable() and not d.is_media_check_automatic():
                rows.append(Row(d.get_name(), "drive-usb", drive=d, kind="drive"))
        for v in self.vm.get_volumes():
            if v.get_drive() is None:
                add_volume(v)
        for m in self.vm.get_mounts():
            if m.get_volume() is None and not m.is_shadowed():
                root = m.get_root()
                if root.get_uri() not in seen:
                    seen.add(root.get_uri())
                    rows.append(self._mount_row(m, None))
        rows.append(place("network", _("Network"), "network", model.NETWORK))
        t = place("trash", _("Trash"), "trash", model.TRASH)
        if t:
            rows.append(t)
        return rows

    def _icon(self, gicon, drive):
        n = " ".join(gicon.get_names()) if isinstance(gicon, Gio.ThemedIcon) else ""
        if "optical" in n or "cd" in n or "dvd" in n:
            return "disc"
        if "phone" in n or "camera" in n or "player" in n:
            return "phone"
        if "remote" in n or "network" in n or "server" in n:
            return "server"
        if drive is not None and drive.is_removable() or "removable" in n or "usb" in n:
            return "drive-usb"
        return "drive"

    def _mount_row(self, m, v):
        d = m.get_drive()
        r = Row(m.get_name(), self._icon(m.get_icon(), d), m.get_root().get_uri(), v, m, d, "mount")
        p = m.get_root().get_path()
        if p and m.get_root().is_native():
            self._usage(r, p)
        if m.can_eject() or m.can_unmount():
            r.add_eject(lambda: self.win.app.unmount(r, self.win),
                        _("Safely remove") if d and d.can_stop() else _("Eject") if m.can_eject() else _("Unmount"))
        return r

    def _volume_row(self, v):
        d = v.get_drive()
        r = Row(v.get_name(), self._icon(v.get_icon(), d), None, v, None, d, "volume")
        css(r, "mf-unmounted")
        if d and d.is_removable() and (v.can_eject() or d.can_stop()):
            r.add_eject(lambda: self.win.app.unmount(r, self.win), _("Safely remove"))
        return r

    def _usage(self, r, path):
        total, avail, free = netdrive.space(path, self.later) or (0, 0, 0)
        if total:
            r.add_usage(1 - free / total)
            r.set_tooltip_text(_("%s free of %s") % (fmt_size(avail), fmt_size(total)))

    def select(self, uri):
        for r in self.list.get_children():
            if r.uri is not None and r.uri == uri:
                self.list.select_row(r)
                return
        self.list.unselect_all()

    # ------------------------------------------------------------ mouse
    def _activated(self, _l, r):
        if r.kind != "section":
            self.open(r)

    def open(self, r, where=None):
        if r.uri:
            self.win.app.open_location(r.uri, self.win, where)
        elif r.volume is not None or r.drive is not None:
            self.win.app.mount_row(r, self.win, where)

    def _press(self, _w, ev):
        r = self.list.get_row_at_y(int(ev.y))
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self._drag_row = (r, ev.x, ev.y) if r is not None and r.uri and r.kind != "tag" else None
            return False
        if r is None or r.kind == "section":
            if ev.button == 3:
                self._section_menu(ev)
                return True
            return False
        if ev.button == 2:
            self.open(r, "tab")
            return True
        if ev.button == 3 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.menu(r, ev)
            return True
        return False

    def _release(self, *_a):
        self._drag_row = None
        return False

    def _motion(self, _w, ev):
        d = self._drag_row
        if d and ev.state & Gdk.ModifierType.BUTTON1_MASK and \
                self.list.drag_check_threshold(int(d[1]), int(d[2]), int(ev.x), int(ev.y)):
            self._drag_row = None
            dnd.current = [d[0].uri]
            tl = Gtk.TargetList.new([])
            tl.add_uri_targets(0)
            ctx = self.list.drag_begin_with_coordinates(tl, Gdk.DragAction.LINK | Gdk.DragAction.COPY, 1, ev,
                                                        int(d[1]), int(d[2]))
            if ctx:
                Gtk.drag_set_icon_surface(ctx, icons.named("folder", 32, self.list.get_scale_factor()))
        return False

    # ------------------------------------------------------------ drag and drop
    def _target(self, _x, y):
        r = self.list.get_row_at_y(int(y))
        uris = dnd.current or self.dest.uris or []
        self.insert = None
        if r is None:
            return None, None
        a = r.get_allocation()
        rel = (y - a.y) / max(1, a.height)
        ours = {b[0] for b in bookmarks().list}
        fav = r.kind == "bookmark" or r.key in {k for k, _d, _n in XDG}
        folders = bool(uris) and len(uris) == 1 and Gio.File.new_for_uri(uris[0]).query_file_type(0, None) == \
            Gio.FileType.DIRECTORY
        if fav and folders and (rel < 0.25 or rel > 0.75 or uris[0] in ours):
            n = next((k for k, b in enumerate(bookmarks().list) if b[0] == r.uri), None)
            self.insert = 0 if n is None else n + (rel > 0.5)
            return "monterra-bookmark:", (r, "before" if rel < 0.5 else "after")
        if r.kind == "section" or not r.uri or r.uri in (model.RECENT, model.COMPUTER, model.NETWORK):
            return None, None
        return r.uri, (r, "into")

    def _mark(self, m):
        if self.mark:
            for c in ("mf-drop-into", "mf-drop-before", "mf-drop-after"):
                self.mark[0].get_style_context().remove_class(c)
        self.mark = m
        if m:
            css(m[0], "mf-drop-" + m[1])

    def _hover(self, m):
        if m[1] == "into":
            self.open(m[0])

    def _dropped(self, uris, dest, action):
        if dest == "monterra-bookmark:":
            pos = self.insert
            if bookmarks().has(uris[0]):
                bookmarks().move(uris[0], pos)
            else:
                bookmarks().add(uris[0], pos)
            return
        self.win.app.drop(uris, dest, action, self.win.tab)

    # ------------------------------------------------------------ menus
    def _section_menu(self, ev):
        m = Gtk.Menu()
        names = [("recent", _("Recents")), ("starred", _("Starred")), ("home", _("Home folder"))] + \
            [(k, _(n)) for k, _d, n in XDG] + [("computer", _("Computer")), ("root", _("File system")),
                                               ("network", _("Network")), ("trash", _("Trash")), ("tags", _("Tags"))]
        for k, n in names:
            i = Gtk.CheckMenuItem(label=n, active=k not in settings["sidebar_hidden"])
            i.connect("toggled", lambda _i, key=k: self._hide(key))
            m.append(i)
        m.show_all()
        tidy(m)
        m.attach_to_widget(self.list, None)
        m.popup_at_pointer(ev)

    def _hide(self, key):
        h = settings["sidebar_hidden"]
        settings["sidebar_hidden"] = [x for x in h if x != key] if key in h else h + [key]
        self.win.app.each_window(lambda w: w.places.build())

    def menu(self, r, ev):
        m = Gtk.Menu()
        app, win = self.win.app, self.win

        def item(text, fn, ok=True):
            i = Gtk.MenuItem(label=text, sensitive=ok)
            i.connect("activate", lambda *_a: fn())
            m.append(i)

        def sep():
            m.append(Gtk.SeparatorMenuItem())
        item(_("Open"), lambda: self.open(r))
        item(_("Open in new tab"), lambda: self.open(r, "tab"))
        item(_("Open in new window"), lambda: self.open(r, "window"))
        sep()
        if r.kind == "bookmark":
            item(_("Rename …"), lambda: self._rename(r))
            item(_("Remove from sidebar"), lambda: bookmarks().remove(r.uri))
        elif r.kind == "tag":
            item(_("Rename …"), lambda: self._rename_tag(r))
        elif r.kind == "place":
            item(_("Hide"), lambda: self._hide(r.key))
        if r.kind in ("mount", "volume", "drive"):
            if r.mount is None:
                item(_("Mount"), lambda: app.mount_row(r, win, "none"))
            elif r.mount.can_unmount():
                item(_("Unmount"), lambda: app.unmount(r, win, "unmount"))
            d = r.drive
            if r.mount and r.mount.can_eject() or r.volume and r.volume.can_eject() or d and d.can_eject():
                item(_("Eject"), lambda: app.unmount(r, win, "eject"))
            if d and d.can_stop():
                item(_("Safely remove"), lambda: app.unmount(r, win, "stop"))
            dev = r.volume.get_identifier("unix-device") if r.volume else None
            if dev and app.has_program("mintstick") and d and d.is_removable():
                item(_("Format …"), lambda: app.run_program(["mintstick", "-m", "format"], win))
            elif dev and app.has_program("gnome-disks"):
                item(_("Format …"), lambda: app.run_program(
                    ["gnome-disks", "--block-device", dev, "--format-device"], win))
        if r.uri == model.TRASH:
            item(_("Empty trash"), lambda: app.empty_trash(win))
        if r.uri and r.uri.startswith("file:"):
            sep()
            item(_("Open in terminal"), lambda: app.open_terminal(r.uri, win))
            item(_("Properties"), lambda: app.properties([r.uri], win))
        m.show_all()
        tidy(m)
        m.attach_to_widget(self.list, None)
        m.popup_at_pointer(ev)

    def _rename(self, r):
        n = ask_text(self.win, _("Rename bookmark"), r.name, _("Rename"))
        if n is not None:
            bookmarks().rename(r.uri, n)

    def _rename_tag(self, r):
        k = r.uri[len(model.TAGGED):]
        n = ask_text(self.win, _("Rename tag"), r.name, _("Rename"))
        if n is not None:
            names = dict(settings["tag_names"])
            names[k] = n
            settings["tag_names"] = names
            self.win.app.each_window(lambda w: w.places.build())


class Tree:
    """Folder tree in the sidebar"""

    def __init__(self, win):
        self.win = win
        self.store = Gtk.TreeStore(str, str, str)        # address, name, icon
        self.tv = Gtk.TreeView(model=self.store, headers_visible=False, enable_search=False)
        css(self.tv, "mf-tree")
        col = Gtk.TreeViewColumn()
        r = Gtk.CellRendererPixbuf(xpad=3)
        col.pack_start(r, False)
        col.add_attribute(r, "icon-name", 2)
        t = Gtk.CellRendererText(ypad=4)
        col.pack_start(t, True)
        col.add_attribute(t, "text", 1)
        self.tv.append_column(col)
        self.root = Gtk.ScrolledWindow()
        css(self.root, "mf-places")
        self.root.add(self.tv)
        self.busy = False
        for uri, n, ic in ((GLib.filename_to_uri(GLib.get_home_dir(), None), GLib.get_user_name(), "user-home"),
                           ("file:///", _("File system"), "drive-harddisk")):
            self._node(None, uri, n, ic)
        self.tv.connect("test-expand-row", self._expand)
        self.tv.connect("row-collapsed", self._collapsed)
        self.tv.get_selection().connect("changed", self._changed)
        self.tv.connect("button-press-event", self._press)
        dnd.Dest(self.tv, self._target, self._mark, lambda u, d, a: win.app.drop(u, d, a, win.tab),
                 hover=lambda p: self.tv.expand_row(p, False))

        self._t = 0
        self._syncing = False

    def close(self):
        if self._t:
            GLib.source_remove(self._t)

    def later(self):
        """Something has changed in the folder shown by the tab"""
        if not self._t:
            def go():
                self._t = 0
                self.build()
                return False
            self._t = GLib.timeout_add(300, go)

    def build(self):
        """Adopts new and deleted folders; what is unfolded stays unfolded"""
        def walk(row):
            if self._filled(row.iter):
                self._sync(row.iter)
                for c in row.iterchildren():
                    walk(c)
        for top in self.store:
            walk(top)

    def _node(self, parent, uri, name, icon="folder", pos=-1):
        it = self.store.insert(parent, pos, [uri, name, icon])
        self.store.append(it, ["", "", ""])
        return it

    def _filled(self, it):
        c = self.store.iter_children(it)
        return c is not None and self.store[c][0] != ""

    def _sync(self, it):
        """The rows below “it” become the folders that exist"""
        m = self.store
        path = Gio.File.new_for_uri(m[it][0]).get_path()
        names, drives = [], netdrive.drives_in(path) if netdrive.usable(path) else {}
        try:
            if netdrive.usable(path):
                with os.scandir(path) as s:
                    names = [e.name for e in s if (settings["show_hidden"] or not e.name.startswith(".")) and
                             (e.name in drives or e.is_dir())]
        except OSError:
            pass
        want = [(GLib.filename_to_uri(os.path.join(path, n), None), n) for n in sorted(names, key=model.natural_key)]
        uris = {u for u, _n in want}
        self._syncing = True            # without rows GTK folds the node up
        for row in [Gtk.TreeRowReference.new(m, r.path) for r in m[it].iterchildren() if r[0] not in uris]:
            m.remove(m.get_iter(row.get_path()))
        have = {r[0] for r in m[it].iterchildren()}
        for n, (u, name) in enumerate(want):
            if u not in have:
                self._node(it, u, GLib.filename_display_name(name), pos=n)
        if not want:
            m.append(it, ["", "", ""])
        self._syncing = False

    def _expand(self, _tv, it, _p):
        if not self._filled(it):
            self._sync(it)
        return not self._filled(it)

    def _child(self, it, uri):
        return next((r.iter for r in self.store[it].iterchildren() if r[0] == uri), None)

    def _collapsed(self, _tv, it, _p):
        if self._syncing:
            return
        while self.store.iter_has_child(it):
            self.store.remove(self.store.iter_children(it))
        self.store.append(it, ["", "", ""])

    def _changed(self, sel):
        m, it = sel.get_selected()
        if it is not None and not self.busy and m[it][0] and m[it][0] != self.win.tab.uri:
            uri = m[it][0]
            GLib.idle_add(lambda: self.win.tab.browse(uri) and False)

    def select(self, uri):
        """Unfolds down to the current folder"""
        self.busy = True
        self.tv.get_selection().unselect_all()
        if uri and uri.startswith("file:"):
            f = Gio.File.new_for_uri(uri)
            for top in self.store:
                r = Gio.File.new_for_uri(top[0])
                if f.equal(r) or f.has_prefix(r):
                    rel = r.get_relative_path(f)
                    it = top.iter
                    for part in rel.split("/") if rel else []:
                        r = r.get_child(part)
                        c = self._child(it, r.get_uri())
                        if c is None:                   # not unfolded yet, or a new folder
                            self._sync(it)
                            c = self._child(it, r.get_uri())
                        self.tv.expand_row(self.store.get_path(it), False)
                        if c is None:
                            break
                        it = c
                    p = self.store.get_path(it)
                    self.tv.get_selection().select_path(p)
                    self.tv.scroll_to_cell(p, None, False, 0, 0)
                    break
        self.busy = False

    def _press(self, _w, ev):
        p = self.tv.get_path_at_pos(int(ev.x), int(ev.y))
        if p and ev.button == 2:
            self.win.app.open_location(self.store[p[0]][0], self.win, "tab")
            return True
        return ev.button == 3

    def _target(self, x, y):
        p = self.tv.get_path_at_pos(*self.tv.convert_widget_to_bin_window_coords(x, y))
        return (self.store[p[0]][0], p[0]) if p else (None, None)

    def _mark(self, p):
        self.tv.set_drag_dest_row(p, Gtk.TreeViewDropPosition.INTO_OR_AFTER)
