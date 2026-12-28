# Drives the real window through all views, menus and functions – needs a Wayland session and a
# session bus: dbus-run-session -- python3 tests/test_ui.py
import os, shutil, sys, tempfile, time, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from monterra_files import app as A, model, nemoext, ops, base
from monterra_files.base import Gdk, GLib, Gtk, settings
settings.save = lambda: False
settings.data = dict(base.DEFAULTS, folders={}, tagged=[], servers=[], column_widths={})
errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
D = tempfile.mkdtemp(dir=os.path.expanduser("~"), prefix="ui-")
U = GLib.filename_to_uri(D, None)
def w(p, t="x"):
    p = os.path.join(D, p); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(t)
for n in ("a.txt", "b 2.txt", "b 10.txt", "ä &<b>.txt", "sub/inner.txt", "sub/deep/x.txt", ".hid", "script.sh"): w(n, "hello %s" % n)
os.chmod(D + "/script.sh", 0o755); os.symlink("/nowhere", D + "/broken"); os.symlink("sub", D + "/lnk"); os.mkfifo(D + "/pipe")
open(os.path.join(D, os.fsdecode(b"bad\xff.txt")), "w").write("1")
ls = lambda *p: sorted(os.listdir(os.path.join(D, *p)))
GLib.set_prgname("monterra-files")             # the same name as the installed program
app = A.App()
def pump(s=.25, until=None):
    c, t = GLib.MainContext.default(), time.time()
    while time.time() - t < (s if until is None else 8):
        if until and until(): return pump(.12)
        if not c.iteration(False): time.sleep(.004)
    assert until is None, "timeout"
def popup(m, *_a):
    m.show_all(); titles.append([(i.get_label() or "") for i in m.get_children()])
    def walk(x):
        for i in x.get_children():
            if isinstance(i, Gtk.MenuItem) and i.get_submenu(): walk(i.get_submenu())
    walk(m)
titles = []
def main():
    win = app.get_windows()[0]; win._pop = lambda _w, m, ev=None: popup(m)
    run = win.run
    def items(): return [i.name for i in win.tab.view.items]
    def go(u): win.tab.browse(u); pump(until=lambda: not win.tab.directory.loading)
    def idle(): pump(until=lambda: not ops.manager.jobs)
    def pick(*n): win.tab.select([win.tab.directory.gfile.get_child(x).get_uri() for x in n]); pump(.05)
    go(U)
    assert items()[:2] == ["lnk", "sub"] and items().index("b 2.txt") < items().index("b 10.txt"), items()
    assert ".hid" not in items(); run("hidden"); pump(); assert ".hid" in items(); run("hidden"); pump()
    print("list ok", len(items()))
    class Ev: button = 3; type = Gdk.EventType.BUTTON_PRESS
    for v in ("grid", "list", "compact", "columns", "gallery"):
        run("view_" + v); pump()
        for sel in ((), ("a.txt",), ("sub",), ("a.txt", "sub"), ("broken",), ("pipe",)):
            pick(*sel); assert len(win.tab.selected()) == len(sel) or v == "gallery", (v, sel, win.tab.selected())
            win.context_menu(win.tab, Ev)
        run("select_all"); pump(); assert len(win.tab.selected()) == len(items()), v
        run("invert"); pump(); run("zoom_in"); run("zoom_out"); run("zoom_reset"); pump(.1)
        for g in ("type", "mtime", "size", "name", "tags", "none"): win.tab.group_by(g); pump(.05)
        for s, _n in model.SORTS: win.tab.sort_by(s); pump(.02)
        win.tab.sort_by("name", False); pick("a.txt"); run("rename"); pump()
        assert win.tab.renamer, v; win.tab.renamer.set_text("neu %s.txt" % v); win.tab.renamer.activate(); idle(); pump(.4)
        assert "neu %s.txt" % v in ls(), v; assert [i.name for i in win.tab.selected()] == ["neu %s.txt" % v], (v, [i.name for i in win.tab.selected()])
        run("undo"); idle(); pump(.4); assert "a.txt" in ls() and "a.txt" in items(), v
        run("new_folder"); idle(); pump(.5); assert win.tab.renamer, v; win.tab.cancel_rename(); run("undo"); idle(); pump(.3)
        print("view ok", v)
    for m in (win.main_menu, win.sort_menu, win.view_popup, win.tags_menu, win.share_menu): popup(m())
    for n in win.SPEC: popup(win._fill(Gtk.Menu(), win._spec(n)))
    # sorting inside unfolded folders
    run("view_list"); pump(); v = win.tab.view; v.tv.expand_row(v.tv.find({U + "/sub"})[U + "/sub"], False); pump(.4)
    v.tv.select_uris({U + "/sub/inner.txt"}); assert [i.name for i in v.selected()] == ["inner.txt"]
    v.tv.select_uris({U + "/sub"}); v.tv.collapse_row(v.tv.find({U + "/sub"})[U + "/sub"]); pump()
    # clipboard
    run("view_grid"); pump(); pick("a.txt"); run("copy"); go(U + "/sub"); run("paste"); idle(); pump(.3); assert "a.txt" in ls("sub"), ls("sub")
    go(U); pick("b 2.txt"); run("cut"); assert app.cut_uris; go(U + "/sub"); run("paste"); idle(); assert "b 2.txt" in ls("sub") and "b 2.txt" not in ls()
    run("undo"); idle(); assert "b 2.txt" in ls(); go(U)
    pick("a.txt"); run("duplicate"); idle(); pump(.3); assert len([x for x in ls() if x.startswith("a ")]) == 1; run("undo"); idle()
    pick("a.txt", "b 2.txt"); run("group_folder"); idle(); pump(.6); assert win.tab.renamer; win.tab.cancel_rename()
    assert any("b 2.txt" in ls(d) for d in ls() if os.path.isdir(D + "/" + d) and d not in ("sub", "lnk")); run("undo"); idle(); assert "b 2.txt" in ls(); run("undo"); idle(); pump(.3)
    print("clipboard ok")
    # tags, icon, emblem
    pick("a.txt"); win.tab.toggle_tag("red"); pump(.3); go(model.TAGGED + "red"); pump(.3); assert items() == ["a.txt"]
    go(U); app.rename(win.tab.directory.items[U + "/a.txt"], "a2.txt", win.tab); idle(); go(model.TAGGED + "red"); pump(.3); assert items() == ["a2.txt"], items()
    go(U); app.rename(win.tab.directory.items[U + "/a2.txt"], "a.txt", win.tab); idle(); pump(.3)
    if app.folder_colors():
        i = win.tab.directory.items[U + "/sub"]; app.color_folders([i], "Monterra-Red"); pump(.5)
        assert "Monterra-Red" in win.tab.directory.items[U + "/sub"].icon.to_string(); app.color_folders([i], None); pump(.5)
        assert "Monterra-Red" not in win.tab.directory.items[U + "/sub"].icon.to_string(); print("folder colours", len(app.folder_colors()))
    # search
    for kw, exp in ((dict(text="inner"), ["inner.txt"]), (dict(text="*.TXT", kind="document"), 8), (dict(content="hello sub/deep"), ["x.txt"]),
                    (dict(text=r"^b \d+", regex=True), ["b 2.txt", "b 10.txt"]), (dict(text="deep", kind="folder"), ["deep"])):
        win.tab.search(model.SearchQuery(root=U, **kw)); pump(until=lambda: not win.tab.directory.loading)
        assert (items() == exp) if isinstance(exp, list) else len(items()) >= exp - 2, (kw, items())
    win.context_menu(win.tab, Ev); win._search_stop(); pump(.4); assert "a.txt" in items()
    print("search ok")
    # trash
    pick("b 10.txt"); run("trash"); idle(); pump(.3); assert "b 10.txt" not in ls(); go(model.TRASH); pump(1)
    assert "b 10.txt" in [i.display for i in win.tab.view.items], items()
    for v in ("list", "grid"): run("view_" + v); pump()
    win.tab.select([i.uri for i in win.tab.view.items if i.display == "b 10.txt"]); win.context_menu(win.tab, Ev); run("restore"); idle(); assert "b 10.txt" in ls()
    print("trash ok")
    # places
    go(U)
    for u in (model.RECENT, model.STARRED, model.COMPUTER, model.NETWORK, "file:///", "file:///does/not/exist", "sftp://localhost:1/"): win.tab.browse(u); pump(.6)
    go(U); pump(.3)
    # windows, panes, tree, dialogs
    run("dual"); pump(); assert len(win.panes) == 2; go(U + "/sub"); run("switch_pane"); pump(); pick("script.sh"); run("copy_other"); idle(); pump(.3); assert "script.sh" in ls("sub")
    run("undo"); idle(); run("dual"); pump(); assert len(win.panes) == 1
    run("new_tab"); pump(); run("next_tab"); run("close_tab"); run("reopen_tab"); pump(); run("close_tab"); pump()
    run("tree"); pump(.3); assert win.places.tv.get_selection().get_selected()[1] is not None; go(U + "/sub/deep"); pump(.3); run("tree"); pump(.3); go(U)
    for n in ("sidebar", "pathbar", "statusbar", "preview", "menubar", "item_info"): run(n); pump(.1); run(n); pump(.1)
    run("preview"); pick("a.txt"); pump(.3); pick("a.txt", "sub"); pump(.2); run("preview")
    before = set(Gtk.Window.list_toplevels())
    for n in ("preferences", "shortcuts", "about", "connect", "properties"): run(n); pump(.4)
    pick("a.txt"); run("properties"); pick("script.sh", "sub"); run("properties"); run("rename"); pump(.5)
    for t in set(Gtk.Window.list_toplevels()) - before: t.destroy() if t.get_visible() else None
    pump(.2)
    for n in ("a.txt", "sub", "broken", "script.sh"): pick(n); run("quick"); pump(.4); win.quickwin.close(); pump(.1)
    # conflict dialog answered by its button
    pick("a.txt"); run("copy"); w("sub/a.txt", "old"); go(U + "/sub"); run("paste"); pump(.7)
    d = [t for t in Gtk.Window.list_toplevels() if isinstance(t, Gtk.Dialog) and t.get_visible()]; assert d; d[0].response(3); idle(); assert "a (2).txt" in ls("sub"), ls("sub")
    print("dialogs ok"); go(U)
    # transparency and blur
    for side, main_ in ((50, 0), (0, 90), (60, 40), (0, 0)):
        settings["glass_side"], settings["glass_main"] = side, main_; pump(.4)
        assert win._glass == bool(side or main_)
        for v in ("list", "columns", "gallery", "grid"): run("view_" + v); pump(.1)
    for v, a in ((40, .6), (0, 1), (25, .75)):
        settings["glass_menu"] = v; pump(.1)
        assert app.menu_glass.on == (v > 0 and app.menu_glass.possible())
        c = app.menu_glass.color(); assert not app.menu_glass.possible() or abs(c.alpha - a) < .01, c.alpha
    print("glass ok")
    # column view: the tab moves on to a deeper folder
    run("view_columns"); pump(.3); v = win.tab.view; pick("sub"); pump(.3); assert len(v.cols) == 2 and win.tab.uri == U
    v.cols[1].rows.grab_focus(); v.cols[1].rows.select_uris({U + "/sub/inner.txt"}); pump(.3); assert win.tab.uri == U + "/sub"
    run("new_folder"); idle(); pump(.6); assert win.tab.renamer, "rename in a deeper column"
    win.tab.cancel_rename(); run("undo"); idle(); pump(.4)
    v.cols[1].rows.select_uris({U + "/sub/inner.txt"}); pump(.2); win.tab.toggle_tag("red"); pump(.4)
    assert v.cols[1].dir.items[U + "/sub/inner.txt"].tag == "red"; win.tab.toggle_tag("red"); pump(.2)
    run("view_list"); pump(.5); assert "inner.txt" in items() and win.tab.uri == U + "/sub", items()
    assert [i.name for i in win.tab.selected()] == ["inner.txt"]
    go(U); run("view_columns"); pump(.3); w("weg/a/b.txt"); pump(.6); v = win.tab.view
    pick("weg"); pump(.3); v.cols[1].rows.select_uris({U + "/weg/a"}); pump(.3); assert len(v.cols) == 3
    shutil.rmtree(D + "/weg"); pump(1); assert len(v.cols) == 1 and win.tab.uri == U, (len(v.cols), win.tab.uri)
    run("view_grid"); pump(.2); print("columns ok")
    # damaged dates, page keys, search in two tabs, renaming a hit, web links
    os.utime(D + "/a.txt", (1, 1)); os.utime(D + "/script.sh", ns=(0, 0)); pump(.5); win.tab.group_by("mtime"); pump(.1); win.tab.group_by("none")
    f = win.tab.directory.items[U + "/a.txt"]; f.mtime = 1 << 62; assert model.group_of(f, "mtime") and model.column_text(f, "mtime"); go(U)
    for n in range(80): w("viele/%03d.txt" % n)
    go(U + "/viele"); run("view_compact"); pump(.3); g = win.tab.view; g.select_only(0)
    k = Gdk.Event.new(Gdk.EventType.KEY_PRESS).key; k.keyval = Gdk.KEY_Page_Down; g.do_key_press_event(k)
    assert g.cursor == min(79, int(g.adj.get_page_size() // g.cw) * g.rows), (g.cursor, g.rows); run("view_grid")
    win.tab.search(model.SearchQuery("001", root=U)); pump(until=lambda: not win.tab.directory.loading); win.sync_search(win.tab); one = win.tab
    win.tab.select([win.tab.view.items[0].uri]); app.rename(win.tab.selected()[0], "001 neu.txt", win.tab); idle(); pump(.4); assert items() == ["001 neu.txt"], items()
    win.pane.add_tab(U); pump(.4); assert win.searcher.get_text() == "" and win.search_stack.get_visible_child_name() == "button"
    win.pane.show_tab(one); pump(.5); assert win.searcher.get_text() == "001" and win.search_stack.get_visible_child_name() == "entry"
    win._search_stop(); pump(.3); run("close_tab"); pump(.2); go(U)
    w("seite.desktop", "[Desktop Entry]\nType=Link\nName=x\nURL=file://%s/sub\n" % D); pump(.5)
    pick("seite.desktop"); run("open"); pump(.5); assert win.tab.uri == U + "/sub", win.tab.uri; go(U)
    # contents of files and folders together
    from monterra_files.props import Properties
    p = Properties(app, [model.query_item(win.tab.directory.gfile.get_child(x)) for x in ("a.txt", "sub", "script.sh")]); pump(.5)
    t = p.contents.get_text(); assert "\n" not in t and t.split()[0] == str(2 + sum(len(c) for _a, _b, c in os.walk(D + "/sub"))), t; p.destroy()
    # the same picture in two panes
    from monterra_files.base import GdkPixbuf
    pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 900, 700); pb.fill(0x3366ccff); os.mkdir(D + "/bild"); pb.savev(D + "/bild/p.png", "png", [], [])
    from monterra_files.thumbs import thumbs
    it, got = model.query_item(model.Gio.File.new_for_path(D + "/bild/p.png")), []
    thumbs.get(it, 80, 1, lambda: got.append(1)); thumbs.get(it, 80, 1, lambda: got.append(2)); pump(until=lambda: got); assert sorted(got) == [1, 2], got
    # one tag at a time: a new one replaces the old one, the same one again removes it
    go(U); tag = lambda n: model.query_item(win.tab.directory.gfile.get_child(n)).tag
    pick("a.txt", "sub"); win.tab.toggle_tag("red"); pump(.2); assert (tag("a.txt"), tag("sub")) == ("red", "red")
    pick("a.txt"); win.tab.toggle_tag("blue"); pump(.2); assert (tag("a.txt"), tag("sub")) == ("blue", "red")
    pick("a.txt", "sub"); win.tab.toggle_tag("red"); pump(.2); assert (tag("a.txt"), tag("sub")) == ("red", "red")
    app.drop([U + "/a.txt"], model.TAGGED + "green", Gdk.DragAction.LINK, win.tab); pump(.3); assert tag("a.txt") == "green"
    go(model.TAGGED + "red"); pump(.3); assert items() == ["sub", "a (2).txt"], items(); go(model.TAGGED + "green"); pump(.3); assert items() == ["a.txt"]
    win.tab.select([U + "/a.txt"]); win.tab.toggle_tag("blue"); pump(.4); assert items() == [], items(); go(U)
    pick("a.txt"); win.tab.toggle_tag("blue"); pick("sub"); win.tab.toggle_tag("red"); pump(.2); assert (tag("a.txt"), tag("sub")) == ("", "")
    win.tab.directory.items[U + "/a.txt"].gfile.set_attribute_string("metadata::monterra-tags", "red,blue", 0, None)
    assert tag("a.txt") == "blue"; model.set_tag([model.query_item(win.tab.directory.gfile.get_child("a.txt"))], ""); assert tag("a.txt") == ""
    print("audit ok")
    # double click on name, icon and beside them; colour of the selection
    from types import SimpleNamespace as NS
    go(U)
    for v in ("list", "columns"):
        run("view_" + v); pump(.4); t = win.tab.view.tv if v == "list" else win.tab.view.cols[0].rows
        hits, t.owner.rows_activate = [], lambda _r, o: hits.append(o.name)
        p = t.find({U + "/a.txt"})[U + "/a.txt"]; a = t.get_cell_area(p, t.name_col); E = Gdk.EventType
        def press(x, *types):
            for k in types: t._press(t, NS(window=t.get_bin_window(), button=1, type=k, state=Gdk.ModifierType(0), x=x, y=a.y + a.height // 2))
        for x in (a.x + 5, a.x + t.icon + 14):
            for selected in (False, True):
                if not selected: t.selection.unselect_all()
                press(x, E.BUTTON_PRESS); t._release(t, NS(x=x, y=a.y + a.height // 2)); press(x, E.BUTTON_PRESS, E.DOUBLE_BUTTON_PRESS)
        assert hits == ["a.txt"] * 4, (v, hits); t._opened = True; press(a.x + 5, E.DOUBLE_BUTTON_PRESS); assert len(hits) == 4
        # the whole row can be dragged, a second click renames on the name only
        far = t.get_visible_rect().width - 30; t.selection.unselect_all(); press(far, E.BUTTON_PRESS)
        assert t.press and not t.press["was"] and [o.name for o in t.selected()] == ["a.txt"], v; t._release(t, NS(x=far, y=a.y + 5))
        press(far, E.BUTTON_PRESS); assert not t.press["was"], v; t.press = None; t.grab_focus(); press(a.x + 5, E.BUTTON_PRESS); t.press = None
        del t.owner.rows_activate
    for v in ("grid", "list", "compact", "columns", "gallery"):
        run("view_" + v); pump(.3); pick("a.txt"); win.tab.view.grab_focus(); f = win.get_focus(); assert f.lit, v
        o = Gtk.Window(); o.show(); o.present(); pump(.3); assert f.lit, v; o.destroy()
        run("rename"); pump(.1); assert win.tab.renamer and f.lit, v; win.tab.cancel_rename(); pump(.1); assert f.lit, v
        win.do_search(); pump(.1); assert not f.lit, v; win._search_stop(); pump(.1); assert win.get_focus().lit, v
    # going back does not move the list more than needed
    go(U + "/viele"); run("view_list"); pump(.4); t = win.tab.view.tv; win.tab.select([U + "/viele/005.txt"]); pump(.3)
    assert t.get_vadjustment().get_value() == 0, t.get_vadjustment().get_value(); win.tab.select([U + "/viele/079.txt"]); pump(.3)
    assert t.get_vadjustment().get_value() > 0; go(U); run("view_grid"); print("clicks ok")
    # Nemo actions and scripts
    acts = [a for a in nemoext.actions.all()]; print("actions", len(acts), "usable", sum(a.usable for a in acts))
    pick("a.txt", "ä &<b>.txt"); t = [a for a in nemoext.actions.matching(win.tab.selected(), U) if a.id == "t.nemo_action"]
    if t:
        t[0].run(win.tab.selected(), U, win); pump(.7); print(open("/tmp/rt/act").read()); a = t[0]
        print(a.expand(["bash", "-c", "ls '%F' > /x"], win.tab.selected(), D)[2])
    s = nemoext.scripts()
    if s: nemoext.run_script(s[0][1][0][1], win.tab.selected(), U, win); pump(.5); print(open("/tmp/rt/scr").read())
    # the folder itself disappears
    os.mkdir(D + "/weg"); go(U + "/weg"); os.rmdir(D + "/weg"); pump(1); assert win.tab.uri == U, win.tab.uri
    app.new_window(U); pump(.3); app.get_windows()[0].close(); pump(.3)
def start():
    if not app.get_windows(): return True
    try: main()
    except BaseException: errors.append(traceback.format_exc())
    while ops.manager.jobs: pump(.1)
    shutil.rmtree(D, ignore_errors=True)
    print("ERRORS:\n" + "\n".join(dict.fromkeys(errors)) if errors else "UI tests passed"); sys.stdout.flush(); os._exit(bool(errors))
GLib.timeout_add(600, start)
app.run([sys.argv[0]])
