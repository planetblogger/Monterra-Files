# Monterra Files – smaller dialogs: rename many, connect to server, preferences …
# License: GPL-3.0-or-later
import fnmatch
import os
import re

from .base import (Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, ROOT, _, css, fmt_date, label, local_time, ngettext, settings,
                   split_ext)
from . import VERSION, model, nemoext, ops


def ask_text(parent, title, text="", ok=None, hint=None):
    d = Gtk.Dialog(title=title, transient_for=parent, modal=True, use_header_bar=False, resizable=False)
    d.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
    css(d.add_button(ok or _("OK"), Gtk.ResponseType.OK), "suggested-action")
    d.set_default_response(Gtk.ResponseType.OK)
    b = d.get_content_area()
    b.set_property("margin", 16)
    b.set_spacing(8)
    if hint:
        b.pack_start(label(hint, "mf-dim", wrap=True), False, False, 0)
    e = Gtk.Entry(text=text, activates_default=True, width_chars=34)
    b.pack_start(e, False, False, 0)
    d.show_all()
    r = d.run()
    t = e.get_text().strip()
    d.destroy()
    return t if r == Gtk.ResponseType.OK and t else None


def ask_pattern(win):
    t = ask_text(win, _("Select by pattern"), "*.", _("Select"), _("Examples: *.jpg   report*   photo?.png"))
    if t:
        r = re.compile(fnmatch.translate(t), re.I)
        win.tab.select([i.uri for i in win.tab.view.items if r.match(i.display)])


class BulkRename(Gtk.Dialog):
    """Rename many files: replace text, add text or number them"""

    def __init__(self, win, items):
        super().__init__(title=ngettext("Rename %d item", "Rename %d items", len(items)), transient_for=win,
                         modal=True, use_header_bar=False)
        self.win, self.items = win, items
        self.set_default_size(620, 460)
        self.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        self.ok = css(self.add_button(_("Rename"), Gtk.ResponseType.OK), "suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)
        b = self.get_content_area()
        b.set_property("margin", 16)
        b.set_spacing(12)
        self.stack = Gtk.Stack(vhomogeneous=True)
        sw = Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.CENTER)
        b.pack_start(sw, False, False, 0)
        b.pack_start(self.stack, False, False, 0)

        def entry(hint, text=""):
            e = Gtk.Entry(placeholder_text=hint, text=text, hexpand=True, activates_default=True)
            e.connect("changed", lambda *_a: self.update())
            return e
        g = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.find, self.repl = entry(_("Text to find")), entry(_("Replace with"))
        g.attach(self.find, 0, 0, 1, 1)
        g.attach(self.repl, 1, 0, 1, 1)
        self.case = Gtk.CheckButton(label=_("Match upper and lower case"))
        self.regex = Gtk.CheckButton(label=_("Regular expression"))
        for n, c in enumerate((self.case, self.regex)):
            c.connect("toggled", lambda *_a: self.update())
            g.attach(c, n, 1, 1, 1)
        self.stack.add_titled(g, "replace", _("Replace text"))
        g = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.before, self.after = entry(_("Before the name")), entry(_("After the name"))
        g.attach(self.before, 0, 0, 1, 1)
        g.attach(self.after, 1, 0, 1, 1)
        self.stack.add_titled(g, "add", _("Add text"))
        g = Gtk.Grid(column_spacing=10, row_spacing=8)
        self.base = entry(_("New name"), split_ext(items[0].display)[0])
        self.kind = Gtk.ComboBoxText()
        for k, n in (("num", _("Name and number")), ("numfirst", _("Number and name")), ("date", _("Name and date"))):
            self.kind.append(k, n)
        self.kind.set_active_id("num")
        self.kind.connect("changed", lambda *_a: self.update())
        self.start = Gtk.SpinButton.new_with_range(0, 999999, 1)
        self.start.set_value(1)
        self.digits = Gtk.SpinButton.new_with_range(1, 8, 1)
        self.digits.set_value(max(2, len(str(len(items)))))
        for s in (self.start, self.digits):
            s.connect("value-changed", lambda *_a: self.update())
        g.attach(self.base, 0, 0, 2, 1)
        g.attach(self.kind, 2, 0, 1, 1)
        h = Gtk.Box(spacing=8)
        for t, w in ((_("Start at"), self.start), (_("Digits"), self.digits)):
            h.pack_start(label(t), False, False, 0)
            h.pack_start(w, False, False, 0)
        g.attach(h, 0, 1, 3, 1)
        self.stack.add_titled(g, "format", _("New names"))
        self.stack.connect("notify::visible-child", lambda *_a: self.update())
        self.store = Gtk.ListStore(str, str, int)
        tv = Gtk.TreeView(model=self.store, enable_search=False)
        tv.get_selection().set_mode(Gtk.SelectionMode.NONE)
        for n, t in enumerate((_("Old name"), _("New name"))):
            r = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE)
            c = Gtk.TreeViewColumn(t, r, text=n)
            if n:
                c.add_attribute(r, "weight", 2)
            c.set_expand(True)
            tv.append_column(c)
        s = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        s.add(tv)
        b.pack_start(s, True, True, 0)
        self.msg = label("", "mf-error")
        b.pack_start(self.msg, False, False, 0)
        self.connect("response", self._done)
        self.update()

    def names(self):
        m, out = self.stack.get_visible_child_name() or "replace", []
        for n, i in enumerate(self.items):
            stem, ext = (i.display, "") if i.is_dir else split_ext(i.display)
            if m == "replace":
                f = self.find.get_text()
                new = i.display
                if f:
                    r = re.compile(f if self.regex.get_active() else re.escape(f), 0 if self.case.get_active() else re.I)
                    rep = self.repl.get_text()
                    new = r.sub(rep if self.regex.get_active() else lambda _m: rep, i.display)
            elif m == "add":
                new = self.before.get_text() + stem + self.after.get_text() + ext
            else:
                base, num = self.base.get_text(), str(int(self.start.get_value()) + n).zfill(int(self.digits.get_value()))
                k = self.kind.get_active_id()
                if k == "date":
                    d = local_time(i.mtime)
                    new = ("%s %s" % (base, d.format("%Y-%m-%d %H-%M-%S") if d else num)).strip() + ext
                else:
                    new = ("%s %s" % ((base, num) if k == "num" else (num, base))).strip() + ext
            out.append(new)
        return out

    def update(self):
        if not hasattr(self, "msg"):
            return
        err = ""
        try:
            new = self.names()
        except (re.error, IndexError) as e:
            new, err = [i.display for i in self.items], _("Invalid expression: %s") % e
        self.store.clear()
        for i, n in zip(self.items, new):
            self.store.append([i.display, n, 600 if n != i.display else 400])
        if not err:
            if any(not n.strip() or "/" in n or n in (".", "..") for n in new):
                err = _("Names must not be empty or contain “/”.")
            elif len({(i.gfile.get_parent().get_uri(), n) for i, n in zip(self.items, new)}) < len(new):
                err = _("Several files would get the same name.")
        self.msg.set_text(err)
        self.new = new
        self.ok.set_sensitive(not err and any(i.display != n for i, n in zip(self.items, new)))

    def _done(self, _w, r):
        pairs = [(i.gfile, n) for i, n in zip(self.items, self.new) if n != i.display]
        self.destroy()
        if r == Gtk.ResponseType.OK:
            self.win.app.start(ops.Rename(pairs), self.win.tab)


class ConnectDialog(Gtk.Dialog):
    KINDS = [("sftp", "SSH (SFTP)", 22), ("smb", "Windows / Samba", 445), ("ftp", "FTP", 21), ("ftps", "FTPS", 21),
             ("davs", "WebDAV (HTTPS)", 443), ("dav", "WebDAV (HTTP)", 80), ("nfs", "NFS", 2049),
             ("afp", "AFP", 548)]

    def __init__(self, win):
        super().__init__(title=_("Connect to server"), transient_for=win, modal=True, use_header_bar=False,
                         resizable=False)
        self.win = win
        self.add_button(_("Cancel"), Gtk.ResponseType.CANCEL)
        self.ok = css(self.add_button(_("Connect"), Gtk.ResponseType.OK), "suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)
        b = self.get_content_area()
        b.set_property("margin", 16)
        b.set_spacing(10)
        g = Gtk.Grid(column_spacing=12, row_spacing=8)
        self.kind = Gtk.ComboBoxText()
        for k, n, _p in self.KINDS:
            self.kind.append(k, n)
        self.kind.set_active_id("sftp")
        self.host = Gtk.Entry(placeholder_text=_("server.example.org or 192.168.1.20"), activates_default=True,
                              width_chars=34)
        self.port = Gtk.Entry(placeholder_text="22", width_chars=6, activates_default=True)
        self.share = Gtk.Entry(activates_default=True, placeholder_text=_("optional"))
        self.user = Gtk.Entry(activates_default=True, placeholder_text=_("optional"))
        self.sharel = label(_("Folder"))
        for n, (t, w) in enumerate(((_("Type"), self.kind), (_("Server"), self.host), (_("Port"), self.port),
                                    (self.sharel, self.share), (_("User name"), self.user))):
            g.attach(label(t) if isinstance(t, str) else t, 0, n, 1, 1)
            g.attach(w, 1, n, 1, 1)
        self.port.set_halign(Gtk.Align.START)
        b.pack_start(g, False, False, 0)
        self.book = Gtk.CheckButton(label=_("Add to sidebar"))
        b.pack_start(self.book, False, False, 0)
        self.addr = label("", "mf-dim", ellipsize=Pango.EllipsizeMode.MIDDLE, selectable=True)
        b.pack_start(self.addr, False, False, 0)
        if settings["servers"]:
            b.pack_start(label(_("Recent servers"), "mf-bold", margin_top=6), False, False, 0)
            lst = css(Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE), "mf-cards")
            for u in settings["servers"][:6]:
                r = Gtk.ListBoxRow()
                h = Gtk.Box(margin_start=10, margin_end=4)
                h.pack_start(label(GLib.Uri.unescape_string(u, None) or u, ellipsize=Pango.EllipsizeMode.MIDDLE), True, True, 0)
                x = Gtk.Button.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
                x.set_relief(Gtk.ReliefStyle.NONE)
                x.connect("clicked", lambda _b, v=u, w=r: (settings["servers"].remove(v), settings.touch(), w.destroy()))
                h.pack_end(x, False, False, 0)
                r.add(h)
                r.uri = u
                lst.add(r)
            lst.connect("row-activated", lambda _l, r: self._go(r.uri))
            b.pack_start(lst, False, False, 0)
        for w in (self.kind, self.host, self.port, self.share, self.user):
            w.connect("changed", lambda *_a: self.update())
        self.connect("response", lambda _w, r: self._go(self.uri()) if r == Gtk.ResponseType.OK else self.destroy())
        self.update()
        self.show_all()
        self.host.grab_focus()

    def uri(self):
        k, h = self.kind.get_active_id(), self.host.get_text().strip()
        if "://" in h:
            return h
        if not h:
            return None
        h = h.strip("/")
        if h.startswith("\\\\"):
            h = h.lstrip("\\").replace("\\", "/")
        h, _s, rest = h.partition("/")
        u, p = self.user.get_text().strip(), self.port.get_text().strip()
        s = "/".join(x for x in (rest, self.share.get_text().strip().strip("/")) if x)
        if h.count(":") > 1 and not h.startswith("["):         # IPv6
            h = "[%s]" % h
        return "%s://%s%s%s/%s" % (k, GLib.Uri.escape_string(u, ";", False) + "@" if u else "", h,
                                   ":" + p if p.isdigit() else "", GLib.Uri.escape_string(s, "/", False))

    def update(self):
        k = self.kind.get_active_id()
        self.port.set_placeholder_text(str({a: c for a, _b, c in self.KINDS}[k]))
        self.sharel.set_text(_("Share") if k in ("smb", "afp") else _("Folder"))
        u = self.uri()
        self.addr.set_text(u or "")
        self.ok.set_sensitive(bool(u))

    def _go(self, uri):
        s = settings["servers"]
        if uri in s:
            s.remove(uri)
        settings["servers"] = [uri] + s[:9]
        if self.book.get_active():
            from .places import bookmarks
            bookmarks().add(uri)
        self.destroy()
        self.win.app.open_location(uri, self.win)


class Preferences(Gtk.Window):
    def __init__(self, win):
        super().__init__(title=_("Preferences"), transient_for=win, icon_name="monterra-files")
        self.app = win.app
        self.set_default_size(640, 560)
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        css(self, "mf-window")
        self.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and (self.destroy() or True))
        st = Gtk.Stack()
        sw = Gtk.StackSwitcher(stack=st)
        hb = Gtk.HeaderBar(show_close_button=True, custom_title=sw)
        self.set_titlebar(hb)
        self.add(st)

        def page(name, title):
            s = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=22)
            s.add(b)
            st.add_titled(s, name, title)
            return b
        p = page("general", _("General"))
        self._group(p, _("Opening"))
        self._choice(_("Start in"), "start", [("home", _("Home folder")), ("last", _("Last tabs")),
                                              ("recent", _("Recents"))])
        self._choice(_("Open files with"), "single_click", [(False, _("Double click")), (True, _("Single click"))])
        self._switch(_("Click a selected name again to rename it"), "slow_click_rename")
        self._choice(_("Executable text files"), "exec_text",
                     [("ask", _("Ask every time")), ("run", _("Run")), ("open", _("Show"))])
        self._switch(_("Start with two panes"), "start_dual")
        self._switch(_("Panes one above the other"), "dual_vertical")
        self._switch(_("New tabs at the end"), "new_folder_tab_end")
        self._group(p, _("Trash and copying"))
        self._switch(_("Ask before moving to the trash"), "confirm_trash")
        self._switch(_("Ask before deleting permanently"), "confirm_delete")
        self._switch(_("Show “Delete permanently” in the menu"), "show_delete")
        self._switch(_("Run several copy operations at the same time"), "parallel")
        self._group(p, _("Standard program"))
        b = Gtk.Button(valign=Gtk.Align.CENTER)

        def state():
            b.set_label(_("Is standard") if self.app.is_default() else _("Make standard"))
        b.connect("clicked", lambda *_a: (self.app.set_default(not self.app.is_default()), state()))
        state()
        self._row(_("Open all folders with Monterra Files"), b, _("Click again to return to Nemo."))
        p = page("view", _("View"))
        self._group(p, _("Order"))
        self._switch(_("Folders first"), "folders_first")
        self._switch(_("Starred files first"), "favorites_first")
        self._switch(_("Show hidden files"), "show_hidden")
        self._switch(_("Remember the view of every folder"), "remember_folder_view")
        self._group(p, _("Display"))
        self._choice(_("Date"), "date_format", [(k, fmt_date(GLib.DateTime.new_now_local().to_unix() - 200000 * (k != "relative"), k))
                                                for k in ("relative", "long", "locale", "iso")])
        self._choice(_("Sizes"), "si_units", [(True, "1 MB = 1000 kB"), (False, "1 MiB = 1024 KiB")])
        self._switch(_("Size below the name"), "item_info")
        self._switch(_("Tooltips"), "tooltips")
        self._group(p, _("Transparency"))
        self._slider(_("Sidebar"), "glass_side", 90)
        self._slider(_("File area"), "glass_main", 90)
        self._slider(_("Menus"), "glass_menu", 90)
        self._group(p, _("Previews"))
        where = [("local", _("Only on this computer")), ("always", _("Always")), ("never", _("Never"))]
        self._choice(_("Preview pictures"), "thumbnails", where)
        self._choice(_("Pictures up to"), "thumb_limit", [(n, "%d MB" % n) for n in (10, 50, 100, 512, 4096)])
        self._choice(_("Count items in folders"), "item_counts", where)
        p = page("actions", _("Actions"))
        self._group(p, _("Nemo actions in the context menu"))
        off = nemoext.actions.off()
        acts = [a for a in nemoext.actions.all() if a.usable]
        for a in acts:
            s = Gtk.Switch(active=a.id not in off, valign=Gtk.Align.CENTER)
            s.connect("notify::active", self._action, a.id)
            self._row(a.name.replace("_", ""), s, a.id)
        if not acts:
            self._row(_("No actions installed"), None)
        self._group(p, _("Folders"))
        for t, d in ((_("Scripts"), nemoext.script_dir()), (_("Own actions"), nemoext.action_dirs()[0]),
                     (_("Templates"), GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_TEMPLATES))):
            if d:
                o = Gtk.Button(label=_("Open"), valign=Gtk.Align.CENTER)
                o.connect("clicked", lambda _b, x=d: (os.makedirs(x, exist_ok=True), self.app.new_window(
                    GLib.filename_to_uri(x, None))))
                self._row(t, o, model.nice_path(Gio.File.new_for_path(d)))
        self._group(p, _("Terminal"))
        e = Gtk.Entry(text=settings["terminal"], placeholder_text=" ".join(nemoext.terminal()[0] or ["–"]),
                      valign=Gtk.Align.CENTER)
        e.connect("changed", lambda w: settings.__setitem__("terminal", w.get_text().strip()))
        self._row(_("Program"), e, _("Empty: the terminal of the system settings"))
        self.show_all()

    def _group(self, page, title):
        page.pack_start(label(title, "mf-bold", margin_top=10), False, False, 0)
        self.list = css(Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE), "mf-cards")
        page.pack_start(self.list, False, False, 0)

    def _row(self, text, widget, sub=None):
        r = Gtk.ListBoxRow(activatable=False)
        h = Gtk.Box(spacing=12, margin=10)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        v.pack_start(label(text, wrap=True), False, False, 0)
        if sub:
            v.pack_start(label(sub, "mf-dim", "mf-small", wrap=True), False, False, 0)
        h.pack_start(v, True, True, 0)
        if widget:
            h.pack_end(widget, False, False, 0)
        r.add(h)
        self.list.add(r)

    def _switch(self, text, key):
        s = Gtk.Switch(active=settings[key], valign=Gtk.Align.CENTER)
        s.connect("notify::active", lambda w, _p: settings.__setitem__(key, w.get_active()))
        self._row(text, s)

    def _slider(self, text, key, top):
        h = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        s = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, top, 5)
        s.set_size_request(200, -1)
        s.set_draw_value(False)
        s.set_value(settings[key])
        num = label("%d %%" % settings[key], "mf-dim", xalign=1.0, width_chars=5)

        def changed(w):
            v = int(round(w.get_value()))
            num.set_text("%d %%" % v)
            settings[key] = v
        s.connect("value-changed", changed)
        s.connect("scroll-event", lambda w, _e: w.stop_emission_by_name("scroll-event") or False)
        h.pack_start(s, False, False, 0)
        h.pack_start(num, False, False, 0)
        self._row(text, h)

    def _choice(self, text, key, values):
        c = Gtk.ComboBoxText(valign=Gtk.Align.CENTER)
        for v, n in values:
            c.append(str(v), n)
        c.set_active_id(str(settings[key]))
        c.connect("changed", lambda w: settings.__setitem__(key, values[w.get_active()][0]))
        self._row(text, c)

    def _action(self, s, _p, aid):
        d = [x for x in settings["disabled_actions"] if x != aid]
        settings["disabled_actions"] = d if s.get_active() else d + [aid]


def shortcuts(win):
    from .window import ACTIONS, Window
    d = Gtk.Window(title=_("Keyboard shortcuts"), transient_for=win)
    css(d, "mf-window")
    d.set_default_size(560, 620)
    d.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
    d.set_titlebar(Gtk.HeaderBar(show_close_button=True, title=_("Keyboard shortcuts")))
    d.connect("key-press-event", lambda _w, e: e.keyval == Gdk.KEY_Escape and (d.destroy() or True))
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=22)
    for part in Window.SPEC:
        names = [n.rstrip("!") for n in Window.SPEC[part] if isinstance(n, str)]
        names += {"File": ["open_window"], "Edit": ["star", "bookmark"],
                  "Go": ["next_tab", "prev_tab", "switch_pane"]}.get(part, [])
        rows = [(ACTIONS[n][0], ACTIONS[n][1]) for n in names if ACTIONS[n][1]]
        b.pack_start(label(_(part), "mf-bold", margin_top=10), False, False, 0)
        lst = css(Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE), "mf-cards")
        for t, keys in rows:
            r = Gtk.ListBoxRow(activatable=False)
            h = Gtk.Box(spacing=6, margin=8)
            h.pack_start(label(_(t)), True, True, 0)
            for k in reversed(keys[:2]):
                h.pack_end(css(label(Gtk.accelerator_get_label(*Gtk.accelerator_parse(k))), "mf-key"), False, False, 0)
            r.add(h)
            lst.add(r)
        b.pack_start(lst, False, False, 0)
    s = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
    s.add(b)
    d.add(s)
    d.show_all()


def about(win):
    d = Gtk.AboutDialog(transient_for=win, modal=True, program_name="Monterra Files", version=VERSION,
                        comments=_("The file manager of the Monterra family"), license_type=Gtk.License.GPL_3_0,
                        copyright="© 2026 planetblogger", website="https://github.com/planetblogger",
                        website_label="github.com/planetblogger")
    try:
        d.set_logo(GdkPixbuf.Pixbuf.new_from_file_at_size(os.path.join(ROOT, "icons", "monterra-files.svg"), 112, 112))
    except GLib.Error:
        d.set_logo_icon_name("system-file-manager")
    d.connect("response", lambda w, _r: w.destroy())
    d.show()
