# Monterra Files – the application: windows, opening, clipboard, drives, file operations
# License: GPL-3.0-or-later
import copy
import faulthandler
import gc
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

from .base import (DEFAULTS, Gdk, Gio, GLib, Gtk, ROOT, _, confirm, debug, error_dialog, ngettext, now, settings, spawn,
                   tidy)
from . import APP_ID, VERSION, model, nemoext, netdrive, ops
from .menuglass import MenuGlass
from .opsui import Progress
from .window import Window

DESKTOP_ID = "monterra-files.desktop"
NEMO_ID = "nemo.desktop"
KEEP = ("tagged", "tag_names", "servers", "recent_dests", "disabled_actions")
GNOME_FILES = Gdk.Atom.intern("x-special/gnome-copied-files", False)
ARCHIVES = ("application/zip", "application/x-tar", "application/x-compressed-tar", "application/x-bzip-compressed-tar",
            "application/x-xz-compressed-tar", "application/x-zstd-compressed-tar", "application/x-7z-compressed",
            "application/vnd.rar", "application/x-rar", "application/gzip", "application/x-bzip", "application/x-xz",
            "application/x-cpio", "application/x-archive", "application/vnd.debian.binary-package", "application/x-rpm",
            "application/x-lzma-compressed-tar", "application/java-archive", "application/zstd", "application/x-bzip2",
            "application/x-bzip2-compressed-tar", "application/vnd.ms-cab-compressed", "application/x-lha",
            "application/x-7z-compressed-tar", "application/x-lzip", "application/x-lzip-compressed-tar", "application/x-lz4",
            "application/x-lz4-compressed-tar", "application/x-arj", "application/x-compress", "application/x-tarz")
PROGRAMS = ("application/x-executable", "application/x-pie-executable", "application/vnd.appimage",
            "application/x-sharedlib", "application/x-iso9660-appimage")
FM_XML = """<node><interface name="org.freedesktop.FileManager1">
<method name="ShowFolders"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
<method name="ShowItems"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
<method name="ShowItemProperties"><arg type="as" direction="in"/><arg type="s" direction="in"/></method>
</interface></node>"""


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.cut_uris = set()
        self._clip = None
        self._apps = {}
        self._name = 0

    # ------------------------------------------------------------ start
    def do_startup(self):
        Gtk.Application.do_startup(self)
        GLib.set_application_name("Monterra Files")
        Gtk.IconTheme.get_default().append_search_path(os.path.join(ROOT, "icons"))
        p = Gtk.CssProvider()
        p.load_from_path(os.path.join(os.path.dirname(os.path.realpath(__file__)), "style.css"))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.menu_glass = MenuGlass()
        Gtk.Window.set_default_icon_name("monterra-files")
        self.progress = Progress(self)
        ops.manager.parallel = lambda: settings["parallel"]
        self.owner = Gtk.Invisible()
        for n, t in enumerate(("x-special/gnome-copied-files", "text/uri-list", "UTF8_STRING", "text/plain;charset=utf-8",
                               "text/plain")):
            Gtk.selection_add_target(self.owner, Gdk.SELECTION_CLIPBOARD, Gdk.Atom.intern(t, False), n)
        self.owner.connect("selection-get", self._selection_get)
        self.owner.connect("selection-clear-event", self._selection_lost)
        model.starred().connect(self._stars_changed)
        self.serve(self.is_default())

    def serve(self, on):
        """Other programs find us as the file manager (“show in folder”)"""
        if on and not self._name:
            self._name = Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.FileManager1",
                                          Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE,
                                          None, None, None)
        elif self._name and not on:
            Gio.bus_unown_name(self._name)
            self._name = 0

    def do_dbus_register(self, conn, path):
        try:
            node = Gio.DBusNodeInfo.new_for_xml(FM_XML)
            conn.register_object("/org/freedesktop/FileManager1", node.interfaces[0], self._dbus_call, None, None)
        except (GLib.Error, TypeError) as e:
            debug("FileManager1:", e)
        return Gtk.Application.do_dbus_register(self, conn, path)

    def _dbus_call(self, _c, _s, _p, _i, method, params, inv):
        uris = params.unpack()[0]
        inv.return_value(None)

        def go():
            if method == "ShowFolders":
                for u in uris:
                    self.new_window(u)
            elif method == "ShowItems":
                groups = {}
                for u in uris:
                    par = Gio.File.new_for_uri(u).get_parent()
                    if par:
                        groups.setdefault(par.get_uri(), []).append(Gio.File.new_for_uri(u).get_uri())
                for p, sel in groups.items():
                    self.new_window(p, sel)
            else:
                self.properties(uris, None)
            return False
        GLib.idle_add(go)

    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        cwd = cl.get_cwd() or GLib.get_home_dir()
        uris, tabs, select, service = [], False, False, False
        for a in args:
            if a in ("--quit", "-q"):
                for w in list(self.get_windows()):
                    w.close()
                return 0
            if a in ("--tabs", "-t"):
                tabs = True
            elif a in ("--select", "-s"):
                select = True
            elif a == "--service":
                service = True
            elif not a.startswith("--"):
                uris.append(Gio.File.new_for_uri(a).get_uri() if "://" in a or a.startswith(
                    ("trash:", "recent:", "network:", "computer:")) else
                    Gio.File.new_for_path(os.path.join(cwd, os.path.expanduser(a))).get_uri())
        if service:                     # the installer or the settings made us the standard while we were running
            faulthandler.cancel_dump_traceback_later()
            self.serve(True)
            self.hold()
            GLib.timeout_add_seconds(20, lambda: self.release() and False)
            return 0
        if not uris:
            if settings["start"] == "last" and settings["last_tabs"] and not self.get_windows():
                w = self.new_window(settings["last_tabs"][0])
                for u in settings["last_tabs"][1:]:
                    w.pane.add_tab(u, switch=False)
            else:
                self.new_window()
            return 0
        win = None
        for u in uris:
            f = Gio.File.new_for_uri(u)
            sel = None
            if select or f.is_native() and netdrive.is_folder(f.get_path()) is False:
                par = f.get_parent()
                if par:
                    u, sel = par.get_uri(), [u]
            if tabs and win:
                win.pane.add_tab(u, sel)
            else:
                win = self.new_window(u, sel)
        return 0

    def start_uri(self):
        return model.RECENT if settings["start"] == "recent" else GLib.filename_to_uri(GLib.get_home_dir(), None)

    def new_window(self, uri=None, select=None):
        before = set(self.get_windows())
        try:
            w = Window(self, uri, select)
        except Exception:
            # never stay behind as an invisible program: tidy up and try again with standard settings
            sys.excepthook(*sys.exc_info())
            for x in set(self.get_windows()) - before:
                self.remove_window(x)
                x.destroy()
            settings.data = {**copy.deepcopy(DEFAULTS), **{k: settings.data[k] for k in KEEP}}
            w = Window(self, None, None)
        w.present_with_time(Gtk.get_current_event_time())
        faulthandler.cancel_dump_traceback_later()
        return w

    def each_window(self, fn):
        for w in self.get_windows():
            if isinstance(w, Window):
                fn(w)

    def win_of(self, tab=None):
        if tab is not None:
            return tab.win
        w = self.get_active_window()
        return w if isinstance(w, Window) else None

    def toast(self, win, text, button=None, fn=None):
        if isinstance(win, Window):
            win.toast(text, button, fn)

    def is_default(self):
        a = Gio.AppInfo.get_default_for_type("inode/directory", False)
        return a is not None and a.get_id() == DESKTOP_ID

    def set_default(self, on):
        """Folder type for all programs, and the service other programs use to show a file"""
        d = os.path.join(GLib.get_user_data_dir(), "dbus-1", "services")
        f = os.path.join(d, "org.freedesktop.FileManager1.service")
        try:
            want = Gio.DesktopAppInfo.new(DESKTOP_ID if on else NEMO_ID)
        except TypeError:
            want = None
        if want is None:
            error_dialog(self.win_of(), _("This is only possible after the installation."))
            return
        try:
            for t in ("inode/directory", "application/x-gnome-saved-search"):
                want.set_as_default_for_type(t)
        except GLib.Error as e:
            error_dialog(self.win_of(), _("The setting could not be changed"), e.message)
            return
        if on:
            os.makedirs(d, exist_ok=True)
            with open(f, "w", encoding="utf-8") as o:
                o.write("[D-BUS Service]\nName=org.freedesktop.FileManager1\nExec=%s --service\n" %
                        os.path.join(GLib.get_home_dir(), ".local", "bin", "monterra-files"))
        elif os.path.exists(f):
            os.unlink(f)
        try:                            # the running session learns about it at once
            Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ReloadConfig", None, None, 0,
                2000, None)
        except GLib.Error as e:
            debug("ReloadConfig:", e.message)
        self.pin(on)
        if self.get_is_registered():    # not when the installer calls
            self.serve(on)

    @staticmethod
    def pin(on):
        """The file manager pinned in the dock starts one certain program, whatever the standard is.
        So its entry changes along, at the same place. If both are pinned, nothing is touched."""
        src = Gio.SettingsSchemaSource.get_default()
        if not src or not src.lookup("org.cinnamon", True):
            return
        g = Gio.Settings.new("org.cinnamon")
        old, new = (NEMO_ID, DESKTOP_ID) if on else (DESKTOP_ID, NEMO_ID)
        ids = g.get_strv("favorite-apps")
        if old in ids and new not in ids:
            g.set_strv("favorite-apps", [new if i == old else i for i in ids])
            Gio.Settings.sync()

    # ------------------------------------------------------------ opening
    def open_location(self, uri, win, where=None):
        if where == "tab":
            win.pane.add_tab(uri)
        elif where == "window":
            self.new_window(uri)
        else:
            win.tab.browse(uri)
            win.tab.view.grab_focus()

    def open_items(self, items, tab, where=None):
        if not items:
            return
        win = tab.win
        dirs = [i for i in items if i.is_dir]
        files = [i for i in items if not i.is_dir]
        if tab.uri.startswith(model.TRASH) and files:
            error_dialog(win, _("Files in the trash cannot be opened"), _("Restore the file first."))
            files = []
        if len(dirs) > 8 and not confirm(win, _("Open %d folders?") % len(dirs),
                                         _("Every folder opens in its own tab."), _("Open"), False):
            return
        for n, d in enumerate(dirs):
            u = d.target_uri
            if where == "window":
                self.new_window(u)
            elif where == "other" and win.other:
                win.other.tab.browse(u)
            elif where == "tab":
                win.pane.add_tab(u, switch=False)
            elif n == 0 and len(items) == 1:
                tab.browse(u)
            else:
                win.pane.add_tab(u, switch=n == 0)
        rest = []
        for f in files:
            if not self._execute(f, win):
                rest.append(f)
        groups = {}
        for f in rest:
            a = Gio.AppInfo.get_default_for_type(f.ctype, not f.path)
            if a is None:
                try:
                    a = f.target.query_default_handler(None)
                except GLib.Error:
                    a = None
            groups.setdefault(a.get_id() or a.get_name() if a else None, (a, []))[1].append(f)
        for a, fs in groups.values():
            if a is None:
                self.choose_app(fs, win)
            else:
                self.launch(a, fs, win)

    def _execute(self, f, win):
        """Launchers, programs and scripts. True = done"""
        p = f.path
        if not p:
            return False
        if f.is_desktop:
            link = model.desktop_link(p)
            if link:
                if link.startswith(("http://", "https://", "mailto:")):
                    try:
                        Gio.AppInfo.launch_default_for_uri(link, None)
                    except GLib.Error as e:
                        error_dialog(win, _("“%s” could not be started") % f.display, e.message)
                else:
                    win.tab.browse(link)
                return True
            try:
                a = Gio.DesktopAppInfo.new_from_filename(p)
            except TypeError:
                a = None
            if a is None:
                return False
            system = any(p.startswith(d.rstrip("/") + "/") for d in GLib.get_system_data_dirs())
            if not (os.access(p, os.X_OK) or system):
                if not confirm(win, _("Start “%s”?") % f.display,
                               _("This launcher is not marked as trusted. Only start it if you know where it comes from.") +
                               "\n\n" + (a.get_commandline() or ""), _("Trust and start"), False):
                    return True
                try:
                    os.chmod(p, os.stat(p).st_mode | 0o700)
                except OSError:
                    pass
            self._launch(a, [], win)
            return True
        if not self.runnable(f):
            return False
        cwd = os.path.dirname(p)
        if f.ctype in PROGRAMS:
            spawn([p], cwd=cwd, parent=win)
            return True
        mode = settings["exec_text"]
        if mode == "ask":
            d = Gtk.MessageDialog(transient_for=win, modal=True, message_type=Gtk.MessageType.QUESTION,
                                  buttons=Gtk.ButtonsType.NONE, text=_("Run “%s” or show its contents?") % f.display)
            d.format_secondary_text(_("“%s” is an executable text file.") % f.display)
            for n, t in enumerate((_("Cancel"), _("Show"), _("Run in terminal"), _("Run"))):
                d.add_button(t, n)
            r = d.run()
            d.destroy()
            if r == 1:
                return False
            if r not in (2, 3):
                return True
            mode = "terminal" if r == 2 else "run"
        if mode == "open":
            return False
        if mode == "terminal":
            self.run_in_terminal(p, win)
            return True
        spawn([p], cwd=cwd, parent=win)
        return True

    @staticmethod
    def runnable(f):
        """Program or script that may be run"""
        p = f.path
        if f.is_dir or not p or f.ctype == "application/x-desktop" or not f.can_execute or not os.access(p, os.X_OK):
            return False
        return f.ctype in PROGRAMS or Gio.content_type_is_a(f.ctype, "text/plain") and Gio.content_type_can_be_executable(f.ctype)

    def run_in_terminal(self, p, win):
        t, opt = nemoext.terminal()
        if t:
            spawn(t + [opt, p], cwd=os.path.dirname(p), parent=win)
        else:
            error_dialog(win, _("No terminal found"))

    def _launch(self, a, uris, win):
        ctx = Gdk.Display.get_default().get_app_launch_context()
        ctx.set_timestamp(Gtk.get_current_event_time())
        try:
            a.launch_uris(uris, ctx)
            return True
        except GLib.Error as e:
            error_dialog(win, _("“%s” could not be started") % a.get_display_name(), e.message)
            return False

    def launch(self, a, items, win):
        self._launch(a, [i.target_uri for i in items], win)

    def apps_for(self, items):
        """Programs that can open all of the items"""
        out = None
        for ct in {i.ctype for i in items}:
            d = Gio.AppInfo.get_default_for_type(ct, False)
            lst = ([d] if d else []) + [a for a in Gio.AppInfo.get_recommended_for_type(ct) or Gio.AppInfo.get_all_for_type(ct)
                                        if not d or not a.equal(d)]
            out = lst if out is None else [a for a in out if any(a.equal(b) for b in lst)]
        return [a for a in out or [] if a.get_id() != DESKTOP_ID and a.should_show()][:12]

    def choose_app(self, items, win):
        d = Gtk.AppChooserDialog.new_for_content_type(win, 0, items[0].ctype)
        d.set_heading(_("Program for “%s”") % items[0].display)
        w = d.get_widget()
        w.set_show_all(False)
        w.set_show_other(True)
        w.set_show_recommended(True)
        c = Gtk.CheckButton(label=_("Always use for this type"), margin=8)
        d.get_content_area().pack_end(c, False, False, 0)
        c.show()
        if d.run() == Gtk.ResponseType.OK:
            a = d.get_app_info()
            if a:
                if c.get_active():
                    try:
                        a.set_as_default_for_type(items[0].ctype)
                    except GLib.Error as e:
                        debug(e)
                self.launch(a, items, win)
        d.destroy()

    def has_program(self, name):
        if name not in self._apps:
            self._apps[name] = shutil.which(name) is not None
        return self._apps[name]

    def run_program(self, argv, win):
        spawn(argv, parent=win)

    def open_terminal(self, uri, win):
        p = Gio.File.new_for_uri(uri).get_path()
        t, _opt = nemoext.terminal()
        if p and t:
            spawn(t + (["--working-directory=" + p] if "gnome-terminal" in t[0] else []), cwd=p, parent=win)
        elif not t:
            error_dialog(win, _("No terminal found"))

    def open_admin(self, uri, win):
        p = Gio.File.new_for_uri(uri).get_path()
        if p:
            win.tab.browse("admin://" + GLib.Uri.escape_string(p, "/", False))

    def act_terminal(self, win, tab):
        self.open_terminal(tab.uri, win)

    def act_admin(self, win, tab):
        self.open_admin(tab.uri, win)

    def act_in_nemo(self, win, tab):
        spawn(["nemo", tab.uri], parent=win)

    def act_open(self, _w, tab):
        self.open_items(tab.selected(), tab)

    def act_open_tab(self, _w, tab):
        self.open_items(tab.selected(), tab, "tab")

    def act_open_window(self, _w, tab):
        self.open_items(tab.selected(), tab, "window")

    def act_open_other_pane(self, win, tab):
        if not win.other:
            it = tab.selected()
            win.do_dual()
            win.tab.browse(it[0].target_uri)
            return
        self.open_items(tab.selected(), tab, "other")

    def act_open_with(self, win, tab):
        self.choose_app(tab.selected(), win)

    def act_open_folder(self, _w, tab):
        i = tab.selected()[0]
        p = i.target.get_parent()
        if p:
            tab.browse(p.get_uri(), [i.target_uri])

    def act_properties(self, win, tab):
        s = tab.selected()
        self.properties([i.uri for i in s] if s else [tab.uri], win)

    def properties(self, uris, win):
        from .props import Properties
        items = [x for x in (model.query_item(Gio.File.new_for_uri(u)) for u in uris if not u.startswith("monterra-")) if x]
        if items:
            w = Properties(self, items, win)
            if win is None:
                self.add_window(w)
            w.present()

    def act_preferences(self, win, _t):
        from .dialogs import Preferences
        old = next((w for w in Gtk.Window.list_toplevels() if isinstance(w, Preferences)), None)
        (old or Preferences(win)).present()

    def act_shortcuts(self, win, _t):
        from .dialogs import shortcuts
        shortcuts(win)

    def act_about(self, win, _t):
        from .dialogs import about
        about(win)

    def act_connect(self, win, _t):
        from .dialogs import ConnectDialog
        ConnectDialog(win)

    def act_select_pattern(self, win, _t):
        from .dialogs import ask_pattern
        ask_pattern(win)

    # ------------------------------------------------------------ operations
    def start(self, job, tab, rename=False, on_done=None, parent=None, select=True):
        """Runs a job; selects the new files in the tab afterwards"""
        uri = tab.uri if tab else None

        def done(j):
            if j.state == "failed" and j.errors:
                error_dialog(parent or self.win_of(tab), _("The operation failed"), j.errors[-1][1])
            if tab is not None and select and j.results and j.state != "failed" and tab.uri == uri and tab.view:
                try:
                    tab.select_later(j.results, rename)
                except RuntimeError:
                    pass                # the tab was closed in the meantime
            self._follow(j)
            if on_done:
                on_done(j)
        return ops.manager.add(job, done)

    def _follow(self, job):
        """What the monitoring does not report: tags, icons and emblems of copies, the number of items of a folder
        shown as a file, and changes in search results and starred files"""
        self.refresh_items(set(job.marked) | job.folders())
        pairs = job.done if isinstance(job, ops.Rename) else []

        def check(w):
            for p in w.panes:
                for t in p.tabs:
                    if isinstance(t.directory, model.SearchDirectory) and not t.directory.loading:
                        t.directory.follow(pairs)
                        t.directory.drop_missing()
                    elif isinstance(t.directory, model.ListDirectory):
                        t.directory.load()
        self.each_window(check)

    def refresh_items(self, uris):
        self.each_window(lambda w: [d.refresh_items(uris) for p in w.panes for t in p.tabs for d in t.directories()])

    def rename(self, item, name, tab, on_done=None, parent=None):
        if "/" in name or name in (".", ".."):
            error_dialog(parent or self.win_of(tab), _("Names must not contain “/”."))
            return
        self.start(ops.Rename([(item.gfile, name)]), tab, on_done=on_done, parent=parent)

    def act_new_folder(self, _w, tab):
        self.start(ops.Create(Gio.File.new_for_uri(tab.uri), _("New folder"), directory=True), tab, rename=True)

    def act_new_file(self, _w, tab):
        self.start(ops.Create(Gio.File.new_for_uri(tab.uri), _("New document")), tab, rename=True)

    def new_from_template(self, tab, path):
        self.start(ops.Create(Gio.File.new_for_uri(tab.uri), os.path.basename(path), Gio.File.new_for_path(path)), tab,
                   rename=True)

    def act_group_folder(self, _w, tab):
        items = [i.target for i in tab.selected()]
        folder = Gio.File.new_for_uri(tab.uri)

        def made(j):
            if j.made:
                self.start(ops.Transfer(items, j.made, True), tab, select=False,
                           on_done=lambda _j: tab.select_later([j.made.get_uri()], True))
        self.start(ops.Create(folder, _("New folder"), directory=True), tab, on_done=made, select=False)

    def act_duplicate(self, _w, tab):
        s = [i.target for i in tab.selected()]
        self.start(ops.Transfer(s, s[0].get_parent(), duplicate=True), tab)

    def act_link(self, _w, tab):
        s = [i.target for i in tab.selected()]
        self.start(ops.Link(s, s[0].get_parent()), tab)

    def act_trash(self, win, tab):
        s = tab.selected()
        if settings["confirm_trash"] and not confirm(
                win, _("Move “%s” to the trash?") % s[0].display if len(s) == 1 else
                ngettext("Move %d item to the trash?", "Move %d items to the trash?", len(s)),
                _("You can restore it from there."), _("Move to trash")):
            return
        self._select_neighbour(tab, s)
        self.trash([i.own for i in s], win)

    def _select_neighbour(self, tab, gone):
        """After deleting, the next file is selected"""
        items, g = tab.view.items, {i.uri for i in gone}
        ix = [n for n, i in enumerate(items) if i.uri in g]
        if ix:
            after = [i.uri for i in items[max(ix) + 1:]] or [i.uri for i in items[:min(ix)]][-1:]
            if after:
                tab.wanted, tab.wanted_at = after[:1], now()

    def trash(self, files, win):
        def done(j):
            n = len(j.trashed)
            if n:
                mine = ops.manager.undo_stack[-1]       # the button must not undo something newer
                self.toast(win, ngettext("%d item moved to the trash", "%d items moved to the trash", n), _("Undo"),
                           lambda: ops.manager.undo_stack[-1:] == [mine] and self.undo())
        self.start(ops.Trash(files), None, on_done=done)

    def act_delete(self, win, tab):
        s = tab.selected()
        if settings["confirm_delete"] and not confirm(
                win, _("Delete “%s” permanently?") % s[0].display if len(s) == 1 else
                ngettext("Delete %d item permanently?", "Delete %d items permanently?", len(s)),
                _("This cannot be undone."), _("Delete")):
            return
        self._select_neighbour(tab, s)
        self.start(ops.Delete([i.own for i in s]), None)

    def act_restore(self, _w, tab):
        self.start(ops.Restore([i.gfile for i in tab.selected()]), None)

    def act_empty_trash(self, win, _t):
        self.empty_trash(win)

    def empty_trash(self, win):
        if confirm(win, _("Empty the trash?"), _("All items in it are deleted permanently."), _("Empty trash")):
            self.start(ops.Delete([Gio.File.new_for_uri(model.TRASH)]), None)

    def undo(self):
        self._undone(ops.manager.undo)

    def _undone(self, fn):
        def done(j):
            if j.errors and j.state != "cancelled":
                error_dialog(self.win_of(), _("Not everything could be undone"), j.errors[-1][1])
            w = self.win_of()
            if w and j.results:
                w.tab.select_later([u for u in j.results if u.rsplit("/", 1)[0] == w.tab.uri.rstrip("/")])
            self._follow(j)
        fn(done)

    def act_undo(self, _w, _t):
        self.undo()

    def act_redo(self, _w, _t):
        self._undone(ops.manager.redo)

    def transfer_to(self, tab, uri, move):
        r = settings["recent_dests"]
        settings["recent_dests"] = ([uri] + [u for u in r if u != uri])[:6]
        self.start(ops.Transfer([i.target for i in tab.selected()], Gio.File.new_for_uri(uri), move), None)

    def _pick_folder(self, win, title):
        d = Gtk.FileChooserNative.new(title, win, Gtk.FileChooserAction.SELECT_FOLDER, None, None)
        d.set_local_only(False)
        u = d.get_uri() if d.run() == Gtk.ResponseType.ACCEPT else None
        d.destroy()
        return u

    def act_copy_to(self, win, tab):
        u = self._pick_folder(win, _("Copy to"))
        if u:
            self.transfer_to(tab, u, False)

    def act_move_to(self, win, tab):
        u = self._pick_folder(win, _("Move to"))
        if u:
            self.transfer_to(tab, u, True)

    def act_copy_other(self, win, tab):
        self.start(ops.Transfer([i.target for i in tab.selected()], Gio.File.new_for_uri(win.other.tab.uri)), win.other.tab)

    def act_move_other(self, win, tab):
        self.start(ops.Transfer([i.target for i in tab.selected()], Gio.File.new_for_uri(win.other.tab.uri), True),
                   win.other.tab)

    def drop(self, uris, dest, action, tab):
        """Files were dropped on a folder"""
        A = Gdk.DragAction
        files = [Gio.File.new_for_uri(u) for u in uris]
        win = tab.win if tab else self.win_of()
        if dest == model.TRASH:
            self.trash([f for f in files if model.is_real(f.get_uri())], win)
            return
        if dest == model.STARRED:
            for u in uris:
                model.starred().add(u)
            return
        if dest.startswith(model.TAGGED):
            k = dest[len(model.TAGGED):]
            for f in files:
                i = model.query_item(f)
                if i:
                    model.set_tag([i], k)
            self.refresh_items(uris)
            return
        folder = Gio.File.new_for_uri(dest)
        web = [u for u in uris if u.startswith(("http://", "https://"))]
        if web:
            for u in web:
                name = GLib.Uri.unescape_string(u.split("//", 1)[1].strip("/"), "/") or "link"
                data = "[Desktop Entry]\nType=Link\nName=%s\nURL=%s\nIcon=text-html\n" % (name.replace("\n", " "), u)
                self.start(ops.Create(folder, name.replace("/", " ")[:80] + ".desktop", data=data.encode()), tab)
            return
        if action == A.ASK:
            m = Gtk.Menu()
            for t, a in ((_("Move here"), A.MOVE), (_("Copy here"), A.COPY), (_("Link here"), A.LINK), (None, None),
                         (_("Cancel"), None)):
                i = Gtk.MenuItem(label=t) if t else Gtk.SeparatorMenuItem()
                if a is not None:
                    i.connect("activate", lambda _i, x=a: self.drop(uris, dest, x, tab))
                m.append(i)
            m.show_all()
            tidy(m)
            m.attach_to_widget(win, None)
            m.popup_at_pointer(None)
            self._menu = m
            return
        if uris[0].startswith("trash:"):
            self.start(ops.Transfer(files, folder, True), tab)
        elif action == A.LINK:
            self.start(ops.Link(files, folder), tab)
        else:
            self.start(ops.Transfer(files, folder, action == A.MOVE), tab)

    # ------------------------------------------------------------ clipboard
    def _own(self, items, cut):
        uris = [i.target_uri for i in items]
        t = Gtk.get_current_event_time()
        if not Gtk.selection_owner_set(self.owner, Gdk.SELECTION_CLIPBOARD, t):
            return
        self._clip = (cut, uris)
        self.cut_uris = set(uris) if cut else set()
        self.each_window(lambda w: [x.view.update_items() for p in w.panes for x in p.tabs])

    def _selection_get(self, _w, data, info, _t):
        if not self._clip:
            return
        cut, uris = self._clip
        if info == 0:
            b = ("cut" if cut else "copy") + "\n" + "\n".join(uris)
        elif info == 1:
            b = "".join(u + "\r\n" for u in uris)
        else:
            b = "\n".join(Gio.File.new_for_uri(u).get_parse_name() for u in uris)
        data.set(data.get_target(), 8, b.encode())

    def _selection_lost(self, *_a):
        self._clip = None
        self.clear_cut()
        return True

    def clear_cut(self):
        if self.cut_uris:
            self.cut_uris = set()
            if self._clip:
                self._clip = (False, self._clip[1])
            self.each_window(lambda w: [x.view.update_items() for p in w.panes for x in p.tabs])

    def _read_clipboard(self):
        """(cut, [addresses]) from this or another file manager"""
        if self._clip:
            return self._clip
        c = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        s = c.wait_for_contents(GNOME_FILES)
        b = s.get_data() if s else None
        if b:
            lines = bytes(b).decode("utf-8", "replace").strip("\0\n").split("\n")
            if lines[0] in ("cut", "copy"):
                return lines[0] == "cut", [x.strip() for x in lines[1:] if x.strip()]
        u = c.wait_for_uris()
        return (False, list(u)) if u else (False, [])

    def act_cut(self, _w, tab):
        self._own(tab.selected(), True)

    def act_copy(self, _w, tab):
        self._own(tab.selected(), False)

    def act_copy_path(self, _w, tab):
        t = "\n".join(i.target.get_parse_name() for i in tab.selected())
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(t, -1)

    def _paste(self, tab, uri):
        cut, uris = self._read_clipboard()
        if not uris:
            self.toast(tab.win, _("There are no files in the clipboard"))
            return
        self.start(ops.Transfer([Gio.File.new_for_uri(u) for u in uris], Gio.File.new_for_uri(uri), cut),
                   tab if uri == tab.uri else None)
        if cut:
            self._clip = None
            self.cut_uris = set()
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text("", -1)

    def act_paste(self, _w, tab):
        self._paste(tab, tab.uri)

    def act_paste_into(self, _w, tab):
        self._paste(tab, tab.selected()[0].target_uri)

    def act_paste_link(self, _w, tab):
        _cut, uris = self._read_clipboard()
        if uris:
            self.start(ops.Link([Gio.File.new_for_uri(u) for u in uris], Gio.File.new_for_uri(tab.uri)), tab)

    # ------------------------------------------------------------ archives and sharing
    def is_archive(self, item):
        return not item.is_dir and item.ctype in ARCHIVES and self.has_program("file-roller")

    def act_extract_here(self, win, tab):
        spawn(["file-roller", "--extract-here", "--notify"] + [i.target_uri for i in tab.selected()], parent=win)

    def act_extract_to(self, win, tab):
        spawn(["file-roller", "--extract"] + [i.target_uri for i in tab.selected()], parent=win)

    def act_compress(self, win, tab):
        if not self.has_program("file-roller"):
            error_dialog(win, _("The archive manager is missing"), _("Install the package “file-roller”."))
            return
        folder = tab.selected()[0].target.get_parent().get_uri()
        spawn(["file-roller", "--default-dir=" + folder, "--add"] + [i.target_uri for i in tab.selected()], parent=win)

    def share_targets(self, paths):
        out = []
        if not paths or any(p is None for p in paths):
            return out
        files = all(os.path.isfile(p) for p in paths)
        if files and self.has_program("xdg-email"):
            out.append((_("E-mail"), ["xdg-email"] + [x for p in paths for x in ("--attach", p)]))
        if self.has_program("warpinator-send"):
            out.append((_("Warpinator (local network)"), ["warpinator-send"] + paths))
        if files and self.has_program("blueman-sendto"):
            out.append((_("Bluetooth"), ["blueman-sendto"] + paths))
        if self.has_program("kdeconnect-handler"):
            out.append((_("Phone (KDE Connect)"), ["kdeconnect-handler"] + paths))
        return out

    # ------------------------------------------------------------ icons and marks
    def unset_attribute(self, f, name):
        try:
            subprocess.run(["gio", "set", "-d", f.get_uri(), name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5)
        except (OSError, subprocess.SubprocessError) as e:
            debug("attribute:", e)

    def set_custom_icon(self, item, uri):
        f = item.target
        self.unset_attribute(f, "metadata::custom-icon-name")
        try:
            if uri:
                f.set_attribute_string("metadata::custom-icon", uri, 0, None)
            else:
                self.unset_attribute(f, "metadata::custom-icon")
        except GLib.Error as e:
            error_dialog(self.win_of(), _("The icon could not be changed"), e.message)
        self.refresh_items([item.uri])

    def folder_colors(self):
        """[(name, colour, icon theme)] – the list of the colour chooser of Nemo, otherwise the installed Monterra ones"""
        if "colors" in self._apps:
            return self._apps["colors"]
        out, dirs = [], self._icon_dirs()
        base = [("Red", "#FF6B63"), ("Orange", "#FFA53A"), ("Yellow", "#FFD23F"), ("Green", "#5CD675"), ("Mint", "#5AD1C4"),
                ("Cyan", "#5CC8F5"), ("Blue", "#4FA8FF"), ("Indigo", "#7C7AED"), ("Purple", "#C27BE8"), ("Pink", "#FF6F91"),
                ("Brown", "#B89A74"), ("Graphite", "#8E8E93")]
        cand = [(n, c, "Monterra" if n == "Blue" else "Monterra-" + n) for n, c in base]
        cur = Gtk.Settings.get_default().get_property("gtk-icon-theme-name") or ""
        try:
            for p in glob.glob("/usr/share/folder-color-switcher/colors.d/*.json"):
                with open(p, encoding="utf-8") as f:
                    for s in json.load(f).get("styles", []):
                        ts = [(t["name"], t["color"], t["theme"]) for t in s.get("icon-themes", [])
                              if "theme" in t and "color" in t]
                        if any(t[2] == cur for t in ts) and not cur.startswith("Monterra"):
                            cand = ts
        except (OSError, ValueError, KeyError):
            pass
        for n, c, t in cand:
            if any(os.path.isdir(os.path.join(d, t)) for d in dirs):
                out.append((n, c, t))
        self._apps["colors"] = out
        return out

    def _icon_dirs(self):
        return [os.path.join(GLib.get_home_dir(), ".icons")] + \
            [os.path.join(d, "icons") for d in [GLib.get_user_data_dir()] + GLib.get_system_data_dirs()]

    def color_folders(self, items, theme):
        for i in items:
            if theme is None:
                self.set_custom_icon(i, None)
                continue
            ic = i.info.get_icon()
            names = [n for n in (ic.get_names() if isinstance(ic, Gio.ThemedIcon) else []) if "symbolic" not in n] + ["folder"]
            path = None
            for d in self._icon_dirs():
                for n in names:
                    if path is None:
                        hits = glob.glob(os.path.join(d, theme, "places", "*", n + ".*")) + \
                            glob.glob(os.path.join(d, theme, "*", "places", n + ".*"))
                        hits.sort(key=lambda p: ("scalable" in p, "96" in p, "64" in p, "48" in p))
                        path = hits[-1] if hits else None
            if path:
                self.set_custom_icon(i, GLib.filename_to_uri(path, None))

    def act_star(self, _w, tab):
        s = [i.target_uri for i in tab.selected()]
        have = set(model.starred().uris())
        for u in s:
            model.starred().remove(u) if s[0] in have else model.starred().add(u)

    def _stars_changed(self):
        def go(w):
            for p in w.panes:
                for t in p.tabs:
                    if t.uri == model.STARRED and t.query is None:
                        t.directory.load()
                    elif settings["favorites_first"]:
                        t.refresh()
        self.each_window(go)

    # ------------------------------------------------------------ drives and servers
    def mount_location(self, uri, win, cb):
        op = Gtk.MountOperation(parent=win)

        def done(f, res):
            try:
                f.mount_enclosing_volume_finish(res)
                cb(True, None)
            except GLib.Error as e:
                if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                    cb(True, None)
                else:
                    cb(False, None if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED) else e.message)
        Gio.File.new_for_uri(uri).mount_enclosing_volume(0, op, None, done)

    def mount_row(self, r, win, where=None):
        op = Gtk.MountOperation(parent=win)

        def err(e):
            if not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED) and \
                    not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                error_dialog(win, _("“%s” cannot be opened") % r.name, e.message)

        def done(v, res):
            try:
                v.mount_finish(res)
            except GLib.Error as e:
                err(e)
                return
            m = v.get_mount()
            if m and where != "none":
                self.open_location(m.get_default_location().get_uri(), win, where)
        if r.volume is not None:
            r.volume.mount(0, op, None, done)
        elif r.drive is not None and r.drive.can_start():
            r.drive.start(0, op, None, lambda d, res: None)
        elif r.drive is not None:
            r.drive.poll_for_media(None, lambda d, res: None)

    def unmount(self, r, win, how=None):
        """how: unmount, eject, stop or None = what fits the drive"""
        op = Gtk.MountOperation(parent=win)
        d, m, v = r.drive, r.mount, r.volume
        if m is not None:               # do not keep the drive busy ourselves
            root = m.get_root()
            home = GLib.filename_to_uri(GLib.get_home_dir(), None)

            def leave(w):
                for p in w.panes:
                    for t in p.tabs:
                        f = Gio.File.new_for_uri(t.uri)
                        if f.equal(root) or f.has_prefix(root):
                            t.browse(home)
            self.each_window(leave)
        if how is None:
            how = "stop" if d and d.can_stop() and d.is_removable() else \
                "eject" if (m and m.can_eject()) or (v and v.can_eject()) or (d and d.can_eject()) else "unmount"
        name = r.name

        def finish(obj, res, fn):
            try:
                getattr(obj, fn)(res)
                self.toast(win, _("“%s” can be removed now") % name if how != "unmount" else _("“%s” was unmounted") % name)
            except GLib.Error as e:
                if not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED):
                    error_dialog(win, _("“%s” could not be removed") % name, e.message)
        F = Gio.MountUnmountFlags.NONE
        if how == "stop":
            d.stop(F, op, None, finish, "stop_finish")
        elif how == "eject":
            o = m if m and m.can_eject() else v if v and v.can_eject() else d
            o.eject_with_operation(F, op, None, finish, "eject_with_operation_finish")
        elif m is not None:
            m.unmount_with_operation(F, op, None, finish, "unmount_with_operation_finish")


def log_errors():
    """Errors go to ~/.cache/monterra-files/log.txt, so that problems can be found later"""
    d = os.path.join(GLib.get_user_cache_dir(), "monterra-files")
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "log.txt")
        if os.path.exists(p) and os.path.getsize(p) > 200_000:
            os.replace(p, p + ".old")
        f = open(p, "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return
    faulthandler.enable(f)
    faulthandler.dump_traceback_later(15, file=f)       # if no window comes, the log shows where the start is stuck

    def note(text):
        f.write("%s [%d] %s\n" % (time.strftime("%F %T"), os.getpid(), text))

    def hook(*exc):
        note("".join(traceback.format_exception(*exc)))
        sys.__excepthook__(*exc)
    sys.excepthook = hook
    return note


def running_copy():
    """None = not running, True = running and answering, False = running but stuck"""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        if not bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                             GLib.Variant("(s)", (APP_ID,)), None, 0, 2000, None).unpack()[0]:
            return None
    except GLib.Error:
        return None
    try:
        bus.call_sync(APP_ID, "/" + APP_ID.replace(".", "/"), "org.gtk.Actions", "List", None, None, 0, 3000, None)
        return True
    except GLib.Error as e:
        return not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT)


def main():
    GLib.set_prgname("monterra-files")
    if "--version" in sys.argv:
        print("Monterra Files", VERSION)
        return 0
    if "--help" in sys.argv or "-h" in sys.argv:
        print("monterra-files [--tabs] [--select] [--quit] [folder or file …]")
        return 0
    for a in sys.argv[1:]:              # used by the installer
        if a.startswith("--set-default="):
            on = a.endswith("=yes")
            app = App()
            if on or app.is_default():  # also completes a standard that was chosen in the system settings
                app.set_default(on)
            return 0
    if "Wayland" not in type(Gdk.Display.get_default()).__name__:
        # Folders must open in every session, even with Monterra Files as the default: leave X11 to Nemo
        if "--quit" in sys.argv:
            return 0
        print("Monterra Files needs a Wayland session, opening Nemo instead", file=sys.stderr)
        os.execvp("nemo", ["nemo"] + (["--no-default-window"] if "--service" in sys.argv else
                                      [a for a in sys.argv[1:] if not a.startswith("--")]))
    note = log_errors() or (lambda _t: None)
    app = App()
    if running_copy() is False:         # do not wait for a stuck program, open an own window instead
        note("the running copy does not answer, starting independently")
        app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
    # Python must not tidy up closed windows inside a worker thread: GTK allows only the main thread
    gc.disable()
    GLib.timeout_add_seconds(20, lambda: gc.collect() is not None)
    note("start %s %s" % (VERSION, " ".join(sys.argv[1:])))
    import signal
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: app.quit() or False)
    try:
        code = app.run(sys.argv)
    finally:
        settings.save()
    faulthandler.cancel_dump_traceback_later()
    note("end")
    try:                                # a worker stuck on a dead drive keeps the process: at least free the name
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.set_exit_on_close(False)
        bus.close_sync(None)
    except GLib.Error:
        pass
    sys.stdout.flush()
    os._exit(code)                      # do not wait for preview threads
