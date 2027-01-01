# Runs every remaining function once and checks its effect: opening, clipboard, folders, keyboard, mouse, dragging,
# sidebar, dialogs, previews, properties … – run it in a Wayland session: dbus-run-session -- python3 tests/test_functions.py
import os, shutil, subprocess, sys, tempfile, time, traceback, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from monterra_files import app as A, base, dialogs, dnd, model, nemoext, netdrive, ops, places, preview, props, thumbs, window as W
from monterra_files.base import Gdk, Gio, GLib, Gtk, settings
settings.save = lambda: False
settings.data = dict(base.DEFAULTS, folders={}, tagged=[], servers=[], column_widths={}, recent_dests=[], tag_names={}, disabled_actions=[])
errors, logs = [], []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
D = tempfile.mkdtemp(dir=os.path.expanduser("~"), prefix="fn-")
U = GLib.filename_to_uri(D, None)
ran = []                                    # programs that would have been started
for m in (A, W, nemoext):
    m.spawn = lambda argv, cwd=None, parent=None, env=None: ran.append((list(argv), cwd, env))
places.BOOKMARKS = os.path.join(D, ".bookmarks")
def w(p, t="x", mode=None):
    p = os.path.join(D, p); os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(t, bytes) else "w") as f: f.write(t)
    if mode: os.chmod(p, mode)
    return p
ls = lambda *p: sorted(x for x in os.listdir(os.path.join(D, *p)) if not x.startswith("."))
read = lambda p: open(os.path.join(D, p)).read()
GLib.set_prgname("monterra-files")             # the same name as the installed program
app = A.App()
def pump(s=.2, until=None):
    c, t = GLib.MainContext.default(), time.time()
    while time.time() - t < (s if until is None else 10):
        if until and until(): return pump(.1)
        if not c.iteration(False): time.sleep(.004)
    assert until is None, "timeout"
def dialogs_open(): return [t for t in Gtk.Window.list_toplevels() if isinstance(t, Gtk.Dialog) and t.get_visible()]
def answer(what, fn):
    """Calls fn and answers the dialog it opens: a response, or a function that gets the dialog"""
    seen = []
    def go():
        d = [x for x in dialogs_open() if x not in old]
        if not d: return len(seen) < 60 and not seen.append(0)
        seen.append(d[0]); what(d[0]) if callable(what) else d[0].response(what)
        return False
    old = dialogs_open(); GLib.timeout_add(80, go); fn(); pump(.35)
    assert seen and seen[-1], "no dialog"; return seen[-1]
def all_of(widget, kind):
    out = [widget] if isinstance(widget, kind) else []
    for c in (widget.get_children() if isinstance(widget, Gtk.Container) else []): out += all_of(c, kind)
    return out
def menu_items(m): return {(i.get_label() or ""): i for i in m.get_children() if not isinstance(i, Gtk.SeparatorMenuItem)}
OK, NO = Gtk.ResponseType.OK, Gtk.ResponseType.CANCEL
C, S, M1 = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK, Gdk.ModifierType.MOD1_MASK
tests = []
def test(f): tests.append(f); return f
class T: pass

def setup():
    T.win = win = app.get_windows()[0]; T.run = win.run
    T.menus = []
    win._pop = lambda _w, m, ev=None: (m.show_all(), T.menus.append(m))
def go(u, tab=None):
    t = tab or T.win.tab; t.browse(u); pump(until=lambda: not t.directory.loading); pump(.08)
def idle(): pump(until=lambda: not ops.manager.jobs); pump(.35)
def names(): return [i.name for i in T.win.tab.view.items]
def pick(*n):
    T.win.tab.select([T.win.tab.directory.gfile.get_child(x).get_uri() for x in n]); pump(.05)
    assert len(T.win.tab.selected()) == len(n), (n, names())
def sel(): return [i.name for i in T.win.tab.selected()]
def key(kv, mods=0, widget=None):
    win = T.win
    e = Gdk.Event.new(Gdk.EventType.KEY_PRESS); e.window = win.get_window(); e.keyval = kv; e.state = Gdk.ModifierType(int(mods))
    e.time = 0; ok, ks = Gdk.Keymap.get_for_display(win.get_display()).get_entries_for_keyval(kv)
    if ok and ks: e.hardware_keycode = ks[0].keycode; e.group = ks[0].group
    e.set_device(win.get_display().get_default_seat().get_keyboard())
    (widget or win).event(e); pump(.06)
def mouse(widget, kind, x, y, button=1, state=0, window=None, send=None):
    e = Gdk.Event.new(getattr(Gdk.EventType, kind)); e.window = window or widget.get_window(); e.x, e.y = x, y
    if kind == "MOTION_NOTIFY": e.motion.state = Gdk.ModifierType(int(state))
    else: e.button.button = button; e.button.state = Gdk.ModifierType(int(state))
    e.set_device(widget.get_display().get_default_seat().get_pointer())
    (send or widget.event)(e); pump(.03)

@test
def folders_by_every_way():
    go(U); T.run("home"); pump(); assert T.win.tab.uri == GLib.filename_to_uri(os.path.expanduser("~"), None)
    T.run("back"); pump(); assert T.win.tab.uri == U; T.run("forward"); pump(); assert T.win.tab.uri != U
    go(U); go(U + "/sub"); go(U + "/sub/deep"); T.run("up"); pump(.3); assert T.win.tab.uri == U + "/sub" and sel() == ["deep"], sel()
    T.menus.clear()
    class E3: button = 3
    T.win._history_menu(T.win.b_back, E3, -1); m = T.menus.pop(); assert len(m.get_children()) >= 3
    m.get_children()[1].activate(); pump(.3); assert T.win.tab.uri == U + "/sub", T.win.tab.uri
    assert len(T.win.tab.forward) == 2; T.win.tab.go_to(2); pump(.3); assert T.win.tab.uri == U + "/sub", T.win.tab.uri
    T.win._title_menu(T.win.b_title); its = T.menus.pop().get_children(); assert len(its) > 4
    for n in ("trash", "computer", "network", "recent", "starred"): T.run("go_" + n); pump(.3)
    assert T.win.tab.uri == model.STARRED; go(U)
    w("late.txt"); os.unlink(D + "/late.txt"); T.run("reload"); pump(.4)
    go(U + "/a.txt"); assert T.win.tab.uri == U and sel() == ["a.txt"], (T.win.tab.uri, sel())      # a file: its folder

@test
def location_field():
    go(U); w("neuer ordner/x"); T.run("location"); e = T.win.entry; assert T.win.title_stack.get_visible_child_name() == "entry"
    e.set_text(D + "/neu"); key(Gdk.KEY_Tab, 0, e); assert e.get_text() == D + "/neuer ordner/", e.get_text()
    e.activate(); pump(.3); assert T.win.tab.uri == U + "/neuer%20ordner"
    os.makedirs(D + "/neuer ordner/später"); T.run("location"); e.set_text(D + "/neuer ordner/sp"); key(Gdk.KEY_Tab, 0, e)
    assert e.get_text().endswith("später/"), e.get_text()
    os.makedirs(D + "/neuer ordner/zuletzt"); key(Gdk.KEY_Escape, 0, e); assert T.win.title_stack.get_visible_child_name() == "title"
    T.run("location"); e.set_text(D + "/neuer ordner/zu"); key(Gdk.KEY_Tab, 0, e); assert e.get_text().endswith("zuletzt/"), "completion is out of date: " + e.get_text()
    e.set_text("../sub"); e.activate(); pump(.3); assert T.win.tab.uri == U + "/sub", T.win.tab.uri
    T.run("location"); e.set_text("trash:///"); e.activate(); pump(.3); assert T.win.tab.uri == model.TRASH
    T.run("location"); e.set_text("~"); e.activate(); pump(.3); assert T.win.tab.uri.endswith(os.path.basename(os.path.expanduser("~")))
    go(U)

@test
def open_everything():
    launched = []; old = app._launch; app._launch = lambda a, uris, win: launched.append((a, uris)) or True
    go(U); ran.clear(); pick("sub"); T.run("open"); pump(.3); assert T.win.tab.uri == U + "/sub"
    go(U); n = len(T.win.pane.tabs); pick("sub"); T.run("open_tab"); pump(); assert len(T.win.pane.tabs) == n + 1; T.win.pane.close_tab(T.win.pane.tabs[-1]); pump()
    T.run("open_window"); pump(.4); ws = [x for x in app.get_windows() if x is not T.win]; assert len(ws) == 1 and ws[0].tab.uri == U + "/sub"; ws[0].close(); pump()
    pick("sub"); T.run("open_other_pane"); pump(.4); assert len(T.win.panes) == 2 and T.win.tab.uri == U + "/sub"; T.run("dual"); pump(.3); go(U)
    pick("sub", "neuer ordner"); T.run("open"); pump(.4); assert len(T.win.pane.tabs) == 3; [T.win.pane.close_tab(t) for t in T.win.pane.tabs[1:]]; pump(); go(U)
    # programs, scripts, launchers
    settings["exec_text"] = "ask"; pick("run.sh")
    answer(3, lambda: T.run("open")); assert ran.pop()[0] == [D + "/run.sh"]
    settings["terminal"] = "true"; answer(2, lambda: T.run("open")); assert ran.pop()[0] == ["true", "-e", D + "/run.sh"]
    answer(0, lambda: T.run("open")); assert not ran and not launched
    settings["exec_text"] = "run"; T.run("open"); assert ran.pop()[0] == [D + "/run.sh"]
    w("web.desktop", "[Desktop Entry]\nType=Link\nName=x\nURL=%s/sub\n" % U); w("prog.desktop", "[Desktop Entry]\nType=Application\nName=Prog\nExec=true\n"); pump(.6)
    pick("web.desktop"); T.run("open"); pump(.3); assert T.win.tab.uri == U + "/sub"; go(U)
    pick("prog.desktop"); answer(NO, lambda: T.run("open")); assert not launched
    answer(OK, lambda: T.run("open")); assert launched.pop()[0].get_name() == "Prog" and os.access(D + "/prog.desktop", os.X_OK)
    T.run("open"); assert launched.pop()
    # documents
    Gio.AppInfo.create_from_commandline("true %U", "Alles", Gio.AppInfoCreateFlags.SUPPORTS_URIS).set_as_default_for_type("text/plain")
    pick("a.txt", "b.txt"); T.run("open"); assert len(launched) == 1 and len(launched[0][1]) == 2, launched; launched.clear()
    assert app.apps_for(T.win.tab.selected()); m = T.win._open_with(T.win.tab.selected()); m.show_all(); m.get_children()[0].activate(); assert launched; launched.clear()
    w("x.qqqq", b"\0\1\2\3" * 9); pump(.5); pick("x.qqqq"); answer(NO, lambda: T.run("open")); answer(NO, lambda: T.run("open_with")); assert not launched
    app._launch = old
    settings["terminal"] = "true"; pick("a.txt"); T.run("terminal"); pump(.1); assert ran.pop()[1] == D; settings["terminal"] = ""; T.run("in_nemo"); assert ran.pop()[0] == ["nemo", U]
    T.run("admin"); pump(.5); assert T.win.tab.uri.startswith("admin://"), T.win.tab.uri; go(U)

@test
def clipboard():
    go(U); cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    pick("a.txt"); T.run("copy_path"); assert cb.wait_for_text() == D + "/a.txt"; T.win.do_copy_folder_path(); assert cb.wait_for_text() == D
    T.run("copy"); assert cb.wait_for_uris() == [U + "/a.txt"] and cb.wait_for_text() == D + "/a.txt"
    assert bytes(cb.wait_for_contents(A.GNOME_FILES).get_data()) == b"copy\n" + (U + "/a.txt").encode()
    pick("ziel"); T.run("paste_into"); idle(); assert ls("ziel") == ["a.txt"]
    go(U + "/ziel"); T.run("paste_link"); idle(); assert [x for x in ls("ziel") if os.path.islink(D + "/ziel/" + x)], ls("ziel")
    go(U); pick("b.txt"); T.run("cut"); assert app.cut_uris; key(Gdk.KEY_Escape); assert not app.cut_uris
    T.run("cut"); go(U + "/ziel"); T.run("paste"); idle(); assert "b.txt" in ls("ziel") and "b.txt" not in ls() and not app.cut_uris
    T.run("undo"); idle(); assert "b.txt" in ls(); T.run("redo"); idle(); assert "b.txt" not in ls(); T.run("undo"); idle()
    app._selection_lost(); cb.set_text("nur Text", -1); T.run("paste"); pump(.2); assert not ops.manager.jobs
    # what another file manager offers
    o = Gtk.Invisible(); o.connect("selection-get", lambda _w, d, _i, _t: d.set(d.get_target(), 8, ("cut\n%s/c.txt" % U).encode()))
    Gtk.selection_add_target(o, Gdk.SELECTION_CLIPBOARD, A.GNOME_FILES, 0); w("c.txt", "c"); Gtk.selection_owner_set(o, Gdk.SELECTION_CLIPBOARD, 0)
    assert app._read_clipboard() == (True, [U + "/c.txt"]); go(U + "/ziel"); T.run("paste"); idle(); assert "c.txt" in ls("ziel") and "c.txt" not in ls()
    go(U)

@test
def copies_moves_links():
    go(U); pick("a.txt"); app._pick_folder = lambda _w, _t: U + "/ziel2"; os.makedirs(D + "/ziel2")
    T.run("copy_to"); idle(); assert ls("ziel2") == ["a.txt"] and settings["recent_dests"] == [U + "/ziel2"]
    w("m.txt"); pump(.5); pick("m.txt"); T.run("move_to"); idle(); assert "m.txt" in ls("ziel2") and "m.txt" not in ls()
    pick("a.txt"); m = T.win._dest_menu(False); assert any("ziel2" in k for k in menu_items(m)); m.destroy()
    T.run("link"); idle(); l = [x for x in ls() if os.path.islink(D + "/" + x)]; assert l and os.readlink(D + "/" + l[0]) == D + "/a.txt"; T.run("undo"); idle()
    T.run("new_file"); idle(); assert T.win.tab.renamer; T.win.tab.renamer.set_text("neu.md"); T.win.tab.renamer.activate(); idle(); assert "neu.md" in ls()
    w("vorlage.odt", "V"); app.new_from_template(T.win.tab, D + "/vorlage.odt"); idle(); T.win.tab.cancel_rename(); assert "vorlage (2).odt" in ls() and read("vorlage (2).odt") == "V"
    T.run("dual"); pump(.4); go(U + "/ziel"); T.run("switch_pane"); pump(); pick("neu.md"); T.run("move_other"); idle(); assert "neu.md" in ls("ziel") and "neu.md" not in ls()
    go(model.TRASH, T.win.other.tab); pick("a.txt"); assert not T.win.enabled("copy_other") and not T.win.enabled("move_other"), "copying into the trash view"
    T.run("same_pane"); pump(.3); assert T.win.other.tab.uri == U; T.run("dual"); pump(.3)

@test
def deleting():
    go(U)
    for n in ("d1", "d2", "d3"): w(n)
    pump(.5); pick("d1"); answer(NO, lambda: T.run("delete")); assert "d1" in ls(); answer(OK, lambda: T.run("delete")); idle(); assert "d1" not in ls() and sel() == ["d2"], sel()
    settings["confirm_trash"] = True; answer(NO, lambda: T.run("trash")); assert "d2" in ls(); settings["confirm_trash"] = False
    T.run("trash"); idle(); assert "d2" not in ls(); assert T.win.toast_rev.get_reveal_child()
    b = all_of(T.win.toast_box, Gtk.Button)[0]; b.clicked(); idle(); assert "d2" in ls() and sel() == ["d2"], sel()
    pick("d2", "d3"); T.run("trash"); idle(); go(model.TRASH); pump(.8); d = [i for i in T.win.tab.view.items if i.display == "d3"]; assert d
    T.win.tab.select([d[0].uri]); assert T.win.enabled("restore") and not T.win.enabled("cut") and T.win.enabled("delete"); pump(.1); assert T.win.tab._trash[0].get_sensitive()
    d = answer(NO, lambda: T.run("open")) if T.win.enabled("open") else None
    app.open_items(T.win.tab.selected(), T.win.tab); pump(.1); [x.response(NO) for x in dialogs_open()]
    answer(NO, lambda: T.run("empty_trash")); answer(OK, lambda: T.run("empty_trash")); idle(); pump(.8); go(model.TRASH); assert not T.win.tab.view.items, names(); go(U)

@test
def selecting():
    go(U); answer(lambda d: (all_of(d, Gtk.Entry)[0].set_text("*.TXT"), d.response(OK)), lambda: T.run("select_pattern"))
    assert sel() and all(x.endswith(".txt") for x in sel()); n = len(sel()); T.run("invert"); assert len(sel()) == len(names()) - n
    T.run("view_grid"); pump(); g = T.win.tab.view; g.grab_focus(); T.win.tab.type_ahead("b"); assert sel()[0].startswith("b"); T.win.tab._type = ["", 0]
    key(Gdk.KEY_n); key(Gdk.KEY_e); assert sel()[0].startswith("ne"), sel(); T.win.tab._type = ["", 0]
    key(Gdk.KEY_Home); assert sel() == names()[:1]; key(Gdk.KEY_End); assert sel() == names()[-1:]; key(Gdk.KEY_Home); key(Gdk.KEY_Right); assert sel() == [names()[1]]
    key(Gdk.KEY_Right, S); key(Gdk.KEY_Right, S); assert sel() == names()[1:4], sel(); key(Gdk.KEY_Down); key(Gdk.KEY_Up); key(Gdk.KEY_Page_Down); key(Gdk.KEY_Page_Up)
    key(Gdk.KEY_Home); key(Gdk.KEY_Right, C); key(Gdk.KEY_space, C); assert len(sel()) == 2, sel(); key(Gdk.KEY_Escape); assert not sel()
    for v in ("compact", "gallery", "list", "columns"):
        T.run("view_" + v); pump(.3); T.win.tab.view.grab_focus(); key(Gdk.KEY_Home); 
        for k in (Gdk.KEY_Down, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Left, Gdk.KEY_End): key(k)
        key(Gdk.KEY_a, C); assert len(sel()) == len(names()), (v, sel())
    T.run("view_grid"); pump()

@test
def keyboard():
    go(U); T.win.tab.view.grab_focus(); pick("sub"); key(Gdk.KEY_Return); pump(.3); assert T.win.tab.uri == U + "/sub"; key(Gdk.KEY_BackSpace); pump(.3); assert T.win.tab.uri == U
    key(Gdk.KEY_Left, M1); pump(.3); assert T.win.tab.uri == U + "/sub"; key(Gdk.KEY_Up, M1); pump(.3)
    key(Gdk.KEY_t, C); pump(); assert len(T.win.pane.tabs) == 2; key(Gdk.KEY_1, M1); pump(); assert T.win.tab is T.win.pane.tabs[0]; key(Gdk.KEY_Tab, C); pump(); assert T.win.tab is T.win.pane.tabs[1]
    key(Gdk.KEY_w, C); pump(); assert len(T.win.pane.tabs) == 1; key(Gdk.KEY_T, C | S); pump(); assert len(T.win.pane.tabs) == 2; key(Gdk.KEY_w, C); pump()
    for k, v in ((2, "list"), (3, "compact"), (4, "columns"), (5, "gallery"), (1, "grid")): key(Gdk.KEY_0 + k, C); pump(); assert T.win.tab.view_name == v
    z = T.win.tab.get_zoom(); key(Gdk.KEY_plus, C); assert T.win.tab.get_zoom() > z; key(Gdk.KEY_minus, C); key(Gdk.KEY_0, C); assert T.win.tab.get_zoom() == 80
    key(Gdk.KEY_h, C); assert settings["show_hidden"]; key(Gdk.KEY_h, C); key(Gdk.KEY_F9); assert not settings["sidebar"]; key(Gdk.KEY_F9)
    key(Gdk.KEY_F3); pump(.3); assert len(T.win.panes) == 2; a = T.win.pane; key(Gdk.KEY_F6); pump(); assert T.win.pane is not a; key(Gdk.KEY_F3); pump(.3)
    pick("a.txt"); key(Gdk.KEY_F2); pump(.2); assert T.win.tab.renamer; key(Gdk.KEY_Escape); assert not T.win.tab.renamer
    key(Gdk.KEY_F2); r = T.win.tab.renamer; r.set_text("a1.txt"); key(Gdk.KEY_Tab, 0, r); idle(); pump(.5); assert "a1.txt" in ls() and T.win.tab.renamer, ls(); T.win.tab.cancel_rename(); T.run("undo"); idle(); assert "a.txt" in ls()
    key(Gdk.KEY_l, C); assert T.win.title_stack.get_visible_child_name() == "entry"; key(Gdk.KEY_Escape)
    key(Gdk.KEY_slash); assert T.win.entry.get_text() == "/"; key(Gdk.KEY_Escape); key(Gdk.KEY_asciitilde); assert T.win.entry.get_text() == "~/"; key(Gdk.KEY_Escape)
    T.win.tab.view.grab_focus(); pick("a.txt"); key(Gdk.KEY_space); pump(.3); assert T.win.quickwin; key(Gdk.KEY_space, 0, T.win.quickwin); pump(); assert not T.win.quickwin
    key(Gdk.KEY_F11); pump(.4); assert T.win._fs; key(Gdk.KEY_F11); pump(.4)
    key(Gdk.KEY_Alt_L); e = Gdk.Event.new(Gdk.EventType.KEY_RELEASE); e.keyval = Gdk.KEY_Alt_L; e.window = T.win.get_window(); T.win._key_release(T.win, e); assert T.win.menubar.get_visible(); T.win._show_menubar(False)
    key(Gdk.KEY_Menu); pump(.2); T.win._menu.popdown(); pump()
    pick("d2") if "d2" in ls() else None
    for b in (8, 9): mouse(T.win, "BUTTON_PRESS", 5, 5, b); pump(.3)
    go(U)

@test
def tabs():
    go(U); p = T.win.pane; T.run("new_tab"); T.run("new_tab"); pump(); assert len(p.tabs) == 3
    go(U + "/sub"); lab = p.nb.get_tab_label(T.win.tab)
    class E: button = 3
    shown = []; old = Gtk.Menu.popup_at_pointer; Gtk.Menu.popup_at_pointer = lambda m, _e: shown.append(m)
    try:
        p._tab_press(lab, E, T.win.tab); k = [i for i in shown.pop().get_children()]; k[3].activate(); pump(.4)
        ws = [x for x in app.get_windows() if x is not T.win]; assert ws and ws[0].tab.uri == U + "/sub" and len(p.tabs) == 2; ws[0].close(); pump()
        p._tab_press(lab, E, p.tabs[0]); k = shown.pop().get_children(); k[2].activate(); pump(); assert len(p.tabs) == 1
    finally: Gtk.Menu.popup_at_pointer = old
    T.run("new_tab"); pump(); E.button = 2; p._tab_press(None, E, T.win.tab); pump(); assert len(p.tabs) == 1
    T.run("prev_tab"); T.run("new_window"); pump(.4); ws = [x for x in app.get_windows() if x is not T.win]; assert ws; ws[0].run("close_window"); pump(.2); assert len(app.get_windows()) == 1, app.get_windows()

@test
def views_and_settings():
    go(U); T.run("view_list"); pump(.3); T.run("reset_view"); pump(.2)
    v = T.win.tab.view; T.win.tab.toggle_column("owner"); T.win.tab.toggle_column("perms"); pump(.2); assert "owner" in T.win.tab.view.cols
    for c, _n in model.COLUMNS: model.column_text(T.win.tab.view.items[0], c)
    T.win.tab.toggle_column("owner"); T.win.tab.toggle_column("perms"); pump(); assert "owner" not in T.win.tab.view.cols
    o = [n for n in names()]; T.run("reverse"); pump(); assert names() != o; T.run("reverse"); pump()
    tv = v.tv; p = tv.find({U + "/sub"})[U + "/sub"]; tv.set_cursor(p, None, False); tv.grab_focus(); key(Gdk.KEY_Right); pump(.4); assert (U + "/sub") in v.subs and tv.find({U + "/sub/inner.txt"})
    w("sub/plötzlich.txt"); pump(.8); assert tv.find({GLib.filename_to_uri(D + "/sub/plötzlich.txt", None)}); key(Gdk.KEY_Left); pump(.2); assert not v.subs
    for k in ("folders_first", "favorites_first", "si_units", "tooltips"): settings[k] = not settings[k]; pump(.05); settings[k] = not settings[k]
    settings["remember_folder_view"] = False; assert T.win.tab.sorting() == ("name", False); settings["remember_folder_view"] = True
    T.win.tab.tooltip(T.win.tab.view.items[0]); T.run("view_grid"); pump(.2)
    settings["dual_vertical"] = True; T.run("dual"); pump(.3); T.run("dual"); settings["dual_vertical"] = False; pump()
    T.run("view_list"); wide = lambda: T.win.tab.view.root.get_hadjustment().get_upper() - T.win.tab.view.root.get_hadjustment().get_page_size(); c = lambda: [x.get_visible() for x in T.win.tab.view.cols.values()]
    for x, y, n in ((600, 420, 1), (1080, 680, 3), (760, 500, 2), (1080, 680, 3)): T.win.resize(x, y); pump(.6); assert wide() < 1 and T.win.tab.view.tv.name_col.get_width() >= 140, (x, wide()); assert c().count(True) >= n, (x, c())
    T.run("view_grid"); pump(.2)
    T.win._toggle_max(); pump(.5); T.win._toggle_max(); pump(.5); Gtk.Settings.get_default().set_property("gtk-decoration-layout", "close,minimize,maximize:"); pump(.2)
    T.win.do_tree(); pump(.3); T.win.do_tree(); pump(.3); Gtk.Settings.get_default().set_property("gtk-decoration-layout", ":minimize,maximize,close"); pump(.2)

@test
def grid_mouse():
    go(U); T.run("view_grid"); pump(.4); g = T.win.tab.view
    def at(n, part="icon_rect"):
        x, y, a, b = getattr(g, part)(g.index[U + "/" + n]); return x + a / 2, y + b / 2 - g.adj.get_value()
    mouse(g, "BUTTON_PRESS", *at("a.txt")); mouse(g, "BUTTON_RELEASE", *at("a.txt")); assert sel() == ["a.txt"]
    mouse(g, "BUTTON_PRESS", *at("sub"), 1, C); mouse(g, "BUTTON_RELEASE", *at("sub"), 1, C); assert len(sel()) == 2
    mouse(g, "BUTTON_PRESS", *at("sub")); mouse(g, "BUTTON_RELEASE", *at("sub")); assert sel() == ["sub"]
    mouse(g, "BUTTON_PRESS", *at("a.txt"), 1, S); assert len(sel()) > 1; mouse(g, "BUTTON_RELEASE", *at("a.txt"), 1, S)
    h = g.get_allocated_height() - 3; mouse(g, "BUTTON_PRESS", 2, h); assert not sel()
    mouse(g, "MOTION_NOTIFY", 300, 20, 1, Gdk.ModifierType.BUTTON1_MASK); assert g.band and sel(); mouse(g, "MOTION_NOTIFY", 600, -30, 1, Gdk.ModifierType.BUTTON1_MASK); pump(.15); mouse(g, "BUTTON_RELEASE", 600, 5); assert not g.band and not g._auto
    g.unselect(); mouse(g, "BUTTON_PRESS", *at("a.txt"), 3); assert sel() == ["a.txt"] and T.menus; mouse(g, "BUTTON_PRESS", 2, h, 3); assert not sel()
    n = len(T.win.pane.tabs); mouse(g, "BUTTON_PRESS", *at("sub"), 2); pump(.2); assert len(T.win.pane.tabs) == n + 1; T.win.pane.close_tab(T.win.pane.tabs[-1]); pump(.2)
    mouse(g, "BUTTON_PRESS", *at("sub")); mouse(g, "BUTTON_RELEASE", *at("sub")); mouse(g, "DOUBLE_BUTTON_PRESS", *at("sub")); pump(.3); assert T.win.tab.uri == U + "/sub"; go(U); g = T.win.tab.view
    pick("a.txt"); g.grab_focus(); mouse(g, "BUTTON_PRESS", *at("a.txt", "label_rect")); mouse(g, "BUTTON_RELEASE", *at("a.txt", "label_rect")); pump(1); assert T.win.tab.renamer, "slow second click"; T.win.tab.cancel_rename()
    settings["single_click"] = True; mouse(g, "MOTION_NOTIFY", *at("sub")); mouse(g, "BUTTON_PRESS", *at("sub")); mouse(g, "BUTTON_RELEASE", *at("sub")); pump(.3); assert T.win.tab.uri == U + "/sub"; settings["single_click"] = False; go(U)
    e = Gdk.Event.new(Gdk.EventType.SCROLL); e.window = g.get_window(); e.scroll.direction = Gdk.ScrollDirection.UP; e.scroll.state = C; z = T.win.tab.get_zoom(); g.event(e); assert T.win.tab.get_zoom() > z; T.run("zoom_reset")

@test
def dragging():
    go(U); d = T.win.tab.view.dest; AC = Gdk.DragAction
    class Ctx:
        def __init__(s, a=dnd.ALL): s.a = a
        def get_actions(s): return s.a
    g = T.win.tab.view; x, y, a, b = g.icon_rect(g.index[U + "/sub"]); y -= g.adj.get_value()
    dnd.current = [U + "/a.txt"]; r = d.decide(Ctx(), x + 9, y + 9); assert r[0] == U + "/sub" and r[2] == AC.MOVE, r
    assert d.decide(Ctx(AC.COPY), x + 9, y + 9)[2] == AC.COPY; assert d.decide(Ctx(), 2, 2)[2] == 0
    dnd.current = [U + "/sub"]; assert d.decide(Ctx(), x + 9, y + 9)[0] is None; dnd.drag_end()
    M = Gdk.ModifierType
    for m, want in ((C, AC.COPY), (S, AC.MOVE), (C | S, AC.LINK), (M1, AC.ASK)): assert dnd.pick_action([U + "/a.txt"], U + "/sub", m, dnd.ALL) == want
    assert dnd.pick_action(["trash:///x"], U, M(0), dnd.ALL) == AC.MOVE and dnd.pick_action([U], model.TRASH, M(0), dnd.ALL) == AC.MOVE
    drop = T.win.tab.drop
    w("z1"); w("z2"); w("z3"); w("z4"); pump(.4); drop([U + "/z1"], U + "/sub", AC.MOVE); idle(); assert "z1" in ls("sub") and "z1" not in ls()
    drop([U + "/z2"], U + "/sub", AC.COPY); idle(); assert "z2" in ls("sub") and "z2" in ls(); drop([U + "/z3"], U + "/sub", AC.LINK); idle(); assert os.path.islink(D + "/sub/z3")
    drop([U + "/z4"], model.TRASH, AC.MOVE); idle(); assert "z4" not in ls(); drop([U + "/z2"], model.TAGGED + "blue", AC.LINK); pump(.4); assert T.win.tab.directory.items[U + "/z2"].tag == "blue"
    drop(["https://example.org/seite"], U, AC.COPY); idle(); assert any(x.startswith("example.org") for x in ls()), ls()
    old = Gtk.Menu.popup_at_pointer; Gtk.Menu.popup_at_pointer = lambda *_a: None; drop([U + "/z2"], U + "/ziel", AC.ASK); Gtk.Menu.popup_at_pointer = old
    app._menu.get_children()[1].activate(); idle(); assert "z2" in ls("ziel"); items = T.win.tab.view.items[:2]; dnd.drag_picture(g, items)
    if model.starred().x: drop([U + "/a.txt"], model.STARRED, AC.LINK); pump(.3); model.starred().remove(U + "/a.txt")
    # the views with rows
    for v in ("list", "columns"):
        T.run("view_" + v); pump(.4); r = T.win.tab.view.tv if v == "list" else T.win.tab.view.active.rows
        a = r.get_cell_area(r.find({U + "/sub"})[U + "/sub"], r.name_col); X, Y = r.convert_bin_window_to_widget_coords(a.x + 5, a.y + 5)
        assert r._drop_target(X, Y)[0] == U + "/sub", v; r._drop_mark(r._drop_target(X, Y)[1]); r._drop_hover(r._drop_target(X, Y)[1]); r._drop_mark(None); pump(.3)
    T.run("view_grid"); pump(.3); go(U)

@test
def sidebar():
    go(U); pl = T.win.places; bm = places.bookmarks(); assert T.win.enabled("bookmark"); pick("sub"); T.run("bookmark"); assert bm.has(U + "/sub"); assert W.ACTIONS["bookmark"][0] not in T.win.text("bookmark")
    pick("ziel"); T.run("bookmark"); bm.move(U + "/ziel", 0); assert bm.list[0][0] == U + "/ziel"; bm.rename(U + "/ziel", "Mein Ziel"); assert "Mein Ziel" in open(places.BOOKMARKS).read()
    rows = {r.uri: r for r in pl.list.get_children()}; r = rows[U + "/ziel"]; assert r.name == "Mein Ziel"
    pl.list.emit("row-activated", r); pump(.3); assert T.win.tab.uri == U + "/ziel"; go(U)
    pump(.2); r = {r.uri: r for r in pl.list.get_children()}[U + "/ziel"]; al = r.get_allocation(); dnd.current = [U + "/sub/deep"]
    t = pl._target(5, al.y + 1); assert t[0] == "monterra-bookmark:", t; pl._mark(t[1]); pl._mark(None); pl._dropped([U + "/sub/deep"], *t[:1], None); assert bm.list[0][0] == U + "/sub/deep", bm.list
    pump(.1); r = {r.uri: r for r in pl.list.get_children()}[U + "/ziel"]; al = r.get_allocation(); dnd.current = [U + "/a.txt"]; t = pl._target(5, al.y + al.height // 2); assert t[0] == U + "/ziel"; dnd.current = []
    shown = []; old = Gtk.Menu.popup_at_pointer; Gtk.Menu.popup_at_pointer = lambda m, _e=None: shown.append(m)
    try:
        for r in pl.list.get_children():
            if r.kind != "section": pl.menu(r, None)
        assert len(shown) > 12; shown.clear(); pl.menu({r.uri: r for r in pl.list.get_children()}[U + "/ziel"], None)
        answer(lambda d: (all_of(d, Gtk.Entry)[0].set_text("Anders"), d.response(OK)), lambda: shown[-1].get_children()[4].activate()); assert ("Anders" in [n for _u, n in bm.list]), bm.list
        shown.clear(); pl.menu({r.uri: r for r in pl.list.get_children()}[U + "/ziel"], None); shown[-1].get_children()[5].activate(); assert not bm.has(U + "/ziel")
        tag = next(r for r in pl.list.get_children() if r.kind == "tag"); pl.menu(tag, None); answer(lambda d: (all_of(d, Gtk.Entry)[0].set_text("Eilig"), d.response(OK)), lambda: shown[-1].get_children()[4].activate())
        assert base.tag_name("red") == "Eilig" and any(r.name == "Eilig" for r in pl.list.get_children() if r.kind == "tag"); settings["tag_names"] = {}
        pl._section_menu(None); shown[-1].get_children()[0].set_active(False); pump(.1); assert model.RECENT not in [r.uri for r in pl.list.get_children()]; pl._hide("recent")
    finally: Gtk.Menu.popup_at_pointer = old
    n = len(pl.list.get_children()); pl._toggle("tags"); pump(.1); assert len(pl.list.get_children()) == n - 7; pl._toggle("tags"); pump(.1)
    bm.remove(U + "/sub"); bm.remove(U + "/sub/deep"); 
    with open(places.BOOKMARKS, "w") as f: f.write(U + "/sub Von außen\n")
    bm._later(); pump(.5); assert any(getattr(r, "name", "") == "Von außen" for r in pl.list.get_children()), bm.list
    T.run("go_starred"); pump(.3); assert not T.win.enabled("bookmark"), "bookmark without effect"; go(U)
    # tree
    T.run("tree"); pump(.4); t = T.win.places; go(U + "/sub"); pump(.2); os.makedirs(D + "/baumneu"); go(U + "/baumneu"); pump(.3); m, it = t.tv.get_selection().get_selected()
    assert it is not None and m[it][0] == U + "/baumneu", "a new folder is missing in the tree"; go(U); p = t.tv.get_selection().get_selected_rows()[1][0]; t.tv.collapse_row(p); t.tv.expand_row(p, False)
    os.makedirs(D + "/.geheim"); os.makedirs(D + "/baum0"); T.win.places.tv.expand_row(t.store.get_path(t._child(t.tv.get_selection().get_selected()[1], U + "/sub")), False); pump(1); kids = lambda: [r[0].rsplit("/", 1)[1] for r in t.store[t.tv.get_selection().get_selected()[1]].iterchildren()]
    assert "baum0" in kids() and kids().index("baum0") < kids().index("baumneu") and ".geheim" not in kids() and t._filled(t._child(t.tv.get_selection().get_selected()[1], U + "/sub")), kids(); T.run("hidden"); pump(.3); assert ".geheim" in kids(); T.run("hidden"); pump(.3); os.rmdir(D + "/baum0"); pump(1); assert "baum0" not in kids() and ".geheim" not in kids(); T.run("tree"); pump(.3)

@test
def bulk_rename():
    for n in ("p1.jpg", "p2.jpg", "p3.jpg"): w("bilder/" + n, n)
    go(U + "/bilder"); T.run("select_all"); b = []
    def dlg(d): b.append(d)
    T.run("rename"); pump(.3); d = [x for x in dialogs_open() if isinstance(x, dialogs.BulkRename)][0]
    d.find.set_text("P1"); d.repl.set_text("q1"); assert d.new == ["q1.jpg", "p2.jpg", "p3.jpg"]; d.case.set_active(True); assert d.new[0] == "p1.jpg" and not d.ok.get_sensitive(); d.case.set_active(False)
    d.regex.set_active(True); d.find.set_text("("); assert d.msg.get_text() and not d.ok.get_sensitive(); d.find.set_text(r"p(\d)"); d.repl.set_text(r"\1x"); assert d.new[0] == "1x.jpg"
    d.find.set_text(r"\d"); d.repl.set_text(""); assert not d.ok.get_sensitive(); d.stack.set_visible_child_name("add"); d.before.set_text("a-"); d.after.set_text("-b"); assert d.new[0] == "a-p1-b.jpg"
    d.stack.set_visible_child_name("format"); d.base.set_text("Urlaub"); assert d.new == ["Urlaub 01.jpg", "Urlaub 02.jpg", "Urlaub 03.jpg"], d.new; d.kind.set_active_id("numfirst"); assert d.new[0] == "01 Urlaub.jpg"; d.kind.set_active_id("date"); d.kind.set_active_id("num")
    d.response(OK); idle(); assert ls("bilder") == ["Urlaub 01.jpg", "Urlaub 02.jpg", "Urlaub 03.jpg"]; assert len(sel()) == 3; T.run("undo"); idle(); assert ls("bilder")[0] == "p1.jpg"; go(U)

@test
def server_dialog():
    d = dialogs.ConnectDialog(T.win); pump(.1); assert not d.ok.get_sensitive()
    for kind, host, port, share, user, want in (("sftp", "h.de", "", "", "", "sftp://h.de/"), ("sftp", "h.de", "2222", "/srv/a b", "ich", "sftp://ich@h.de:2222/srv/a%20b"),
            ("smb", "\\\\nas\\daten", "", "", "dom;ich", "smb://dom;ich@nas/daten"), ("ftp", "fe80::1", "", "", "", "ftp://[fe80::1]/"), ("ftp", "smb://nas/x", "", "", "", "smb://nas/x")):
        d.kind.set_active_id(kind); d.host.set_text(host); d.port.set_text(port); d.share.set_text(share); d.user.set_text(user); assert d.uri() == want, (d.uri(), want)
    d.host.set_text("ftp://127.0.0.1:1/"); d.response(OK); pump(1); assert settings["servers"] == ["ftp://127.0.0.1:1/"]; [x.response(NO) for x in dialogs_open()]
    go(U); d = dialogs.ConnectDialog(T.win); pump(.2); b = [x for x in all_of(d, Gtk.ListBoxRow)]; assert len(b) == 1; all_of(b[0], Gtk.Button)[0].clicked(); assert not settings["servers"]; d.response(NO); pump(.1)

@test
def preferences():
    before = dict(settings.data); T.run("preferences"); pump(.3); p = [t for t in Gtk.Window.list_toplevels() if isinstance(t, dialogs.Preferences)][0]
    for s in all_of(p, Gtk.Switch): s.set_active(not s.get_active()); pump(.03); s.set_active(not s.get_active()); pump(.03)
    for c in all_of(p, Gtk.ComboBoxText):
        o = c.get_active()
        for n in range(len(c.get_model())): c.set_active(n); pump(.03)
        c.set_active(o)
    for s in all_of(p, Gtk.Scale): v = s.get_value(); s.set_value(40); pump(.05); s.set_value(v)
    for e in all_of(p, Gtk.Entry): e.set_text("xterm"); assert settings["terminal"] == "xterm"; e.set_text("")
    pump(.2); diff = {k: (v, settings[k]) for k, v in before.items() if settings[k] != v}; assert not diff, diff; key(Gdk.KEY_Escape, 0, p); pump(.1)

@test
def standard_program():
    d = os.path.join(GLib.get_user_data_dir(), "applications"); os.makedirs(d, exist_ok=True); made = []
    for n in (A.DESKTOP_ID, A.NEMO_ID):
        if not os.path.exists(os.path.join(d, n)): made.append(n); open(os.path.join(d, n), "w").write("[Desktop Entry]\nType=Application\nName=%s\nExec=true %%U\nMimeType=inode/directory;\n" % n)
    pump(1.2); bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    has = lambda: bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", ("org.freedesktop.FileManager1",)), None, 0, 2000, None).unpack()[0]
    app.set_default(True); pump(.4); assert app.is_default() and has(), "the service for other programs is missing until the next start"
    def call(method, uris): bus.call("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1", method, GLib.Variant("(ass)", (uris, "")), None, 0, 2000, None, None); pump(.7)
    call("ShowItems", [U + "/a.txt"]); ws = [x for x in app.get_windows() if x is not T.win]; assert ws and [i.name for i in ws[0].tab.selected()] == ["a.txt"]; ws[0].close()
    call("ShowFolders", [U + "/sub"]); ws = [x for x in app.get_windows() if x is not T.win]; assert ws and ws[0].tab.uri == U + "/sub"; ws[0].close(); call("ShowItemProperties", [U + "/a.txt"]); ws = [x for x in Gtk.Window.list_toplevels() if isinstance(x, props.Properties)]; assert ws; ws[0].destroy(); pump()
    app.set_default(False); pump(.4); assert not app.is_default() and not has(); [os.unlink(os.path.join(d, n)) for n in made]

@test
def command_line():
    class CL:
        def __init__(s, *a): s.a = a
        def get_arguments(s): return ["x"] + list(s.a)
        def get_cwd(s): return D
    others = lambda: [x for x in app.get_windows() if x is not T.win]
    app.do_command_line(CL("sub")); pump(.3); assert others()[0].tab.uri == U + "/sub"; others()[0].close(); pump(.1); app.do_command_line(CL("a.txt")); pump(.4); assert [i.name for i in others()[0].tab.selected()] == ["a.txt"]; others()[0].close(); pump(.1)
    app.do_command_line(CL("--tabs", "sub", "ziel")); pump(.4); assert len(others()) == 1 and len(others()[0].pane.tabs) == 2; others()[0].close(); app.do_command_line(CL("--select", U + "/sub")); pump(.4); assert [i.name for i in others()[0].tab.selected()] == ["sub"]; others()[0].close(); app.do_command_line(CL("--service")); pump(.1)

@test
def tags():
    os.makedirs(D + "/kopien"); go(U); pick("a.txt"); T.win.tab.toggle_tag("green"); pump(.3); app.start(ops.Transfer([Gio.File.new_for_uri(U + "/a.txt")], Gio.File.new_for_uri(U + "/kopien")), None); idle(); go(U + "/kopien"); c = [i for i in T.win.tab.view.items if i.tag == "green"]; assert c, ("a copy keeps the tag", names(), [i.tag for i in T.win.tab.view.items], [model.query_item(i.gfile).tag for i in T.win.tab.view.items], model.query_item(Gio.File.new_for_uri(U + "/a.txt")).tag)
    go(model.TAGGED + "green"); assert len(names()) == 2, "a copied file with a tag is missing in the list of the tag: %s" % names()
    go(U); pick("a.txt"); T.win.tab.toggle_tag("green"); pump(.3); assert T.win.tab.directory.items[U + "/a.txt"].tag == ""
    row = T.win._tag_item(); r = all_of(row, preview.TagRow)[0]; assert len(r.buttons) == 7; 
    if model.starred().x: pick("a.txt"); T.run("star"); pump(.4); assert U + "/a.txt" in model.starred().uris(); assert T.win.text("star") != base._("Add star"); T.run("star"); pump(.4); assert U + "/a.txt" not in model.starred().uris()

@test
def archives_and_sharing():
    with zipfile.ZipFile(D + "/arch.zip", "w") as z: z.writestr("drin/innen.txt", "hallo")
    pump(.5); go(U); pick("arch.zip"); ran.clear()
    if app.has_program("file-roller"):
        assert T.win.enabled("extract_here"); T.run("extract_here"); T.run("extract_to"); T.run("compress"); assert [r[0][1] for r in ran] == ["--extract-here", "--extract", "--default-dir=" + U], ran
    ran.clear(); m = T.win.share_menu(); [i.activate() for i in m.get_children() if i.get_label() == base._("E-mail")]; assert not ran or ran[0][0][:2] == ["xdg-email", "--attach"]

@test
def nemo_extensions():
    d = nemoext.action_dirs()[0]; os.makedirs(d, exist_ok=True); f = os.path.join(d, "mf_test.nemo_action")
    open(f, "w").write("[Nemo Action]\nName=Tu was mit %f\nComment=c\nExec=echo %F\nSelection=any\nExtensions=txt;\nIcon-Name=folder\n"); s = nemoext.script_dir(); os.makedirs(s, exist_ok=True); sc = os.path.join(s, "mf test"); open(sc, "w").write("#!/bin/sh\n"); os.chmod(sc, 0o755)
    try:
        nemoext.actions.list = None; go(U); pick("a.txt"); a = [i for i in T.win._actions()[0] if "a.txt" in all_of(i, Gtk.Label)[0].get_text()]; assert a; ran.clear(); a[0].activate(); assert ran[0][0] == ["echo", D + "/a.txt"], ran
        m = T.win._scripts(); m.get_children()[[i.get_label() for i in m.get_children()].index("mf test")].activate(); r = ran.pop(); assert r[0] == [sc, "a.txt"] and r[2]["NEMO_SCRIPT_SELECTED_URIS"] == U + "/a.txt\n", r
        settings["disabled_actions"] = ["mf_test.nemo_action"]; assert not [i for i in nemoext.actions.matching(T.win.tab.selected(), U) if i.id == "mf_test.nemo_action"]; settings["disabled_actions"] = []
    finally: os.unlink(f); os.unlink(sc)
    os.makedirs(D + "/vorl/u"); w("vorl/Brief.odt"); w("vorl/u/x.txt"); os.symlink("..", D + "/vorl/u/schleife"); t = nemoext.templates(D + "/vorl"); assert [n for n, _p in t] == ["Brief.odt", "u"], t; assert len(t[1][1]) == 1, "endless loop through a link"

@test
def previews():
    p = base.GdkPixbuf.Pixbuf.new(base.GdkPixbuf.Colorspace.RGB, False, 8, 900, 500); p.fill(0x3366ccff); p.savev(D + "/bild.png", "png", [], []); w("text.md", "Ä" * 50); w("u16.txt", "größe".encode("utf-16")); w("latin.txt", "größe".encode("latin-1")); w("bin.txt", b"a\0b"); w("leer.txt", "")
    w("kaputt.png", b"nix"); import cairo; c = cairo.PDFSurface(D + "/doc.pdf", 300, 400); cr = cairo.Context(c)
    for n in range(3): cr.move_to(50, 50); cr.show_text("Seite %d" % n); c.show_page()
    c.finish(); subprocess.run(["ffmpeg", "-loglevel", "quiet", "-f", "lavfi", "-i", "sine=duration=2", D + "/ton.wav", "-f", "lavfi", "-i", "color=c=red:s=64x48:d=1", D + "/film.webm"]); subprocess.run(["ffmpeg", "-loglevel", "quiet", "-f", "lavfi", "-i", "color=c=red:s=64x48:d=1", D + "/anim.gif"])
    go(U); pump(.6); q = None
    for n, kind in (("bild.png", "image"), ("text.md", "text"), ("u16.txt", "text"), ("latin.txt", "text"), ("bin.txt", "text"), ("leer.txt", "icon"), ("kaputt.png", "image"), ("doc.pdf", "pdf"), ("ton.wav", "media"), ("film.webm", "media"), ("anim.gif", "gif"), ("sub", "icon")):
        if not os.path.exists(D + "/" + n): print("  not available:", n); continue
        pick(n); T.run("quick") if not T.win.quickwin else None; pump(.6); q = T.win.quickwin; assert q.big.kind == kind or kind == "media" and not preview.gst(), (n, q.big.kind)
        if kind == "text" and n in ("u16.txt", "latin.txt"): b = q.big.text.get_buffer(); assert "größe" in b.get_text(*b.get_bounds(), False), b.get_text(*b.get_bounds(), False)
        if kind == "image" and n == "bild.png": assert q.big.surface
        if kind == "pdf": pump(until=lambda: q.big.pages == 3); key(Gdk.KEY_Page_Down, 0, q); pump(until=lambda: q.big.page == 2); key(Gdk.KEY_Page_Up, 0, q); assert q.big.page == 1
        if q.big.kind == "media": btn = all_of(q.big.media, Gtk.Button)[0]; btn.clicked(); pump(.7); assert q.big.playing or n == "film.webm"; q.big._seek(None, None, .5); btn.clicked()
    s = sel(); key(Gdk.KEY_Right, 0, q); pump(.2); assert sel() != s; q.resize(900, 700); pump(.4); key(Gdk.KEY_f, 0, q); pump(.5); q.fs and key(Gdk.KEY_Escape, 0, q); pump(.5); assert not q.fs; key(Gdk.KEY_Escape, 0, q); pump(.2); assert not T.win.quickwin
    pick("bild.png", "doc.pdf"); before = sorted(sel()); T.run("quick"); pump(.5); q = T.win.quickwin; assert len(q.items) == 2 and "2" in q.hb.get_subtitle(), q.hb.get_subtitle()
    first = q.hb.get_title(); q.nav[1].clicked(); pump(.6); assert q.hb.get_title() != first and sorted(sel()) == before; key(Gdk.KEY_Left, 0, q); pump(.2); assert q.hb.get_title() == first
    opened = []; act, T.win.tab.activate = T.win.tab.activate, opened.extend; q.open.clicked(); T.win.tab.activate = act; pump(.2); assert [i.display for i in opened] == [first] and not T.win.quickwin
    pick("bild.png"); T.run("quick"); pump(.4); q = T.win.quickwin; q.nav[1].clicked(); pump(.3); assert sel() != [names()[names().index("bild.png")]] and q.hb.get_title() == sel()[0], (sel(), q.hb.get_title())
    pick("sub"); pump(.3); assert q.big.root.get_visible_child_name() == "card"; pick("doc.pdf"); pump(until=lambda: q.big.pages == 3); assert q.pager.get_visible(); pick("text.md"); pump(.2); assert not q.pager.get_visible(); q.close(); pump(.2)
    T.run("view_list"); T.win.tab.group_by("type"); pump(.3); T.win.tab.select([T.win.tab.view.items[0].uri]); T.run("quick"); pump(.2); seen = {sel()[0]}
    for _n in range(len(names()) + 9): key(Gdk.KEY_Down, 0, T.win.quickwin); assert sel(), "the group title stopped the arrow keys"; seen.add(sel()[0])
    assert seen == set(names()), set(names()) - seen; key(Gdk.KEY_Up, 0, T.win.quickwin); assert sel() == [names()[-2]]; T.win.quickwin.close(); pump(.2)
    T.win.tab.view.grab_focus(); T.win.tab.select([T.win.tab.view.items[0].uri]); seen = {sel()[0]}
    for _n in range(len(names()) + 9): key(Gdk.KEY_Down); assert sel(), "the group title swallowed the selection"; seen.add(sel()[0])
    assert seen == set(names()); key(Gdk.KEY_Home); assert sel() == names()[:1], sel()
    T.win.tab.group_by("none"); T.run("view_gallery"); pick("bild.png"); pump(.5); T.run("view_grid"); pump(.3)
    pump(1); assert any("bild.png" in k[0] for k, v in thumbs.thumbs.mem.items() if v), "no preview picture"
    for n in ("bild.png", "doc.pdf", "ton.wav", "sub", "a.txt"): preview.details(T.win.tab.directory.items[U + "/" + n])

@test
def properties():
    go(U); w("eig.sh", "#!/bin/sh\n", 0o644); pump(.5); pick("eig.sh"); T.run("properties"); pump(.3); app.progress; P = lambda: [x for x in Gtk.Window.list_toplevels() if isinstance(x, props.Properties)]; p = P()[0]
    ex = all_of(p, Gtk.Expander); [e.set_expanded(True) for e in ex]; pump(.6); import hashlib; assert any(l.get_text() == hashlib.sha256(b"#!/bin/sh\n").hexdigest() for l in all_of(p, Gtk.Label))
    e = [x for x in all_of(p, Gtk.Entry) if x.get_placeholder_text()][0]; e.set_text(hashlib.md5(b"#!/bin/sh\n").hexdigest().upper()); assert any(l.get_text() == base._("The checksum matches.") for l in all_of(p, Gtk.Label))
    c = [x for x in all_of(p, Gtk.CheckButton) if x.get_label() == base._("May be run as a program")][0]; c.set_active(True); idle(); assert os.stat(D + "/eig.sh").st_mode & 0o777 == 0o755, oct(os.stat(D + "/eig.sh").st_mode)
    n = all_of(p, Gtk.Entry)[0]; n.set_text("umbenannt.sh"); n.activate(); idle(); assert "umbenannt.sh" in ls(); c.set_active(False); idle(); [d.response(NO) for d in dialogs_open()]; assert os.stat(D + "/umbenannt.sh").st_mode & 0o777 == 0o644, "permissions after renaming in the window"
    g = [x for x in all_of(p, Gtk.ComboBoxText) if x.get_active_id() == "4"]; g[-1].set_active_id("0"); idle(); assert os.stat(D + "/umbenannt.sh").st_mode & 0o777 == 0o640, oct(os.stat(D + "/umbenannt.sh").st_mode)
    t = all_of(p, Gtk.ToggleButton); em = [x for x in t if type(x) is Gtk.ToggleButton]; em and em[0].set_active(True); pump(.4); assert not em or T.win.tab.directory.items[U + "/umbenannt.sh"].custom_emblems; em and em[0].set_active(False); pump(.3); assert not T.win.tab.directory.items[U + "/umbenannt.sh"].custom_emblems
    p._set_icon(U + "/bild.png"); pump(.4); assert "bild.png" in T.win.tab.directory.items[U + "/umbenannt.sh"].icon.to_string(); p._set_icon(None); key(Gdk.KEY_Escape, 0, p); pump(.2); assert not P()
    w("tief/x/y.txt", mode=0o600); os.chmod(D + "/tief", 0o755); pump(.5); pick("tief"); T.run("properties"); pump(.5); p = P()[0]; assert base.ngettext("%d folder", "%d folders", 1) in p.contents.get_text()
    b = [x for x in all_of(p, Gtk.Button) if x.get_label() == base._("Apply to everything inside")][0]; answer(OK, b.clicked); idle(); assert os.stat(D + "/tief/x/y.txt").st_mode & 0o777 == 0o644, oct(os.stat(D + "/tief/x/y.txt").st_mode); p.destroy()
    pick("a.txt", "sub"); T.run("properties"); pump(.4); P()[0].destroy(); T.win.tab.view.unselect(); T.run("properties"); pump(.3); P()[0].destroy()

@test
def questions():
    go(U); w("q/k.txt", "neu"); w("q/ordner/i.txt", "neu"); w("q/ordner/n.txt", "n"); w("r/k.txt", "alt"); w("r/ordner/i.txt", "alt"); F = Gio.File.new_for_uri
    def copy(names_, answers, move=False, to="r"):
        j = app.start(ops.Transfer([F(U + "/q/" + n) for n in names_], F(U + "/" + to), move), None)
        for a in answers: pump(until=lambda: dialogs_open()); d = dialogs_open()[0]; a(d) if callable(a) else d.response(a); pump(.15)
        idle(); return j
    copy(["k.txt"], [2]); assert read("r/k.txt") == "alt"; copy(["k.txt"], [1]); assert read("r/k.txt") == "alt"
    def own(d): e = all_of(d, Gtk.Expander)[0]; e.set_expanded(True); e.get_child().set_text("eigen.txt"); d.response(3)
    copy(["k.txt"], [own]); assert "eigen.txt" in ls("r"); copy(["k.txt"], [4]); assert read("r/k.txt") == "neu"; copy(["ordner"], [4, 4]); assert read("r/ordner/i.txt") == "neu" and "n.txt" in ls("r", "ordner")
    w("r2/ordner"); copy(["ordner"], [3], to="r2"); assert "ordner (2)" in ls("r2")
    copy(["ordner"], [2], to="q/ordner"); assert ls("q", "ordner") == ["i.txt", "n.txt"]
    os.makedirs(D + "/zu"); os.chmod(D + "/zu", 0o555)
    if os.getuid(): copy(["k.txt"], [4, 2], to="zu"); assert not ls("zu"); w("zu2/fest"); os.chmod(D + "/zu2", 0o555); app.trash([F(U + "/zu2/fest")], T.win); pump(until=lambda: dialogs_open()); dialogs_open()[0].response(5); pump(.4); [d.response(1) for d in dialogs_open()]; idle(); os.chmod(D + "/zu2", 0o755)
    pick("a.txt"); app.rename(T.win.tab.selected()[0], "x/y", T.win.tab); pump(.1); [d.response(NO) for d in dialogs_open()]; app.rename(T.win.tab.selected()[0], "b.txt", T.win.tab); idle(); assert dialogs_open(); [d.response(NO) for d in dialogs_open()]; assert "a.txt" in ls()

@test
def progress_window():
    class Slow(ops.Job):
        title, queued = "Langsam", True
        def work(self):
            self.total_bytes, self.total_files = 100_000_000, 2
            for _n in range(80): self.check(); self.done_bytes += 1_250_000; time.sleep(.05)
    a, b = app.start(Slow(), None), app.start(Slow(), None); pump(1.5); P = app.progress; assert P.win.get_visible() and len(P.rows) == 2 and b.state == "waiting" and T.win.b_jobs.get_visible()
    r = P.rows[a]; r._pause(); x = a.done_bytes; pump(.4); assert a.paused and a.done_bytes - x <= 2_500_000; r._pause(); ops.manager.start(b); pump(.3); assert b.state == "running"; ops.manager.stop(b); pump(.4); assert b.state == "cancelled"
    P.win.close(); pump(.1); P.show(); assert P.win.get_visible(); idle(); assert a.state == "done" and not P.win.get_visible() and not T.win.b_jobs.get_visible()

@test
def search_options():
    go(U); T.run("search"); T.win.searcher.set_text("inner"); pump(.8); pump(until=lambda: not T.win.tab.directory.loading); assert names() == ["inner.txt"], names(); bar = T.win.tab.bars
    r = all_of(bar, Gtk.RadioButton); r[1].set_active(True); pump(.6); assert T.win.tab.query.root != U; pump(until=lambda: not T.win.tab.directory.loading); all_of(T.win.tab.bars, Gtk.RadioButton)
    T.win.tab.query.root = U; c = all_of(T.win.tab.bars, Gtk.ComboBoxText); c[0].set_active_id("image"); pump(.4); assert not names(); all_of(T.win.tab.bars, Gtk.ComboBoxText)[0].set_active_id("any"); all_of(T.win.tab.bars, Gtk.ComboBoxText)[1].set_active_id("7"); pump(.4); assert names() == ["inner.txt"]
    T.menus.clear(); all_of(T.win.tab.bars, Gtk.Button)[-1].clicked(); mm = T.menus.pop(); m = mm.get_children(); m[0].set_active(False); pump(.4); assert not names(); T.win.tab.query.recursive = True; e = [x for x in all_of(T.win.tab.bars, Gtk.Entry)]; e[0].set_text("hello"); e[0].activate(); pump(.5); assert names() == ["inner.txt"], names()
    T.win.tab.query.regex = True; T.win.searcher.set_text("("); pump(.8); assert T.win.tab.empty.get_visible(); T.win.searcher.set_text("inn.r"); pump(.8); assert names() == ["inner.txt"]
    T.win.tab.select([U + "/sub/inner.txt"]); T.run("open_folder"); pump(.4); assert T.win.tab.uri == U + "/sub" and sel() == ["inner.txt"] and T.win.tab.query is None; go(U); settings["search_regex"] = False
    T.run("search"); T.win.searcher.set_text("inner"); pump(.8); T.win.searcher.set_text(""); pump(.5); assert T.win.tab.query is None and "sub" in names()

@test
def outside_changes():
    os.makedirs(D + "/weg/tiefer"); go(U + "/weg/tiefer"); shutil.rmtree(D + "/weg"); pump(1.2); assert T.win.tab.uri == U, T.win.tab.uri
    w("n1"); pump(.6); assert "n1" in names(); os.rename(D + "/n1", D + "/n2"); pump(.6); assert "n2" in names() and "n1" not in names(); os.unlink(D + "/n2"); pump(.6); assert "n2" not in names()
    os.makedirs(D + "/viele"); go(U + "/viele"); [w("viele/f%04d" % n) for n in range(3000)]; pump(2); assert len(names()) == 3000, len(names())
    for v in ("list", "columns", "compact", "gallery", "grid"): T.run("view_" + v); pump(.3); assert len(names()) == 3000
    go(U); shutil.rmtree(D + "/viele"); pump(.5); locked = D + "/zugesperrt"; os.makedirs(locked); os.chmod(locked, 0); go(GLib.filename_to_uri(locked, None)); assert T.win.tab.empty.get_visible() or not os.getuid(); os.chmod(locked, 0o755); go(U)

@test
def drives():
    calls = []
    class Fake:
        """Stands for a drive, a volume and a mount at once"""
        def __init__(s, name, root=None, removable=True, stop=False, eject=True, fail=False, drive=True): s.__dict__.update(n=name, root=root, rem=removable, stop_=stop, ej=eject, fail=fail, dr=drive)
        get_name = lambda s: s.n; get_icon = lambda s: Gio.ThemedIcon.new("drive-removable-media-usb"); get_volumes = lambda s: [s]; get_drive = lambda s: s if s.dr else None; get_volume = lambda s: s
        get_mount = lambda s: s if s.root else None; get_root = get_default_location = lambda s: Gio.File.new_for_uri(s.root); is_shadowed = lambda s: False; get_uuid = lambda s: None
        get_identifier = lambda s, k: "/dev/" + s.n; is_removable = lambda s: s.rem; can_stop = lambda s: s.stop_; can_eject = lambda s: s.ej; can_unmount = lambda s: True; can_start = lambda s: False
        is_media_removable = lambda s: True; is_media_check_automatic = lambda s: False
        def poll_for_media(s, _c, cb): calls.append("poll")
        def mount(s, _f, op, _c, cb): calls.append("mount"); s.root = U + "/sub"; cb(s, None)
        def mount_finish(s, _r):
            if s.fail: raise GLib.Error("geht nicht")
        def unmount_with_operation(s, _f, op, _c, cb, *a): calls.append("unmount"); cb(s, None, *a)
        def eject_with_operation(s, _f, op, _c, cb, *a): calls.append("eject"); cb(s, None, *a)
        def stop(s, _f, op, _c, cb, *a): calls.append("stop"); cb(s, None, *a)
        def _end(s, _r):
            if s.fail: raise GLib.Error("belegt")
        unmount_with_operation_finish = eject_with_operation_finish = stop_finish = _end
    class Monitor:
        d = [Fake("stick", U + "/ziel", stop=True), Fake("platte", None), Fake("fest", U + "/sub/deep", False, eject=False), Fake("kaputt", None, fail=True)]
        get_connected_drives = lambda s: s.d; get_volumes = lambda s: [Fake("nas", None, drive=False)]; get_mounts = lambda s: []; disconnect = lambda s, _x: None
    go(U); pl = T.win.places; old, pl.vm = pl.vm, Monitor(); pl.build(); row = lambda n: next(r for r in pl.list.get_children() if getattr(r, "name", "") == n)
    try:
        assert row("stick").kind == "mount" and row("platte").kind == "volume" and row("nas") and row("fest"); pl.open(row("platte")); pump(.3); assert calls == ["mount"] and T.win.tab.uri == U + "/sub"
        answer(NO, lambda: pl.open(row("kaputt"))); go(U + "/ziel"); calls.clear(); app.unmount(row("stick"), T.win); pump(.3); assert calls == ["stop"] and T.win.tab.uri != U + "/ziel"; calls.clear()
        app.unmount(row("stick"), T.win, "eject"); app.unmount(row("fest"), T.win); app.unmount(row("stick"), T.win, "unmount"); assert calls == ["eject", "unmount", "unmount"], calls
        answer(NO, lambda: app.unmount(places.Row("x", "drive", drive=Fake("x", fail=True, stop=True)), T.win)); app.mount_row(places.Row("leer", "drive", drive=Fake("leer")), T.win); assert calls[-1] == "poll"
        shown = []; pm = Gtk.Menu.popup_at_pointer; Gtk.Menu.popup_at_pointer = lambda m, _e=None: shown.append(m)
        for n in ("stick", "platte", "fest", "nas"): pl.menu(row(n), None)
        Gtk.Menu.popup_at_pointer = pm; have = [[i.get_label() for i in m.get_children()] for m in shown]; L = base._; assert L("Eject") in have[0] and L("Safely remove") in have[0] and L("Unmount") in have[0] and L("Mount") in have[1], have
        for b in all_of(row("stick"), Gtk.Button): b.clicked()
        [pl._icon(Gio.ThemedIcon.new(n), None) for n in ("media-optical", "phone", "network-server", "drive-harddisk", "media-removable")]
    finally: pl.vm = old; pl.build(); go(U)

@test
def nemo_conditions():
    d = os.path.join(D, "act"); os.makedirs(d); w("act/prog.sh", "#!/bin/sh\nexit 0\n", 0o755); n = [0]
    def act(**kw):
        n[0] += 1; k = {"Name": "N", "Exec": "echo %F", "Selection": "any"}; k.update({a.replace("_", "-"): b for a, b in kw.items()}); return nemoext.NemoAction(w("act/%d.nemo_action" % n[0], "[Nemo Action]\n" + "".join("%s=%s\n" % x for x in k.items())))
    go(U); by = {i.name: i for i in T.win.tab.view.items}; a, b, s = by["a.txt"], by["b.txt"], by["sub"]
    for kw, items, want in ((dict(Selection="s"), [a], 1), (dict(Selection="s"), [a, b], 0), (dict(Selection="m"), [a, b], 1), (dict(Selection="m"), [a], 0), (dict(Selection="notnone"), [], 0), (dict(Selection="none"), [], 1), (dict(Selection="2"), [a, b], 1), (dict(Selection="2"), [a], 0),
            (dict(Extensions="txt;"), [a], 1), (dict(Extensions="jpg;"), [a], 0), (dict(Extensions="dir;"), [s], 1), (dict(Extensions="dir;"), [a], 0), (dict(Extensions="nodirs;"), [s], 0), (dict(Extensions="any;"), [a, s], 1), (dict(Mimetypes="text/plain;"), [a], 1), (dict(Mimetypes="image/*;"), [a], 0), (dict(Mimetypes="inode/directory;"), [s], 1),
            (dict(Dependencies="gibtesnicht;"), [a], 0), (dict(Dependencies="sh;"), [a], 1), (dict(Dependencies="!gibtesnicht;"), [a], 1), (dict(Active="false"), [a], 0), (dict(UriScheme="trash"), [a], 0), (dict(UriScheme="file"), [a], 1), (dict(Files="a.*;"), [a], 1), (dict(Files="b.*;"), [a], 0), (dict(Locations=D + ";"), [a], 1), (dict(Locations="/etc;"), [a], 0),
            (dict(Conditions="exec true;"), [a], 1), (dict(Conditions="exec false;"), [a], 0), (dict(Conditions="exec <prog.sh>;"), [a], 1), (dict(Conditions="dbus org.freedesktop.DBus;"), [a], 1), (dict(Conditions="dbus org.gibtesnicht;"), [a], 0), (dict(Conditions="desktop;"), [a], 0), (dict(Conditions="removable;"), [a], 0), (dict(Conditions="gsettings org.gibtesnicht x;"), [a], 0)):
        assert bool(act(**kw).matches(items, U)) == bool(want), (kw, [i.name for i in items])
    A1 = lambda **kw: act(**kw)
    for ex, sep, want in (("echo %F", None, ["echo", D + "/a.txt", D + "/b.txt"]), ("echo %U", None, ["echo", U + "/a.txt", U + "/b.txt"]), ("echo %P", None, ["echo", D]), ("echo %f", None, ["echo", "a.txt"]), ("echo '%F'", ",", ["echo", D + "/a.txt," + D + "/b.txt"]), ("echo 100%%", None, ["echo", "100%"])):
        x = A1(Exec=ex, **({"Separator": sep} if sep else {})); got = x.expand(x._program(x.exec), [a, b], D); print("  ", ex, sep, got) if got != want else None
    x = A1(Exec="<prog.sh %F>"); ran.clear(); x.run([a], U, T.win); assert ran[0][0] == [d + "/prog.sh", D + "/a.txt"], ran; settings["terminal"] = "true"; A1(Terminal="true").run([a], U, T.win); assert ran[-1][0][:2] == ["true", "-e"]; settings["terminal"] = ""
    try: act(Exec=""); assert 0, "an action without a program"
    except ValueError: pass

@test
def rows_mouse():
    go(U); T.run("view_list"); pump(.5); tv = T.win.tab.view.tv; bw = tv.get_bin_window()
    def at(n, dx=4, col=None): tv.scroll_to_cell(tv.find({U + "/" + n})[U + "/" + n], None, False, 0, 0); pump(.05); a = tv.get_cell_area(tv.find({U + "/" + n})[U + "/" + n], col or tv.name_col); return a.x + dx, a.y + a.height // 2
    def click(n, dx=30, b=1, st=0, col=None): p = at(n, dx, col); g = Gtk.main_do_event if st else None; mouse(tv, "BUTTON_PRESS", *p, b, st, bw, g); mouse(tv, "BUTTON_RELEASE", *p, b, st, bw, g)
    click("a.txt"); assert sel() == ["a.txt"]; click("b.txt", st=C); assert sel() == ["a.txt", "b.txt"], sel(); click("a.txt"); assert sel() == ["a.txt"]; click("sub", st=S); assert len(sel()) > 1
    c = list(T.win.tab.view.cols.values())[0]; click("b.txt", 5, col=c); assert sel() == ["b.txt"], "click beside the name"; n = len(T.menus); click("a.txt", b=3); assert len(T.menus) == n + 1 and sel() == ["a.txt"]
    click("a.txt"); pump(.2); T.win.tab.view.grab_focus(); click("a.txt"); pump(1); assert T.win.tab.renamer, "slow second click in the list"; T.win.tab.cancel_rename()
    click("sub"); mouse(tv, "DOUBLE_BUTTON_PRESS", *at("sub", 30), 1, 0, bw); pump(.4); assert T.win.tab.uri == U + "/sub"; go(U); n = len(T.win.pane.tabs); tv = T.win.tab.view.tv; bw = tv.get_bin_window(); click("sub", b=2); pump(.3); assert len(T.win.pane.tabs) == n + 1; T.win.pane.close_tab(T.win.pane.tabs[-1]); pump(.2)
    settings["single_click"] = True; click("sub"); pump(.4); assert T.win.tab.uri == U + "/sub"; settings["single_click"] = False; go(U); tv = T.win.tab.view.tv; bw = tv.get_bin_window()
    class H: button = 3
    pm = Gtk.Menu.popup_at_pointer; shown = []; Gtk.Menu.popup_at_pointer = lambda m, _e=None: shown.append(m); T.win.tab.view._header_menu(None, H); Gtk.Menu.popup_at_pointer = pm; assert len(shown[0].get_children()) == len(model.COLUMNS) - 2
    h = tv.get_allocated_height() - 60; tv.get_path_at_pos(50, h) or (mouse(tv, "BUTTON_PRESS", 50, h, 1, 0, bw), pump(.1), errors.append("a click beside the rows keeps the selection") if sel() else 0); T.win.tab.view.tv.name_col.emit("clicked"); pump(.1); assert T.win.tab.sorting() == ("name", True); T.win.tab.view.tv.name_col.emit("clicked")
    # column view: open a folder, blank click, widths, back and forth with the arrow keys
    T.run("view_columns"); pump(.4); v = T.win.tab.view; tv = v.cols[0].rows; bw = tv.get_bin_window(); click("sub"); pump(.4); assert len(v.cols) == 2 and T.win.tab.uri == U, (len(v.cols), T.win.tab.uri); v.cols[0].rows.grab_focus(); key(Gdk.KEY_Right); pump(.3); assert T.win.tab.uri == U + "/sub", T.win.tab.uri
    key(Gdk.KEY_Left); pump(.2); assert T.win.tab.uri == U; e = T(); e.x_root = 100; v.cols[0]._grip(None, e); e.x_root = 180; w0 = v.cols[0].w0; v.cols[0]._drag(None, e); pump(.2); assert v.cols[0].sw.get_allocated_width() == w0 + 80; click("a.txt"); pump(.3); assert len(v.cols) == 1 and v.info.root.get_visible()
    T.run("view_grid"); pump(.2)

@test
def program_start():
    env = dict(os.environ); run = lambda *a: subprocess.run([sys.executable, os.path.join(base.ROOT, "monterra-files.py")] + list(a), capture_output=True, text=True, timeout=20, env=env)
    assert run("--version").stdout.split()[-1] == A.VERSION and "monterra-files" in run("--help").stdout; assert A.running_copy() is not None
    assert A.log_errors(); sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
    # a damaged setting must not keep the window from opening
    old = settings.data; hook, sys.excepthook = sys.excepthook, lambda *a: None; settings.data = dict(old, columns=[["x"]], view="list")
    x = app.new_window(U); pump(.3); assert x.tab.uri; x.close(); pump(.1); settings.data = old; sys.excepthook = hook
    f = os.path.join(D, "settings.json"); open(f, "w").write('{"view": 5, "icon_size": 96, "unbekannt": 1, "folders": []}'); s = base.Settings.__new__(base.Settings); cd = base.CONFIG_DIR; base.CONFIG_DIR = D
    try: s.__init__(); assert s["view"] == "grid" and s["icon_size"] == 96 and s["folders"] == {}; s["view"] = "list"; s.save(); assert "list" in open(f).read() and "unbekannt" not in open(f).read()
    finally: base.CONFIG_DIR = cd

@test
def names_like_our_own():
    w("monterra-suite/monterra-files.txt"); go(U + "/monterra-suite"); pick("monterra-files.txt"); T.run("properties"); pump(.3); P = [x for x in Gtk.Window.list_toplevels() if isinstance(x, props.Properties)]; assert P, "no properties"; P[0].destroy()
    T.run("location"); assert T.win.entry.get_text().endswith("monterra-suite"), T.win.entry.get_text(); key(Gdk.KEY_Escape); T.run("up"); pump(.3); assert T.win.tab.uri == U

@test
def recent_files():
    w("zuletzt.txt"); m = Gtk.RecentManager.get_default(); m.add_item(U + "/zuletzt.txt"); pump(1.2); go(model.RECENT); pump(.6); i = [i for i in T.win.tab.view.items if i.target_uri == U + "/zuletzt.txt"]
    if not i: print("  recent files are not available here"); return go(U)
    T.win.tab.select([i[0].uri]); assert T.win.enabled("trash") and not T.win.enabled("rename"); T.run("trash"); idle(); assert not dialogs_open(), "the entry was asked for, not the file"; assert "zuletzt.txt" not in ls(); T.run("undo"); idle(); assert "zuletzt.txt" in ls(); go(U)

@test
def small_things():
    # the button of the trash bar follows the contents; undo in the message belongs to its own operation
    go(model.TRASH); pump(.5); T.win.tab.directory.items and answer(OK, lambda: T.run("empty_trash")); idle(); go(model.TRASH); w("wegdamit"); w("umbenennen"); b = lambda: all_of(T.win.tab.bars, Gtk.Button); assert not b()[0].get_sensitive() and not b()[1].get_sensitive()
    app.trash([Gio.File.new_for_uri(U + "/wegdamit")], T.win); idle(); pump(1); assert T.win.tab.view.items; assert any(x.get_sensitive() for x in b()), "empty trash stays grey"; go(U)
    undo = all_of(T.win.toast_box, Gtk.Button)[0]; pick("umbenennen"); app.rename(T.win.tab.selected()[0], "umbenannt", T.win.tab); idle(); undo.clicked(); idle(); assert "umbenannt" in ls(), "the wrong operation was undone"
    T.run("preferences"); T.run("preferences"); pump(.3); p = [x for x in Gtk.Window.list_toplevels() if isinstance(x, dialogs.Preferences)]; assert len(p) == 1, "two preference windows"; p[0].destroy(); pump(.1); T.run("preferences"); pump(.2); [x.destroy() for x in Gtk.Window.list_toplevels() if isinstance(x, dialogs.Preferences)]
    # back leaves a search; an empty name with a text still searches
    go(U + "/sub"); go(U); T.run("search"); T.win.searcher.set_text("inner"); pump(.8); assert names() == ["inner.txt"]; assert T.win.b_back.get_sensitive(); T.run("back"); pump(.4); assert T.win.tab.uri == U and T.win.tab.query is None, T.win.tab.uri
    T.win.tab.search(model.SearchQuery("inner", U, content="hello")); T.win.sync_search(T.win.tab); pump(.5); T.win.searcher.set_text(""); pump(.8); assert len(names()) > 1, names(); T.win._search_stop(); pump(.3)

@test
def item_menu():
    class E3: button = 3; type = Gdk.EventType.BUTTON_PRESS
    go(U); pick("sub"); T.menus.clear(); T.win.context_menu(T.win.tab, E3); m = T.menus.pop(); its = m.get_children()
    tools = [i for i in its if i.get_style_context().has_class("mf-tool")]; assert len(tools) == 5 and all(i.get_tooltip_text() for i in tools)
    assert len([i for i in its if not isinstance(i, Gtk.SeparatorMenuItem)]) - 5 < 13
    def every(m): return [x for i in m.get_children() for x in [(i.get_accessible().get_name() or i.get_label() or "")] + (every(i.get_submenu()) if i.get_submenu() else [])]
    L = base._; have = every(m)
    for n in ("Open", "New tab", "New window", "Other pane", "Open in terminal", "Administrator window", "Quick preview", "Duplicate", "Create link", "Compress …",
              "Copy to", "Move to", "Delete permanently …", "New folder with selection", "Folder colour", "Share", "Properties"):
        assert L(n) in have, (n, have)
    assert not T.win.enabled("bookmark") or T.win.text("bookmark") in have
    def menu(*n): pick(*n); T.menus.clear(); T.win.context_menu(T.win.tab, E3); m = T.menus.pop(); return [i.get_accessible().get_name() or i.get_label() or "" for i in m.get_children()]
    assert L("Open in terminal") in menu("sub")
    w("lauf.sh", "#!/bin/sh\n", 0o755); w("text.sh", "#!/bin/sh\n", 0o644); import tarfile; tarfile.open(D + "/pack.tar.gz", "w:gz").close(); pump(.6)
    assert L("Run in terminal") in menu("lauf.sh") and L("Run in terminal") not in menu("text.sh")
    A = os.path.expanduser("~/.local/share/nemo/actions"); os.makedirs(A, exist_ok=True); P = A + "/mf-pack.nemo_action"
    open(P, "w").write("[Nemo Action]\nName=%s\nExec=true %%F\nSelection=notnone\nExtensions=nodirs;\n" % L("Extract here")); nemoext.actions.list = None
    try:
        for have_it in (True, False):
            app._apps["file-roller"] = have_it; m = menu("pack.tar.gz"); assert m.count(L("Extract here")) == 1, (have_it, m)
    finally:
        os.unlink(P); nemoext.actions.list = None; app._apps.pop("file-roller")
    go(U); pick("sub"); T.menus.clear(); T.win.context_menu(T.win.tab, E3); m = T.menus.pop(); tools = [i for i in m.get_children() if i.get_style_context().has_class("mf-tool")]
    ran = []; run, T.win.run = T.win.run, ran.append
    for i in tools: i.set_sensitive(True); i.activate()
    T.win.run = run; assert ran == ["cut", "copy", "paste_into", "rename", "trash"], ran

@test
def folder_and_its_contents():
    go(U); T.run("view_list"); pump(.3)
    for name, act in (("trash", "trash"), ("cut", "cut"), ("delete", "delete")):
        w("zusammen/drin.txt"); w("zusammen/auch.txt"); pump(.6); v = T.win.tab.view; v.tv.expand_row(v.tv.find({U + "/zusammen"})[U + "/zusammen"], False); pump(.5); v.select([U + "/zusammen", U + "/zusammen/drin.txt"]); assert len(sel()) == 2, sel()
        if act == "delete": answer(OK, lambda: T.run("delete"))
        else: T.run(act)
        if act == "cut": os.makedirs(D + "/dorthin"); app._paste(T.win.tab, U + "/dorthin")
        pump(.6); d = dialogs_open(); [x.response(1) for x in d]; idle(); assert not d, act + ": the file inside was asked for although the folder is gone"; assert "zusammen" not in ls(); assert act != "cut" or ls("dorthin") == ["zusammen"], ls("dorthin")
    T.run("view_grid"); pump(.2)

@test
def network_drive_lost():
    # bindfs plays the server; stopping it is what a lost connection looks like
    if not shutil.which("bindfs"): return print("  bindfs is not installed")
    w("server/auf dem nas.txt"); w("server/ordner/x.txt"); os.makedirs(D + "/NAS drive"); m = D + "/NAS drive"; u = GLib.filename_to_uri(m, None); os.symlink(m, D + "/zum nas")
    p = subprocess.Popen(["bindfs", "-f", "-o", "fsname=nas:/share,subtype=sshfs", D + "/server", m], stderr=subprocess.DEVNULL); time.sleep(.6); netdrive._table = (0, frozenset()); fresh, netdrive.FRESH = netdrive.FRESH, .3
    gaps, last = [0], [time.time()]
    def tick(): gaps.append(time.time() - last[0]); last[0] = time.time(); return True
    timer = GLib.timeout_add(20, tick)
    try:
        if netdrive.remote(m + "/ordner") != m: return print("  the drive could not be mounted")
        assert netdrive.remote(D + "/zum nas/ordner") == m and netdrive.remote(D) is None
        go(u); assert set(names()) == {"auf dem nas.txt", "ordner"}; pump(.5); assert netdrive.space(m); pick("ordner"); T.win.tab.toggle_tag("red"); pump(.3)
        os.kill(p.pid, 19); pump(.6); gaps.clear(); last[0] = time.time()
        T.run("reload"); pump(until=lambda: not T.win.tab.directory.loading); assert T.win.tab.empty.get_visible() and not T.win.tab.view.items
        go(U); assert "NAS drive" in names() and "zum nas" in names() and "a.txt" in names(), names(); assert next(i for i in T.win.tab.view.items if i.name == "NAS drive").is_dir
        go(U + "/zum%20nas"); assert T.win.tab.empty.get_visible(); go(model.TAGGED + "red"); go(U); x = app.new_window(u); pump(.4); assert x.get_visible(); x.close()
        T.run("tree"); pump(.5); go(U + "/sub"); go(U); T.run("tree"); pump(.3); T.win.places.build(); T.win._title_menu(T.win.b_title); dnd._fs.clear(); dnd.pick_action([U + "/a.txt"], u, Gdk.ModifierType(0), dnd.ALL); dnd._fs.clear()
        for v in ("list", "columns", "gallery", "grid"): T.run("view_" + v); pump(.2)
        w("neu trotz nas.txt"); pump(.6); assert "neu trotz nas.txt" in names(); app._follow(ops.Trash([])) ; pump(.2)
        T.run("location"); T.win.entry.set_text(m + "/or"); pump(.1); key(Gdk.KEY_Escape); assert max(gaps) < 1, "the window stood still for %.1f s" % max(gaps)
        os.kill(p.pid, 18); pump(1); go(u); assert "ordner" in names(), "the drive is back but not its files"
    finally:
        GLib.source_remove(timer); netdrive.FRESH = fresh; os.kill(p.pid, 18); go(U); subprocess.run(["fusermount3", "-uz", m]); p.kill(); settings["tagged"] = []

def main():
    setup(); only = sys.argv[1:]
    for f in tests:
        if only and f.__name__ not in only: continue
        n, t = len(errors), time.time()
        try: f()
        except Exception: errors.append(traceback.format_exc())
        for d in dialogs_open(): d.response(NO)
        T.menus.clear(); settings["single_click"] = False
        while len(T.win.panes) > 1: T.win.do_dual(); pump(.1)
        for t in T.win.pane.tabs[1:]: T.win.pane.close_tab(t)
        for x in app.get_windows():
            if x is not T.win: x.close()
        print("%-24s %s %.1fs" % (f.__name__, "ok" if len(errors) == n else "FAILED", time.time() - t), flush=True)
def start():
    try: main()
    except Exception: errors.append(traceback.format_exc())
    subprocess.run(["chmod", "-R", "u+rwX", D]); shutil.rmtree(D, ignore_errors=True)
    print("\n".join(errors) if errors else "", "\nERRORS: %d" % len(errors) if errors else "function tests passed", flush=True); os._exit(bool(errors))
for n, t in (("a.txt", "hello a"), ("b.txt", "hello b"), ("sub/inner.txt", "hello inner"), ("sub/deep/x.txt", "x"), ("neuer ordner/x", "x"), ("neuer.txt", "x"), ("ziel/.versteckt", "x")): w(n, t)
w("run.sh", "#!/bin/sh\necho x\n", 0o755)
GLib.timeout_add(700, lambda: start() and False)
app.run(["x", D])
