# Monterra Files – properties window
# License: GPL-3.0-or-later
import grp
import hashlib
import os
import pwd
import threading

from .base import (Gdk, Gio, GLib, Gtk, _, confirm, css, debug, fmt_date, fmt_size, label, ngettext, tidy)
from . import model, ops
from .preview import Picture, TagRow, details

EMBLEMS = ["emblem-default", "emblem-favorite", "emblem-important", "emblem-urgent", "emblem-new", "emblem-documents",
           "emblem-photos", "emblem-package", "emblem-shared", "emblem-mail", "emblem-web", "emblem-system"]
ACCESS = [("None", 0), ("Read only", 4), ("Read and write", 6)]


class Properties(Gtk.Window):
    def __init__(self, app, items, win=None):
        one = items[0] if len(items) == 1 else None
        super().__init__(title=_("Properties"), transient_for=win, resizable=True, type_hint=Gdk.WindowTypeHint.DIALOG)
        self.app, self.items, self.one = app, items, one
        self.stop = Gio.Cancellable()
        css(self, "mf-window")
        self.set_default_size(400, 640)
        self.set_titlebar(Gtk.HeaderBar(show_close_button=True, title=_("Properties")))
        self.connect("destroy", lambda *_a: (self.stop.cancel(), self.box.destroy()))     # GTK leaves the box over
        self.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and (self.destroy() or True))
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.add(sw)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=18)
        sw.add(self.box)
        self._head()
        self._general()
        if all(i.info.has_attribute("unix::mode") for i in items) and all(i.target.is_native() for i in items):
            self._permissions()
        if one and not one.is_dir:
            self._open_with()
        if all(model.is_real(i.target_uri) for i in items):
            self._emblems()
        if one and not one.is_dir and one.path:
            self._checksums()
        self.show_all()
        self.set_focus(None)

    def _section(self, title, open_=False):
        e = Gtk.Expander(expanded=open_)
        e.set_label_widget(label(title, "mf-bold"))
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=6, margin_start=16, margin_bottom=6)
        e.add(b)
        self.box.pack_start(Gtk.Separator(), False, False, 0)
        self.box.pack_start(e, False, False, 0)
        return b, e

    def _grid(self):
        g = Gtk.Grid(column_spacing=12, row_spacing=6)
        g.n = 0
        return g

    def _add(self, g, k, v):
        a = label(k, "mf-dim", valign=Gtk.Align.START)
        b = label(v, wrap=True, selectable=True, can_focus=False, hexpand=True) if isinstance(v, str) else v
        if isinstance(v, str):
            b.set_max_width_chars(30)
        g.attach(a, 0, g.n, 1, 1)
        g.attach(b, 1, g.n, 1, 1)
        g.n += 1
        return b

    # ------------------------------------------------------------ sections
    def _head(self):
        i = self.items[0]
        h = Gtk.Box(spacing=14)
        self.pic = Picture(72)
        self.pic.show_item(i)
        b = css(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "mf-iconbtn")
        b.add(self.pic)
        b.set_tooltip_text(_("Choose another icon"))
        b.set_sensitive(all(model.is_real(x.target_uri) for x in self.items))
        b.connect("clicked", self._icon_menu)
        h.pack_start(b, False, False, 0)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, valign=Gtk.Align.CENTER)
        if self.one:
            real = model.is_real(i.uri) and i.gfile.get_parent() is not None
            e = Gtk.Entry(text=i.display, editable=real, has_frame=real, width_chars=24)
            if real:
                e.connect("activate", self._rename)
            v.pack_start(e, False, False, 0)
        else:
            v.pack_start(label(ngettext("%d item", "%d items", len(self.items)), "mf-info-title"), False, False, 0)
        kinds = {x.kind for x in self.items}
        v.pack_start(label(kinds.pop() if len(kinds) == 1 else _("Different types"), "mf-dim", wrap=True), False, False, 0)
        h.pack_start(v, True, True, 0)
        self.box.pack_start(h, False, False, 0)

    def _rename(self, e):
        n = e.get_text().strip()
        if n and n != self.one.display:
            def done(job):
                if job.results:
                    new = model.query_item(Gio.File.new_for_uri(job.results[0]))
                    if new:
                        self.one = self.items[0] = new
            self.app.rename(self.one, n, None, done, self)

    def _icon_menu(self, b):
        m = Gtk.Menu()
        a = Gtk.MenuItem(label=_("Choose picture …"))
        a.connect("activate", lambda *_a: self._pick_icon())
        r = Gtk.MenuItem(label=_("Standard icon"))
        r.connect("activate", lambda *_a: self._set_icon(None))
        m.append(a)
        m.append(r)
        m.show_all()
        tidy(m)
        m.attach_to_widget(b, None)
        m.popup_at_widget(b, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)

    def _pick_icon(self):
        d = Gtk.FileChooserNative.new(_("Choose picture"), self, Gtk.FileChooserAction.OPEN, None, None)
        f = Gtk.FileFilter()
        f.set_name(_("Pictures"))
        f.add_pixbuf_formats()
        d.add_filter(f)
        if d.run() == Gtk.ResponseType.ACCEPT:
            self._set_icon(d.get_uri())
        d.destroy()

    def _set_icon(self, uri):
        for i in self.items:
            self.app.set_custom_icon(i, uri)
        new = model.query_item(self.items[0].gfile)
        if new:
            self.pic.show_item(new)

    def _general(self):
        b, _e = self._section(_("General"), True)
        g = self._grid()
        b.pack_start(g, False, False, 0)
        i = self.items[0]
        if self.one and not i.is_dir:
            self._add(g, _("Type"), i.ctype)
        self.size = self._add(g, _("Size"), "…")
        if any(x.is_dir for x in self.items):
            self.contents = self._add(g, _("Contents"), "…")
            threading.Thread(target=self._measure, daemon=True).start()
        else:
            s = sum(x.size for x in self.items if x.size > 0)
            self.size.set_text("%s (%s)" % (fmt_size(s), ngettext("%d byte", "%d bytes", s)))
        par = i.target.get_parent()
        if par:
            self._add(g, _("Location"), model.nice_path(par))
        if self.one:
            t = i.info.get_symlink_target() if i.is_link else None
            if t:
                self._add(g, _("Points to"), t)
            o = i.info.get_attribute_byte_string("trash::orig-path")
            if o:
                self._add(g, _("Original location"), os.path.dirname(o))
            for k, d in ((_("Created"), i.date("created")), (_("Modified"), i.mtime), (_("Opened"), i.date("access"))):
                if d:
                    self._add(g, k, fmt_date(d, "long"))
            if i.is_dir:
                try:
                    f = i.target.query_filesystem_info("filesystem::*", None)
                    self._add(g, _("Free space"), _("%s of %s") % (
                        fmt_size(f.get_attribute_uint64("filesystem::free")), fmt_size(f.get_attribute_uint64("filesystem::size"))) +
                        " (%s)" % f.get_attribute_as_string("filesystem::type"))
                except (GLib.Error, TypeError):
                    pass
            else:
                def work():
                    d = details(i)
                    GLib.idle_add(lambda: self.stop.is_cancelled() or ([self._add(g, k, v) for k, v in d], g.show_all())
                                  and False)
                if i.path:
                    threading.Thread(target=work, daemon=True).start()
        self.box.show_all()

    def _measure(self):
        files = dirs = size = 0
        errors = False
        last = GLib.get_monotonic_time()
        N = Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS

        def show(end):
            def go():
                if not self.stop.is_cancelled():
                    self.size.set_text(fmt_size(size) + ("" if end else " …"))
                    t = ngettext("%d file", "%d files", files) + ", " + ngettext("%d folder", "%d folders", dirs)
                    self.contents.set_text(t + ("\n" + _("Some contents cannot be read.") if errors and end else ""))
                return False
            GLib.idle_add(go)
        stack = []
        for x in self.items:
            f = x.target
            if x.is_dir and x.is_link and self.one and x.path:
                stack.append(Gio.File.new_for_path(os.path.realpath(x.path)))     # what the link points to
            elif x.is_dir and not x.is_link:
                stack.append(f)
            else:
                try:
                    size += f.query_info("standard::size", N, None).get_size()
                    files += 1
                except GLib.Error:
                    errors = True
        while stack and not self.stop.is_cancelled():
            f = stack.pop()
            try:
                en = f.enumerate_children("standard::name,standard::type,standard::size", N, self.stop)
                for c in en:
                    if c.get_file_type() == Gio.FileType.DIRECTORY:
                        dirs += 1
                        stack.append(f.get_child(c.get_name()))
                    else:
                        files += 1
                        size += c.get_size()
                en.close(None)
            except GLib.Error:
                errors = True
            if GLib.get_monotonic_time() - last > 200000:
                last = GLib.get_monotonic_time()
                show(False)
        show(True)

    def _permissions(self):
        b, _e = self._section(_("Permissions"))
        i = self.items[0]
        mode = i.info.get_attribute_uint32("unix::mode")
        uid, gid = i.info.get_attribute_uint32("unix::uid"), i.info.get_attribute_uint32("unix::gid")
        me, root = os.getuid(), os.getuid() == 0
        mine = all(x.info.get_attribute_uint32("unix::uid") == me for x in self.items) or root
        g = self._grid()
        b.pack_start(g, False, False, 0)
        isdir = all(x.is_dir for x in self.items)

        def run(**kw):                  # the files at this moment: they may have been renamed above
            self.app.start(ops.Permissions([x.target for x in self.items], **kw), None, parent=self)

        def names(entries, cur, change, ok):
            c = Gtk.ComboBoxText(sensitive=ok)
            for k, n in entries:
                c.append(str(k), n)
            if str(cur) not in {str(k) for k, _n in entries}:
                c.append(str(cur), str(cur))
            c.set_active_id(str(cur))
            c.connect("changed", lambda w: change(int(w.get_active_id())))
            return c
        if root:
            users = sorted(((p.pw_uid, p.pw_name) for p in pwd.getpwall()), key=lambda x: x[1])
            self._add(g, _("Owner"), names(users, uid, lambda v: run(uid=v), True))
        else:
            try:
                self._add(g, _("Owner"), pwd.getpwuid(uid).pw_name)
            except KeyError:
                self._add(g, _("Owner"), str(uid))
        groups = [(x.gr_gid, x.gr_name) for x in grp.getgrall()] if root else []
        if not root:
            for n in os.getgroups():
                try:
                    groups.append((n, grp.getgrgid(n).gr_name))
                except KeyError:
                    pass
        for shift, who in ((6, _("Access of the owner")), (3, _("Access of the group")), (0, _("Access of others"))):
            cur = mode >> shift & 7
            c = Gtk.ComboBoxText(sensitive=mine)
            vals = [(_(n), v) for n, v in ACCESS if not (shift == 6 and v == 0)] if not isdir else \
                [(_("None"), 0), (_("See names only"), 4), (_("Open and read"), 5), (_("Create and delete files"), 7)]
            have = cur if isdir else cur & 6
            if have not in [v for _n, v in vals]:
                vals.append(("r" * bool(have & 4) + "w" * bool(have & 2) + "x" * bool(have & 1) or "–", have))
            for n, v in vals:
                c.append(str(v), n)
            c.set_active_id(str(have))

            def change(w, s=shift):
                v = int(w.get_active_id())
                keep = 0 if isdir else 1 << s
                fn = lambda m: m & ~(7 << s) | (m & keep) | v << s      # noqa: E731
                run(file_mode=fn, dir_mode=fn)
            c.connect("changed", change)
            self._add(g, who, c)
            if shift == 3:
                self._add(g, _("Group"), names(sorted(groups, key=lambda x: x[1]), gid,
                                               lambda v: run(gid=v), mine))
        if not isdir:
            x = Gtk.CheckButton(label=_("May be run as a program"), active=bool(mode & 0o100), sensitive=mine)

            def execute(w):
                on = w.get_active()
                fn = lambda m: m | (m & 0o444) >> 2 if on else m & ~0o111       # noqa: E731
                run(file_mode=fn)
            x.connect("toggled", execute)
            b.pack_start(x, False, False, 0)
        else:
            r = Gtk.Button(label=_("Apply to everything inside"), halign=Gtk.Align.START, sensitive=mine)

            def deep(*_a):
                new = model.query_item(self.items[0].gfile)
                m = new.info.get_attribute_uint32("unix::mode") & 0o777
                if confirm(self, _("Change the permissions of all contents?"),
                           _("All files and folders inside get the same access as this folder."), _("Change"), False):
                    fm = m & 0o666
                    run(file_mode=lambda o: o & ~0o777 | fm | (o & 0o111 & (fm & 0o444) >> 2),
                        dir_mode=lambda o: o & ~0o777 | m, recursive=True)
            r.connect("clicked", deep)
            b.pack_start(r, False, False, 0)
        if not mine:
            b.pack_start(label(_("Only the owner can change the permissions."), "mf-dim", wrap=True), False, False, 0)

    def _open_with(self):
        b, _e = self._section(_("Open with"))
        ct = self.one.ctype
        cur = Gio.AppInfo.get_default_for_type(ct, False)
        c = Gtk.AppChooserButton(content_type=ct, show_dialog_item=True, show_default_item=True)
        b.pack_start(c, False, False, 0)
        s = Gtk.Button(label=_("Use for all files of this type"), halign=Gtk.Align.START)

        def set_default(*_a):
            a = c.get_app_info()
            if a:
                try:
                    a.set_as_default_for_type(ct)
                    s.set_sensitive(False)
                except GLib.Error as e:
                    debug(e)
        s.connect("clicked", set_default)
        s.set_sensitive(False)
        c.connect("changed", lambda w: s.set_sensitive(bool(w.get_app_info() and not (cur and w.get_app_info().equal(cur)))))
        b.pack_start(s, False, False, 0)
        b.pack_start(label(_("File type: %s") % Gio.content_type_get_description(ct), "mf-dim", wrap=True), False, False, 0)

    def _emblems(self):
        b, _e = self._section(_("Tags and emblems"))
        w = self.app.get_active_window()
        tab = getattr(w, "tab", None)
        if tab is not None:
            t = TagRow(tab)
            t.show_items(self.items)
            b.pack_start(t, False, False, 0)
        f = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8, min_children_per_line=6)
        theme = Gtk.IconTheme.get_default()
        for n in EMBLEMS:
            if not theme.has_icon(n):
                continue
            t = Gtk.ToggleButton(relief=Gtk.ReliefStyle.NONE, active=all(n in i.custom_emblems for i in self.items))
            t.add(Gtk.Image.new_from_icon_name(n, Gtk.IconSize.LARGE_TOOLBAR))
            t.connect("toggled", self._emblem, n)
            f.add(t)
        b.pack_start(f, False, False, 0)

    def _emblem(self, w, name):
        for i in self.items:
            e = [x for x in i.custom_emblems if x != name] + ([name] if w.get_active() else [])
            try:
                info = Gio.FileInfo()
                if e:
                    info.set_attribute_stringv("metadata::emblems", e)
                    i.target.set_attributes_from_info(info, 0, None)
                    i.info.set_attribute_stringv("metadata::emblems", e)
                else:
                    self.app.unset_attribute(i.target, "metadata::emblems")
                    i.info.remove_attribute("metadata::emblems")
            except GLib.Error as err:
                debug(err)
        self.app.refresh_items([i.uri for i in self.items])

    def _checksums(self):
        b, e = self._section(_("Checksums"))
        g = self._grid()
        b.pack_start(g, False, False, 0)
        labs = {n: self._add(g, n.upper().replace("SHA", "SHA-"), "…") for n in ("md5", "sha1", "sha256")}
        for w in labs.values():
            css(w, "mf-mono")
        cmp_ = Gtk.Entry(placeholder_text=_("Paste a checksum to compare"))
        res = label("", "mf-dim")
        b.pack_start(cmp_, False, False, 0)
        b.pack_start(res, False, False, 0)

        def check(*_a):
            t = cmp_.get_text().strip().lower()
            hit = t and any(t == w.get_text() for w in labs.values())
            res.set_text("" if not t else _("The checksum matches.") if hit else _("The checksum does not match."))
        cmp_.connect("changed", check)

        def work(path):
            hs = {n: hashlib.new(n) for n in labs}
            try:
                with open(path, "rb") as f:
                    while not self.stop.is_cancelled():
                        d = f.read(1 << 20)
                        if not d:
                            break
                        for h in hs.values():
                            h.update(d)
                    else:
                        return
                out = {n: h.hexdigest() for n, h in hs.items()}
            except OSError as err:
                out = {n: str(err) for n in hs}
            GLib.idle_add(lambda: self.stop.is_cancelled() or ([labs[n].set_text(v) for n, v in out.items()], check())
                          and False)
        started = []

        def opened(*_a):
            if e.get_expanded() and not started:
                started.append(1)
                threading.Thread(target=work, args=(self.one.path,), daemon=True).start()
        e.connect("notify::expanded", opened)
