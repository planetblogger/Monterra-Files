# Monterra Files – the main window
# License: GPL-3.0-or-later
import os
import re
import time

from .base import (Gdk, Gio, GLib, Gtk, Pango, TAGS, _, clear, css, fmt_size, icon_button, label, ngettext, now,
                   rounded, settings, spawn, sym, tag_name, theme_color, tidy, xdg_dir)
from . import dnd, model, nemoext, netdrive, ops
from .places import XDG, Places, Tree, bookmarks
from .dialogs import BulkRename
from .preview import InfoPanel, QuickPreview, TagRow
from .tab import VIEWS, ZOOM, Tab
from .thumbs import icons

# name: (text, [keys])
TOOLS = {"cut": "cut", "copy": "copy", "paste_into": "paste", "rename": "rename", "trash": "trash"}   # icon names
ACTIONS = {
    "new_window": ("New window", ["<Control>n"]),
    "new_tab": ("New tab", ["<Control>t"]),
    "close_tab": ("Close tab", ["<Control>w"]),
    "reopen_tab": ("Reopen closed tab", ["<Control><Shift>t"]),
    "close_window": ("Close window", ["<Control><Shift>w"]),
    "quit": ("Quit", ["<Control>q"]),
    "new_folder": ("New folder", ["<Control><Shift>n"]),
    "group_folder": ("New folder with selection", ["<Control><Alt>n"]),
    "new_file": ("Empty document", []),
    "connect": ("Connect to server …", ["<Control>k"]),
    "open": ("Open", ["<Control>o", "<Alt>Down"]),
    "open_tab": ("Open in new tab", ["<Control><Shift>o"]),
    "open_window": ("Open in new window", ["<Shift>Return"]),
    "open_other_pane": ("Open in other pane", []),
    "open_with": ("Other application …", []),
    "open_folder": ("Show in its folder", []),
    "quick": ("Quick preview", ["space"]),
    "cut": ("Cut", ["<Control>x"]),
    "copy": ("Copy", ["<Control>c"]),
    "paste": ("Paste", ["<Control>v"]),
    "paste_link": ("Paste as link", ["<Control><Shift>v"]),
    "paste_into": ("Paste into folder", []),
    "copy_path": ("Copy path", ["<Control><Alt>c"]),
    "duplicate": ("Duplicate", ["<Control><Shift>d"]),
    "link": ("Create link", ["<Control>m"]),
    "rename": ("Rename …", ["F2"]),
    "trash": ("Move to trash", ["Delete", "KP_Delete", "<Control>BackSpace"]),
    "delete": ("Delete permanently …", ["<Shift>Delete"]),
    "restore": ("Restore", []),
    "empty_trash": ("Empty trash", []),
    "undo": ("Undo", ["<Control>z"]),
    "redo": ("Redo", ["<Control><Shift>z", "<Control>y"]),
    "select_all": ("Select all", ["<Control>a"]),
    "select_pattern": ("Select by pattern …", ["<Control>s"]),
    "invert": ("Invert selection", ["<Control><Shift>i"]),
    "copy_other": ("Copy to other pane", []),
    "move_other": ("Move to other pane", []),
    "copy_to": ("Choose folder …", []),
    "move_to": ("Choose folder …", []),
    "extract_here": ("Extract here", []),
    "extract_to": ("Extract to …", []),
    "compress": ("Compress …", []),
    "terminal": ("Open in terminal", ["F4"]),
    "admin": ("Open as administrator", []),
    "star": ("Add star", ["<Control><Shift>s"]),
    "bookmark": ("Add to sidebar", ["<Control>d"]),
    "properties": ("Properties", ["<Alt>Return", "<Control>i"]),
    "back": ("Back", ["<Alt>Left", "Back", "<Control>bracketleft"]),
    "forward": ("Forward", ["<Alt>Right", "Forward", "<Control>bracketright"]),
    "up": ("Enclosing folder", ["<Alt>Up", "<Control>Up", "BackSpace"]),
    "home": ("Home folder", ["<Alt>Home", "<Control><Shift>h"]),
    "go_trash": ("Trash", []), "go_computer": ("Computer", []), "go_network": ("Network", []),
    "go_recent": ("Recents", []), "go_starred": ("Starred", []),
    "location": ("Go to folder …", ["<Control>l", "<Control><Shift>g"]),
    "reload": ("Reload", ["<Control>r", "F5"]),
    "search": ("Search", ["<Control>f"]),
    "view_grid": ("Icons", ["<Control>1"]), "view_list": ("List", ["<Control>2"]),
    "view_compact": ("Compact", ["<Control>3"]), "view_columns": ("Columns", ["<Control>4"]),
    "view_gallery": ("Gallery", ["<Control>5"]),
    "zoom_in": ("Zoom in", ["<Control>plus", "<Control>equal", "<Control>KP_Add"]),
    "zoom_out": ("Zoom out", ["<Control>minus", "<Control>KP_Subtract"]),
    "zoom_reset": ("Normal size", ["<Control>0", "<Control>KP_0"]),
    "hidden": ("Show hidden files", ["<Control>h", "<Control><Shift>period"]),
    "sidebar": ("Sidebar", ["F9"]), "tree": ("Folder tree in the sidebar", []),
    "pathbar": ("Path bar", []), "statusbar": ("Status bar", []), "menubar": ("Menu bar", []),
    "preview": ("Details panel", ["<Control><Shift>p"]),
    "item_info": ("Size below the name", []),
    "folders_first": ("Folders first", []), "favorites_first": ("Starred files first", []),
    "reverse": ("Reverse order", []),
    "reset_view": ("Reset view of this folder", []),
    "dual": ("Two panes", ["F3"]), "switch_pane": ("Switch pane", ["F6"]),
    "same_pane": ("Same folder in the other pane", []),
    "fullscreen": ("Full screen", ["F11"]),
    "next_tab": ("Next tab", ["<Control>Page_Down", "<Control>Tab"]),
    "prev_tab": ("Previous tab", ["<Control>Page_Up", "<Control><Shift>Tab"]),
    "preferences": ("Preferences", ["<Control>comma"]),
    "shortcuts": ("Keyboard shortcuts", ["<Control>question", "F1"]),
    "in_nemo": ("Open in Nemo", []),
    "about": ("About Monterra Files", []),
}
CHECKS = {"hidden": "show_hidden", "sidebar": "sidebar", "pathbar": "pathbar", "statusbar": "statusbar",
          "menubar": "menubar", "preview": "preview", "item_info": "item_info", "folders_first": "folders_first",
          "favorites_first": "favorites_first"}
_keys = None


def keymap():
    global _keys
    if _keys is None:
        _keys = {}
        for name, (_t, accels) in ACTIONS.items():
            for a in accels:
                k, m = Gtk.accelerator_parse(a)
                if k:
                    _keys[(Gdk.keyval_to_lower(k), int(m))] = name
    return _keys


class Pane(Gtk.Box):
    """Tabs side by side; a window has one or two panes"""

    def __init__(self, win):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = win
        css(self, "mf-pane")
        self.nb = Gtk.Notebook(scrollable=True, show_border=False, show_tabs=False)
        css(self.nb, "mf-tabs")
        self.nb.connect("switch-page", self._switched)
        self.pack_start(self.nb, True, True, 0)
        self.closed = []
        self.show_all()

    @property
    def tab(self):
        n = self.nb.get_current_page()
        return self.nb.get_nth_page(n) if n >= 0 else None

    @property
    def tabs(self):
        return [self.nb.get_nth_page(n) for n in range(self.nb.get_n_pages())]

    def add_tab(self, uri, select=None, switch=True):
        t = Tab(self, uri)
        box = Gtk.EventBox(visible_window=False)
        h = Gtk.Box(spacing=4)
        close = css(Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False, valign=Gtk.Align.CENTER), "mf-tabclose")
        close.add(sym("close", 10))
        close.set_tooltip_text(_("Close tab"))
        close.connect("clicked", lambda *_a: self.close_tab(t))
        t.label = label("", xalign=0.5, ellipsize=Pango.EllipsizeMode.MIDDLE)
        t.label.set_width_chars(12)
        h.pack_start(close, False, False, 0)
        h.pack_start(t.label, True, True, 0)
        box.add(h)
        box.connect("button-press-event", self._tab_press, t)
        dnd.Dest(box, lambda _x, _y: (t.uri, t) if t.can_drop else (None, None), lambda _m: None,
                 lambda u, d, a: self.win.app.drop(u, d, a, t), hover=lambda _m: self.show_tab(t))
        box.show_all()
        pos = -1 if settings["new_folder_tab_end"] or self.tab is None else self.nb.get_current_page() + 1
        n = self.nb.insert_page(t, box, pos)
        self.nb.set_tab_reorderable(t, True)
        self.nb.child_set_property(t, "tab-expand", True)
        self.update()
        if switch:
            self.nb.set_current_page(n)
        t.browse(uri, select)
        return t

    def _tab_press(self, _w, ev, t):
        if ev.button == 2:
            self.close_tab(t)
            return True
        if ev.button == 3:
            m = Gtk.Menu()
            for text, fn in ((_("New tab"), lambda: self.add_tab(t.uri)),
                             (_("Close tab"), lambda: self.close_tab(t)),
                             (_("Close other tabs"), lambda: [self.close_tab(x) for x in self.tabs if x is not t]),
                             (_("Move to new window"), lambda: self._detach(t))):
                i = Gtk.MenuItem(label=text)
                i.connect("activate", lambda _i, f=fn: f())
                m.append(i)
            m.show_all()
            tidy(m)
            m.attach_to_widget(self.nb, None)
            m.popup_at_pointer(ev)
            return True
        return False

    def _detach(self, t):
        uri = t.uri
        if len(self.tabs) > 1:
            self.close_tab(t)
        self.win.app.new_window(uri)

    def show_tab(self, t):
        self.nb.set_current_page(self.nb.page_num(t))

    def update(self):
        self.nb.set_show_tabs(self.nb.get_n_pages() > 1 or len(self.win.panes) > 1)

    def close_tab(self, t):
        if len(self.tabs) <= 1:
            if len(self.win.panes) > 1:
                self.win.close_pane(self)
            else:
                self.win.close()
            return
        self.closed.append(t.uri)
        t.close()
        self.nb.remove_page(self.nb.page_num(t))
        t.destroy()
        self.update()

    def _switched(self, _nb, page, _n):
        GLib.idle_add(self._after_switch, page)

    def _after_switch(self, page):
        if page is self.tab and page.view is not None and self.win.pane is self:
            self.win.location_changed(page)
            self.win.sync_search(page)
            page.view.grab_focus()
        return False

    def close_all(self):
        for t in self.tabs:
            t.close()


class Pie(Gtk.DrawingArea):
    """Round progress of the running operations"""

    def __init__(self):
        super().__init__()
        self.f = 0
        self.set_size_request(18, 18)
        self.connect("draw", self._draw)

    def set(self, f):
        self.f = f
        self.queue_draw()

    def _draw(self, w, cr):
        x, y = w.get_allocated_width() / 2, w.get_allocated_height() / 2
        ctx = w.get_style_context()
        c = ctx.lookup_color("theme_selected_bg_color")[1]
        cr.set_line_width(2.6)
        cr.set_source_rgba(c.red, c.green, c.blue, 0.28)
        cr.arc(x, y, 7, 0, 6.2832)
        cr.stroke()
        cr.set_source_rgba(c.red, c.green, c.blue, 1)
        cr.arc(x, y, 7, -1.5708, -1.5708 + 6.2832 * max(0.04, min(1, self.f)))
        cr.stroke()


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, uri=None, select=None):
        super().__init__(application=app, title="Monterra Files", icon_name="monterra-files")
        self.app = app
        self.panes, self.pane = [], None
        self.quickwin = None
        self._press = None
        self._fs = self._max = self._tiled = False
        self._glass = self._alt = False
        self._lvl = None                    # how many buttons fit into the toolbar
        self._size = (settings["width"], settings["height"])
        css(self, "mf-window", "mf-browser")
        self.set_default_size(*self._size)
        self.set_size_request(560, 360)
        if settings["maximized"]:
            self.maximize()
        none = css(Gtk.Box(), "mf-notitle")
        none.show()
        self.set_titlebar(none)
        self._build()
        self.connect("key-press-event", self._key)
        self.connect("key-release-event", self._key_release)
        self.connect("button-press-event", self._extra_buttons)
        self.connect("configure-event", self._configure)
        self.connect("window-state-event", self._state)
        self.connect("delete-event", lambda *_a: self._closing())
        self.connect("size-allocate", self._narrow)
        self._lit = None
        self.connect_after("set-focus", self._focus_moved)
        gs = Gtk.Settings.get_default()
        self._gsid = gs.connect("notify::gtk-decoration-layout", lambda *_a: self.controls())
        settings.listen(self._setting)
        p = Pane(self)
        self.panes = [p]
        self.pane = p
        self.paned.pack1(p, True, False)
        p.add_tab(uri or app.start_uri(), select)
        self.show_all()
        self.sync_visibility()
        self.glass()
        if settings["start_dual"]:
            self.do_dual()
        GLib.idle_add(lambda: self.tab and self.tab.view.grab_focus() and False)

    def _focus_moved(self, _w, f):
        """The view that is worked in shows its selection in the accent colour. That does not depend on the
        window being active: menus and the progress window would make the colour flicker."""
        if f is None or f.get_style_context().has_class("mf-rename"):
            return                      # in between, or a name in that very view is being edited
        f = f if hasattr(f, "set_lit") else None
        if f is not self._lit:
            if self._lit:
                self._lit.set_lit(False)
            self._lit = f
            if f:
                f.set_lit(True)

    @property
    def tab(self):
        return self.pane.tab if self.pane else None

    # ------------------------------------------------------------ construction
    def _build(self):
        self.overlay = Gtk.Overlay()
        self.add(self.overlay)
        root = css(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "mf-root")
        self.overlay.add(root)
        self.root = root
        root.connect("draw", self._draw_glass)
        self.connect("style-updated", lambda *_a: root.queue_draw())
        self.menubar = Gtk.MenuBar(no_show_all=True)
        css(self.menubar, "mf-menubar")
        root.pack_start(self.menubar, False, False, 0)
        self.main = Gtk.Paned()
        css(self.main, "mf-main")
        root.pack_start(self.main, True, True, 0)

        # sidebar: a floating card with the window buttons on top
        self.side = css(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "mf-side")
        self.side_top = self._mover()
        h = Gtk.Box()
        css(h, "mf-side-top")
        self.ctl_side = css(Gtk.Box(valign=Gtk.Align.CENTER), "titlebar", "mf-controls")
        h.pack_start(self.ctl_side, False, False, 0)
        self.b_side1 = icon_button("sidebar", _("Hide sidebar"), lambda: self.run("sidebar"))
        h.pack_end(self.b_side1, False, False, 0)
        self.side_top.add(h)
        self.side.pack_start(self.side_top, False, False, 0)
        self.side_box = Gtk.Box()
        self.side.pack_start(self.side_box, True, True, 0)
        self.main.pack1(self.side, False, False)
        self.main.set_position(settings["sidebar_width"])
        self.main.connect("notify::position", self._side_moved)
        self.places = None

        right = css(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "mf-right")
        self.main.pack2(right, True, False)
        self.bar_box = self._mover()
        self.bar = css(Gtk.Box(spacing=8), "mf-toolbar")
        self.bar_box.add(self.bar)
        right.pack_start(self.bar_box, False, False, 0)
        self._toolbar()

        mid = Gtk.Box()
        right.pack_start(mid, True, True, 0)
        self.paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL if settings["dual_vertical"]
                               else Gtk.Orientation.HORIZONTAL)
        css(self.paned, "mf-panes")
        mid.pack_start(self.paned, True, True, 0)
        self.info_sep = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
        mid.pack_start(self.info_sep, False, False, 0)
        self.info = None
        self.info_box = Gtk.Box()
        mid.pack_start(self.info_box, False, False, 0)

        self.path_box = css(Gtk.Box(spacing=0), "mf-path")
        right.pack_start(self.path_box, False, False, 0)
        self.status_box = css(Gtk.Box(), "mf-status")
        self.status = label("", xalign=0.5, ellipsize=Pango.EllipsizeMode.END)
        left = Gtk.Box()
        left.set_size_request(116, -1)
        self.status_box.pack_start(left, False, False, 0)
        self.status_box.pack_start(self.status, True, True, 0)
        self.zoomer = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 8, 1)
        self.zoomer.set_draw_value(False)
        self.zoomer.set_size_request(110, -1)
        self.zoomer.set_can_focus(False)
        self.zoomer.set_tooltip_text(_("Size"))
        self._zsig = self.zoomer.connect("value-changed", self._zoomed)
        css(self.zoomer, "mf-zoom")
        self.status_box.pack_end(self.zoomer, False, False, 0)
        right.pack_start(self.status_box, False, False, 0)
        self.toast_rev = Gtk.Revealer(halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=52,
                                      transition_type=Gtk.RevealerTransitionType.CROSSFADE)
        self.toast_box = css(Gtk.Box(spacing=12), "mf-toast")
        self.toast_rev.add(self.toast_box)
        self.overlay.add_overlay(self.toast_rev)
        self.overlay.set_overlay_pass_through(self.toast_rev, True)
        self._toast_t = 0
        self.controls()

    def _toolbar(self):
        bar = self.bar
        self.ctl_left = css(Gtk.Box(valign=Gtk.Align.CENTER), "titlebar", "mf-controls")
        bar.pack_start(self.ctl_left, False, False, 0)
        self.b_side2 = icon_button("sidebar", _("Show sidebar"), lambda: self.run("sidebar"))
        self.b_side2.set_no_show_all(True)
        self.b_side2.get_child().show()
        bar.pack_start(self.b_side2, False, False, 0)

        nav = css(Gtk.Box(valign=Gtk.Align.CENTER), "mf-capsule")
        self.b_back = icon_button("chevron-left", _("Back"), lambda: self.run("back"))
        self.b_fwd = icon_button("chevron-right", _("Forward"), lambda: self.run("forward"))
        for b, d in ((self.b_back, -1), (self.b_fwd, 1)):
            b.connect("button-press-event", self._history_menu, d)
            nav.pack_start(b, False, False, 0)
        bar.pack_start(nav, False, False, 0)

        self.title_stack = Gtk.Stack(hhomogeneous=False)
        self.b_title = css(Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False, halign=Gtk.Align.START),
                           "mf-title")
        self.l_title = label("", ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.b_title.add(self.l_title)
        self.b_title.set_tooltip_text(_("Show path"))
        self.b_title.connect("clicked", self._title_menu)
        self.title_stack.add_named(self.b_title, "title")
        self.entry = css(Gtk.Entry(hexpand=True), "mf-location")
        self.entry.connect("activate", self._entry_go)
        self.entry.connect("focus-out-event", lambda *_a: self.title_stack.set_visible_child_name("title") and False)
        self.entry.connect("key-press-event", self._entry_key)
        self.entry.connect("changed", self._entry_changed)
        comp = Gtk.EntryCompletion(inline_completion=False, popup_completion=True, minimum_key_length=1)
        self.comp_store = Gtk.ListStore(str)
        comp.set_model(self.comp_store)
        comp.set_text_column(0)
        comp.set_match_func(lambda _c, k, it, *_a: self.comp_store[it][0].casefold().startswith(k.casefold()))
        self.entry.set_completion(comp)
        self._comp_dir = None
        self.title_stack.add_named(self.entry, "entry")
        bar.pack_start(self.title_stack, True, True, 0)

        self.ctl_right = css(Gtk.Box(valign=Gtk.Align.CENTER), "titlebar", "mf-controls")
        bar.pack_end(self.ctl_right, False, False, 0)
        self.search_stack = Gtk.Stack(hhomogeneous=False)
        self.b_search = icon_button("search", _("Search"), lambda: self.run("search"))
        c = css(Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.END, margin=4, margin_start=0), "mf-capsule")
        c.add(self.b_search)
        self.search_stack.add_named(c, "button")
        self.searcher = css(Gtk.SearchEntry(placeholder_text=_("Search"), valign=Gtk.Align.CENTER), "mf-search")
        self.searcher.set_width_chars(20)
        self.searcher.connect("search-changed", self._search_changed)
        self.searcher.connect("activate", lambda *_a: self._search_now())
        self.searcher.connect("stop-search", lambda *_a: self._search_stop())
        self.searcher.connect("focus-out-event", self._search_blur)
        self.search_stack.add_named(self.searcher, "entry")
        bar.pack_end(self.search_stack, False, False, 0)

        more = css(Gtk.Box(valign=Gtk.Align.CENTER), "mf-capsule")
        self.b_share = icon_button("share", _("Share"), lambda: self._pop(self.b_share, self.share_menu()))
        self.b_tag = icon_button("tag", _("Tags"), lambda: self._pop(self.b_tag, self.tags_menu()))
        self.b_more = icon_button("more", _("Menu"), lambda: self._pop(self.b_more, self.main_menu()))
        for b in (self.b_share, self.b_tag, self.b_more):
            more.pack_start(b, False, False, 0)
        bar.pack_end(more, False, False, 0)
        self.b_arrange = icon_button("arrange", _("Group and sort"), lambda: self._pop(self.b_arrange, self.sort_menu()))
        self.arr = css(Gtk.Box(valign=Gtk.Align.CENTER), "mf-capsule")
        self.arr.add(self.b_arrange)
        bar.pack_end(self.arr, False, False, 0)

        self.views = css(Gtk.Box(valign=Gtk.Align.CENTER), "mf-capsule")
        self.vb = {}
        for key, name in VIEWS:
            b = icon_button("view-" + key, _(name), lambda k=key: self.run("view_" + k))
            self.vb[key] = b
            self.views.pack_start(b, False, False, 0)
        self.b_view = icon_button("view-grid", _("View"), lambda: self._pop(self.b_view, self.view_popup()))
        self.b_view.set_no_show_all(True)
        self.b_view.get_child().show()
        self.views.pack_start(self.b_view, False, False, 0)
        bar.pack_end(self.views, False, False, 0)

        self.pie = Pie()
        self.b_jobs = css(Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False, valign=Gtk.Align.CENTER), "mf-tool")
        self.b_jobs.add(self.pie)
        self.pie.show()
        self.b_jobs.set_tooltip_text(_("File operations"))
        self.b_jobs.set_no_show_all(True)
        self.b_jobs.connect("clicked", lambda *_a: self.app.progress.show())
        bar.pack_end(self.b_jobs, False, False, 0)

    def _narrow(self, _w, a):
        """Fewer buttons in narrow windows"""
        w = a.width - (self.side.get_allocated_width() if self.side.get_visible() else 0)
        lvl = 2 if w < 560 else 1 if w < 800 else 0
        if lvl != self._lvl:
            self._lvl = lvl

            def go():
                for b in self.vb.values():
                    b.set_visible(lvl == 0)
                self.b_view.set_visible(lvl > 0)
                self.b_share.set_visible(lvl < 2)
                self.b_tag.set_visible(lvl < 2)
                self.arr.set_visible(lvl < 2)
                return False
            GLib.idle_add(go)

    # ------------------------------------------------------------ window frame
    def controls(self):
        """Window buttons on the side chosen in the system settings"""
        lay = Gtk.Settings.get_default().get_property("gtk-decoration-layout") or ":minimize,maximize,close"
        left, _s, right = lay.partition(":")
        icons_ = {"close": "window-close-symbolic", "minimize": "window-minimize-symbolic",
                  "maximize": "window-restore-symbolic" if self._max else "window-maximize-symbolic"}
        names = {"close": _("Close"), "minimize": _("Minimize"), "maximize": _("Maximize")}
        fn = {"close": self.close, "minimize": self.iconify, "maximize": self._toggle_max}
        for box, part in ((self.ctl_side, left), (self.ctl_left, left), (self.ctl_right, right)):
            clear(box)
            for n in part.split(","):
                if n in icons_:
                    b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False, valign=Gtk.Align.CENTER)
                    css(b, "titlebutton", n)
                    b.set_image(Gtk.Image.new_from_icon_name(icons_[n], Gtk.IconSize.MENU))
                    b.get_accessible().set_name(names[n])
                    b.connect("clicked", lambda _b, f=fn[n]: f())
                    box.pack_start(b, False, False, 0)
            box.set_no_show_all(True)
            for b in box.get_children():
                b.show_all()
        self._controls_visible()

    def _controls_visible(self):
        side = settings["sidebar"]
        self.ctl_side.set_visible(bool(self.ctl_side.get_children()))
        self.ctl_left.set_visible(bool(self.ctl_left.get_children()) and not side)
        self.ctl_right.set_visible(bool(self.ctl_right.get_children()))

    def _toggle_max(self):
        self.unmaximize() if self._max else self.maximize()

    def _mover(self):
        """An area that moves the window like a title bar"""
        e = Gtk.EventBox()
        e.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.BUTTON_PRESS_MASK)
        e.connect("button-press-event", self._bar_press)
        e.connect("button-release-event", lambda *_a: setattr(self, "_press", None))
        e.connect("motion-notify-event", self._bar_motion)
        return e

    def _bar_press(self, _w, ev):
        self._press = None
        if ev.button == 1 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self._press = (ev.x_root, ev.y_root, ev.time)
        elif ev.button == 1 and ev.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self._toggle_max()
        elif ev.button == 3 and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.get_window().show_window_menu(ev)
        elif ev.button == 2:
            self.get_window().lower()
        return ev.button in (1, 2, 3)

    def _bar_motion(self, w, ev):
        p = self._press
        if p and ev.state & Gdk.ModifierType.BUTTON1_MASK and \
                w.drag_check_threshold(int(p[0]), int(p[1]), int(ev.x_root), int(ev.y_root)):
            self._press = None
            self.begin_move_drag(1, int(p[0]), int(p[1]), ev.time)
        return False

    def _state(self, _w, ev):
        S = Gdk.WindowState
        self._fs = bool(ev.new_window_state & S.FULLSCREEN)
        m = bool(ev.new_window_state & S.MAXIMIZED)
        self._tiled = bool(ev.new_window_state & S.TILED)
        if m != self._max:
            self._max = m
            self.controls()

    def _configure(self, *_a):
        if not self._fs and not self._max and not self._tiled:
            self._size = self.get_size()
        return False

    def _side_moved(self, p, _x):
        if settings["sidebar"] and p.get_position() > 100:
            settings["sidebar_width"] = p.get_position()

    def _closing(self):
        settings["width"], settings["height"] = self._size
        settings["maximized"] = self._max
        settings["last_tabs"] = [t.uri for t in self.pane.tabs]
        for p in self.panes:
            p.close_all()
        if self.places:
            self.places.close()
        if self.quickwin:
            self.quickwin.destroy()
        settings.unlisten(self._setting)
        Gtk.Settings.get_default().disconnect(self._gsid)
        settings.save()
        return False

    # ------------------------------------------------------------ transparency
    def glass(self):
        """Transparent sidebar and file area, each with its own strength; the Cinnamon extension blurs what lies behind"""
        self._glass = bool(settings["glass_side"] or settings["glass_main"])
        c = self.get_style_context()
        (c.add_class if self._glass else c.remove_class)("mf-glass")
        self.root.queue_draw()

    def _draw_glass(self, root, cr):
        """Paints both areas side by side, so that neither shows through the other"""
        if not self._glass:
            return False
        base = theme_color(self, "theme_base_color", "#FFFFFF")
        bg = theme_color(self, "theme_bg_color", "#F0F0F0")
        square = self._max or self._fs or self._tiled
        w, h = root.get_allocated_width(), root.get_allocated_height()
        cr.save()
        rounded(cr, 0, 0, w, h, 0 if square else 14)
        cr.clip()
        x = top = 0
        if self.side.get_visible():
            x = self.side.get_allocated_width()
            top = self.main.translate_coordinates(root, 0, 0)[1]        # below the menu bar
            m = [p + (q - p) * 0.25 for p, q in ((bg.red, base.red), (bg.green, base.green), (bg.blue, base.blue))]
            cr.rectangle(0, top, x, h - top)
            cr.set_source_rgba(*m, 1 - min(90, settings["glass_side"]) / 100)
            cr.fill()
        cr.rectangle(0, 0, w, top)
        cr.rectangle(x, top, w - x, h - top)
        cr.set_source_rgba(base.red, base.green, base.blue, 1 - min(90, settings["glass_main"]) / 100)
        cr.fill()
        cr.restore()
        return False

    def _setting(self, key):
        if key == "show_hidden":
            self.places.build()
        if key in ("glass_side", "glass_main"):
            self.glass()
        if key in ("sidebar", "pathbar", "statusbar", "preview", "menubar", "sidebar_mode", "dual_vertical"):
            self.sync_visibility()
        if key in ("show_hidden", "folders_first", "favorites_first", "date_format", "si_units", "item_info",
                   "item_counts", "thumbnails", "thumb_limit"):
            for p in self.panes:
                for t in p.tabs:
                    if key in ("show_hidden", "item_counts"):
                        for d in t.directories():
                            for i in d.items.values():
                                i.count = None
                    t.refresh()
                    if key == "item_info" and hasattr(t.view, "relayout"):
                        t.view.relayout()

    def sync_visibility(self):
        want = Tree if settings["sidebar_mode"] == "tree" else Places
        if not isinstance(self.places, want):
            if self.places:
                self.places.close()
            clear(self.side_box)
            self.places = want(self)
            self.side_box.pack_start(self.places.root, True, True, 0)
            self.places.root.show_all()
            if self.tab:
                self.places.select(self.tab.uri)
        self.side.set_visible(settings["sidebar"])
        self.b_side2.set_visible(not settings["sidebar"])
        c = self.get_style_context()
        (c.remove_class if settings["sidebar"] else c.add_class)("mf-noside")
        self._controls_visible()
        self.path_box.set_visible(settings["pathbar"])
        self.status_box.set_visible(settings["statusbar"])
        self.info_sep.set_visible(settings["preview"])
        self.info_box.set_visible(settings["preview"])
        if settings["preview"] and self.info is None:
            self.info = InfoPanel(self.tab)
            self.info.root.set_size_request(256, -1)
            self.info_box.add(self.info.root)
            self.info.root.show_all()
        self._show_menubar(settings["menubar"])
        self.paned.set_orientation(Gtk.Orientation.VERTICAL if settings["dual_vertical"]
                                   else Gtk.Orientation.HORIZONTAL)
        if self.tab and self.tab.view:
            self.selection_changed(self.tab)

    # ------------------------------------------------------------ messages from the tabs
    def location_changed(self, tab):
        tab.label.set_text(tab.title())
        tab.label.set_tooltip_text(tab.uri if not tab.uri.startswith("file:") else
                                   model.nice_path(Gio.File.new_for_uri(tab.uri)))
        if tab is not self.tab:
            return
        self.l_title.set_text(tab.title())
        self.set_title(tab.title())
        self.b_back.set_sensitive(bool(tab.back) or tab.query is not None)
        self.b_fwd.set_sensitive(bool(tab.forward))
        if self.places:
            self.places.select(tab.uri)
        self._build_path(tab)
        self.view_changed(tab)
        self.selection_changed(tab)

    def view_changed(self, tab):
        if tab is not self.tab:
            return
        for k, b in self.vb.items():
            c = b.get_style_context()
            (c.add_class if k == tab.view_name else c.remove_class)("on")
        self.b_view.get_child().set_from_icon_name("monterra-files-view-%s-symbolic" % tab.view_name, Gtk.IconSize.MENU)
        self.zoom_changed(tab)

    def zoom_changed(self, tab):
        if tab is not self.tab:
            return
        _k, steps = ZOOM[tab.view_name]
        self.zoomer.handler_block(self._zsig)
        self.zoomer.set_range(0, len(steps) - 1)
        self.zoomer.set_value(steps.index(tab.get_zoom()))
        self.zoomer.handler_unblock(self._zsig)

    def _zoomed(self, s):
        _k, steps = ZOOM[self.tab.view_name]
        n = steps[int(round(s.get_value()))]
        if n != self.tab.get_zoom():
            self.tab.set_zoom(n)

    def selection_changed(self, tab):
        if tab is not self.tab or tab.view is None:
            return
        self.status_changed(tab)
        items = tab.selected()
        if self.info and settings["preview"]:
            self.info.tab = self.info.tags.tab = tab
            self.info.show(items)
        if self.quickwin and self.quickwin.get_visible() and items:
            self.quickwin.show_items(items)
        self.b_share.set_sensitive(bool(items) and all(i.path for i in items))
        self.b_tag.set_sensitive(bool(items))

    def status_changed(self, tab):
        if tab is not self.tab or tab.view is None or not settings["statusbar"]:
            return
        items, sel = tab.view.items, tab.selected()
        if sel:
            size = sum(i.size for i in sel if i.size > 0)
            t = _("%d of %d selected") % (len(sel), len(items))
            if any(not i.is_dir for i in sel):
                t += ", " + fmt_size(size)
        else:
            t = ngettext("%d item", "%d items", len(items))
        d = tab.directory
        if d and d.loading:
            t += " – " + (_("searching …") if tab.query is not None else _("loading …"))
        elif getattr(d, "truncated", False):
            t += " – " + _("more results not shown")
        elif tab.uri.startswith("file:") and tab.query is None:
            s = netdrive.space(Gio.File.new_for_uri(tab.uri).get_path())
            if s:
                t += ", " + _("%s available") % fmt_size(s[1])
        self.status.set_text(t)

    def jobs_changed(self):
        j = [x for x in ops.manager.jobs if now() - x.shown_at > 0.5]
        self.b_jobs.set_visible(bool(j))
        if j:
            self.pie.set(self.app.progress.fraction())

    def set_active_pane(self, pane):
        if pane is self.pane or pane not in self.panes:
            return
        self.pane = pane
        for p in self.panes:
            c = p.get_style_context()
            (c.add_class if p is pane and len(self.panes) > 1 else c.remove_class)("mf-active")
        if pane.tab and pane.tab.view:
            self.location_changed(pane.tab)
            self.sync_search(pane.tab)

    # ------------------------------------------------------------ path
    def _parents(self, uri):
        if uri.startswith("monterra-"):
            return [uri]
        f = Gio.File.new_for_uri(uri)
        out = [f.get_uri()]
        home = Gio.File.new_for_path(GLib.get_home_dir())
        while f and not f.equal(home):
            f = f.get_parent()
            if f:
                out.append(f.get_uri())
        return out[::-1]

    def _build_path(self, tab):
        clear(self.path_box)
        ps = self._parents(tab.uri)
        for n, u in enumerate(ps):
            last = n == len(ps) - 1
            b = css(Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False), "mf-crumb")
            h = Gtk.Box(spacing=5)
            f = Gio.File.new_for_uri(u)
            if n or not u.startswith("file:"):
                ic = Gio.ThemedIcon.new(model.location_icon(u))
                if u.startswith("file:") and netdrive.usable(f.get_path()):
                    try:
                        ic = f.query_info("standard::icon", 0, None).get_icon()
                    except GLib.Error:
                        pass
            else:
                ic = Gio.ThemedIcon.new("user-home" if u != "file:///" else "drive-harddisk")
            if u == model.STARRED or u.startswith(model.TAGGED):
                h.pack_start(sym("star" if u == model.STARRED else "tag", 14), False, False, 0)
            else:
                im = Gtk.Image.new_from_surface(icons.get(ic, 16, self.get_scale_factor()))
                h.pack_start(im, False, False, 0)
            t = label(model.location_title(u) if u != ps[0] or not u.startswith("file:///home") else
                      f.get_basename(), ellipsize=Pango.EllipsizeMode.MIDDLE)
            t.set_width_chars(min(12 if last else 4, len(t.get_text())))
            if not last:
                t.set_max_width_chars(24)
            h.pack_start(t, False, True, 0)
            b.add(h)
            b.connect("clicked", lambda _b, x=u: self.tab.browse(x))
            b.connect("button-press-event", lambda _b, ev, x=u: ev.button == 2 and
                      bool(self.app.open_location(x, self, "tab") or True))
            if model.is_real(u) or u == model.TRASH:
                dnd.Dest(b, lambda _x, _y, v=u, w=b: (v, w), self._crumb_mark,
                         lambda us, d, a: self.app.drop(us, d, a, self.tab), hover=lambda w, v=u: self.tab.browse(v))
            self.path_box.pack_start(b, False, True, 0)
            if not last:
                self.path_box.pack_start(css(sym("chevron-right", 9), "mf-dim"), False, False, 0)
        self.path_box.show_all()
        self.path_box.set_visible(settings["pathbar"])

    def _crumb_mark(self, w):
        for b in self.path_box.get_children():
            c = b.get_style_context()
            (c.add_class if b is w else c.remove_class)("mf-drop-into")

    def _title_menu(self, b):
        m = Gtk.Menu()
        for u in reversed(self._parents(self.tab.uri)):
            m.append(self._item(model.location_title(u), lambda x=u: self.tab.browse(x)))
        if self.tab.uri.startswith("file:") and self._parents(self.tab.uri)[0] != "file:///":
            m.append(self._item(_("File system"), lambda: self.tab.browse("file:///")))
        m.append(Gtk.SeparatorMenuItem())
        self._fill(m, ["location", "copy_folder_path"])
        self._pop(b, m)

    def _history_menu(self, b, ev, d):
        if ev.button != 3:
            return False
        h = self.tab.back if d < 0 else self.tab.forward
        if h:
            m = Gtk.Menu()
            for n, (u, _s) in enumerate(reversed(h[-15:])):
                m.append(self._item(model.location_title(u), lambda k=(n + 1) * d: self.tab.go_to(k)))
            self._pop(b, m)
        return True

    def do_location(self):
        u = self.tab.uri
        self.entry.set_text(model.nice_path(Gio.File.new_for_uri(u)) if not u.startswith("monterra-") else "~")
        self.title_stack.set_visible_child_name("entry")
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def _entry_changed(self, e):
        t = e.get_text()
        if "://" in t or "/" not in t:
            return
        d = t[:t.rindex("/") + 1]
        if d == self._comp_dir:
            return
        self._comp_dir = d
        self.comp_store.clear()
        if not netdrive.usable(os.path.expanduser(d)):
            self._comp_dir = None
            return
        try:
            with os.scandir(os.path.expanduser(d)) as s:
                names = sorted(x.name for x in s if x.is_dir())
        except OSError:
            return
        for n in names[:2000]:
            self.comp_store.append([d + GLib.filename_display_name(n) + "/"])

    def _entry_go(self, *_a):
        t = self.entry.get_text().strip()
        if not t:
            return
        if "://" in t or t.startswith(("trash:", "recent:", "network:", "computer:")):
            uri = t
        else:
            p = os.path.expanduser(t)
            if not os.path.isabs(p):
                base = Gio.File.new_for_uri(self.tab.uri).get_path() or GLib.get_home_dir()
                p = os.path.join(base, p)
            uri = GLib.filename_to_uri(os.path.normpath(p), None)
        self.title_stack.set_visible_child_name("title")
        self.tab.browse(uri)
        self.tab.view.grab_focus()

    def _entry_key(self, e, ev):
        if ev.keyval == Gdk.KEY_Escape:
            self.title_stack.set_visible_child_name("title")
            self.tab.view.grab_focus()
            return True
        if ev.keyval == Gdk.KEY_Tab and len(self.comp_store):
            t = e.get_text().casefold()
            hit = [r[0] for r in self.comp_store if r[0].casefold().startswith(t)]
            if hit:
                c = os.path.commonprefix(hit)
                e.set_text(c if len(c) > len(t) else hit[0])
                e.set_position(-1)
            return True
        return False

    # ------------------------------------------------------------ search
    def do_search(self):
        self.search_stack.set_visible_child_name("entry")
        self.searcher.grab_focus()

    def _query(self):
        q = self.tab.query
        base = q or model.SearchQuery(root=self._search_root(self.tab), case=settings["search_case"],
                                      regex=settings["search_regex"], hidden=settings["show_hidden"])
        base.text = self.searcher.get_text().strip()
        return base

    def _search_root(self, tab):
        u = tab.uri
        return u if model.is_real(u) else GLib.filename_to_uri(GLib.get_home_dir(), None)

    def _search_changed(self, *_a):
        t, q = self.searcher.get_text().strip(), self.tab.query
        if t or q is not None and q.content:
            if q is None or q.text != t:
                self._search_now()
        elif q is not None:
            self.tab.leave_search()
            self.do_search()

    def _search_now(self):
        q = self._query()
        if q.text or q.content:
            self.tab.search(q)

    def _search_stop(self):
        if self.tab.query is not None:
            self.tab.leave_search()
        self.sync_search(self.tab)
        self.tab.view.grab_focus()

    def _search_blur(self, *_a):
        if not self.searcher.get_text() and self.tab.query is None:
            self.search_stack.set_visible_child_name("button")
        return False

    def sync_search(self, tab):
        """The search field shows what belongs to the tab"""
        if tab is self.tab:
            q = tab.query
            self.searcher.handler_block_by_func(self._search_changed)
            self.searcher.set_text(q.text if q else "")
            self.searcher.handler_unblock_by_func(self._search_changed)
            self.search_stack.set_visible_child_name("entry" if q else "button")

    def search_bar(self, tab):
        """Options above the search results"""
        q = tab.query
        box = css(Gtk.Box(spacing=8), "mf-bar")
        box.pack_start(label(_("Search in:"), "mf-dim"), False, False, 0)
        scope = css(Gtk.Box(), "mf-seg")
        home = GLib.filename_to_uri(GLib.get_home_dir(), None)
        roots = [(self._search_root(tab), model.location_title(self._search_root(tab)))]
        for u, n in ((home, _("Home folder")), ("file:///", _("File system"))):
            if u != roots[0][0]:
                roots.append((u, n))
        first = None
        for u, n in roots:
            r = Gtk.RadioButton.new_with_label_from_widget(first, n)
            first = first or r
            r.set_mode(False)
            r.get_child().set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            r.get_child().set_max_width_chars(16)
            r.set_active(u == q.root)
            r.connect("toggled", lambda b, x=u: b.get_active() and (setattr(q, "root", x), tab.search(q)))
            scope.pack_start(r, False, False, 0)
        box.pack_start(scope, False, False, 0)
        content = Gtk.Entry(placeholder_text=_("Text in the file"), text=q.content, width_chars=14)
        content.connect("activate", lambda e: (setattr(q, "content", e.get_text()), tab.search(q)))
        box.pack_start(content, True, True, 0)

        def combo(values, cur, fn):
            c = Gtk.ComboBoxText()
            for k, n in values:
                c.append(str(k), n)
            c.set_active_id(str(cur))
            c.connect("changed", lambda w: fn(w.get_active_id()))
            box.pack_start(c, False, False, 0)
        combo([("any", _("All types")), ("folder", _("Folders")), ("document", _("Documents")), ("image", _("Pictures")),
               ("video", _("Videos")), ("audio", _("Music"))], q.kind,
              lambda k: (setattr(q, "kind", k), tab.search(q)))

        def since(k):
            q.days = int(k)
            q.since = time.time() - q.days * 86400 if q.days else 0
            tab.search(q)
        combo([(0, _("Any time")), (1, _("Last 24 hours")), (7, _("Last week")), (31, _("Last month")),
               (365, _("Last year"))], q.days, since)

        def options(b):
            m = Gtk.Menu()
            for text, attr, store in ((_("Search subfolders"), "recursive", None),
                                      (_("Hidden files too"), "hidden", None),
                                      (_("Match upper and lower case"), "case", "search_case"),
                                      (_("Regular expressions"), "regex", "search_regex")):
                i = Gtk.CheckMenuItem(label=text, active=getattr(q, attr))

                def tog(w, a=attr, s=store):
                    setattr(q, a, w.get_active())
                    if s:
                        settings[s] = w.get_active()
                    tab.search(q)
                i.connect("toggled", tog)
                m.append(i)
            self._pop(b, m)
        o = icon_button("sliders", _("Search options"))
        o.connect("clicked", options)
        box.pack_start(o, False, False, 0)
        return box

    # ------------------------------------------------------------ keyboard and mouse
    def _key(self, _w, ev):
        f = self.get_focus()
        K = Gdk
        mods = ev.state & (K.ModifierType.CONTROL_MASK | K.ModifierType.SHIFT_MASK | K.ModifierType.MOD1_MASK |
                           K.ModifierType.SUPER_MASK)
        self._alt = ev.keyval in (K.KEY_Alt_L,) and not mods
        typing = isinstance(f, (Gtk.Entry, Gtk.TextView))
        if typing:
            if f.event(ev):
                return True
            if not mods & (K.ModifierType.CONTROL_MASK | K.ModifierType.MOD1_MASK) and ev.keyval < 0xff00:
                return True
            if ev.keyval in (K.KEY_BackSpace, K.KEY_Delete, K.KEY_KP_Delete, K.KEY_F2):
                return True
        if ev.keyval == K.KEY_Escape:
            if self.tab.query is not None:
                self._search_stop()
            elif self.app.cut_uris:
                self.app.clear_cut()
            else:
                self.tab.view.unselect()
            return True
        if ev.keyval in (K.KEY_Return, K.KEY_KP_Enter) and not mods and not typing and self._in_view(f):
            if self.tab.selected():
                self.run("open")
                return True
        kv = Gdk.keyval_to_lower(ev.keyval)
        if kv == K.KEY_ISO_Left_Tab:
            kv = K.KEY_Tab
        if kv == K.KEY_space and not (mods == 0 and self._in_view(f)):
            return False
        km = keymap()
        name = km.get((kv, int(mods)))
        if name is None and mods & K.ModifierType.SHIFT_MASK:
            if ev.keyval < 0xff00 and not chr(Gdk.keyval_to_unicode(kv) or 32).isalpha():
                name = km.get((kv, int(mods & ~K.ModifierType.SHIFT_MASK)))       # + and ? need Shift
        if name in ("up", "trash", "quick", "delete") and not self._in_view(f):
            return False
        if name and self.enabled(name):
            self.run(name)
            return True
        if mods & K.ModifierType.MOD1_MASK and K.KEY_1 <= ev.keyval <= K.KEY_9:
            n = ev.keyval - K.KEY_1
            if n < len(self.pane.tabs):
                self.pane.show_tab(self.pane.tabs[n])
            return True
        if ev.keyval == K.KEY_Menu or ev.keyval == K.KEY_F10 and mods & K.ModifierType.SHIFT_MASK:
            self.context_menu(self.tab, ev)
            return True
        if self._in_view(f) and not mods & ~K.ModifierType.SHIFT_MASK:
            u = Gdk.keyval_to_unicode(ev.keyval)
            ch = chr(u) if u else ""
            if ch in ("~", "/"):
                self.do_location()
                self.entry.set_text("~/" if ch == "~" else "/")
                self.entry.set_position(-1)
                return True
            if ch and ch.isprintable() and ch != " " or ch == " " and self.tab._type[0] and \
                    now() - self.tab._type[1] < 1:
                self.tab.type_ahead(ch)
                return True
        return False

    def _in_view(self, f):
        return f is None or self.tab is not None and self.tab.view is not None and \
            (f is self.tab.view.root or f.is_ancestor(self.tab.view.root)) and not isinstance(f, (Gtk.Button, Gtk.TextView))

    def _key_release(self, _w, ev):
        """The Alt key alone shows the menu bar for a moment"""
        if ev.keyval == Gdk.KEY_Alt_L and self._alt and not settings["menubar"]:
            self._show_menubar(not self.menubar.get_visible())
        self._alt = False
        return False

    def _extra_buttons(self, _w, ev):
        if ev.button in (8, 9) and ev.type == Gdk.EventType.BUTTON_PRESS:
            self.run("back" if ev.button == 8 else "forward")
            return True
        return False

    # ------------------------------------------------------------ actions
    def enabled(self, name):
        t = self.tab
        s = t.selected()
        one = s[0] if len(s) == 1 else None
        trash = t.uri.startswith(model.TRASH)
        real = all(model.is_real(i.target_uri) for i in s) and not trash
        if name in ("cut", "trash", "delete"):
            return bool(s) and (real or name == "delete" and trash) and not (name == "cut" and trash)
        if name in ("copy", "quick", "open", "duplicate", "link", "compress", "copy_path", "group_folder", "copy_other",
                    "move_other", "copy_to", "move_to", "star"):
            if name in ("group_folder", "duplicate", "link") and not t.writable or \
                    name in ("copy_other", "move_other") and not (self.other and self.other.tab.writable):
                return False
            return bool(s) and (real or name in ("quick", "copy_path") or name == "open" and not trash)
        if name in ("new_folder", "new_file"):
            return t.writable
        if name in ("paste", "paste_link"):
            return t.writable
        if name == "paste_into":
            return bool(one and one.is_dir and real)
        if name == "rename":
            return t.can_rename(s)
        if name in ("open_tab", "open_window", "open_other_pane"):
            return bool(s) and all(i.is_dir for i in s) and not trash
        if name in ("extract_here", "extract_to"):
            return bool(s) and real and all(self.app.is_archive(i) for i in s)
        if name == "open_folder":
            return bool(one)
        if name == "restore":
            return t.uri == model.TRASH and bool(s)        # only whole items, not parts of a folder in the trash
        if name in ("undo", "redo"):
            return bool(getattr(ops.manager, name + "_stack")) and not ops.manager.jobs
        if name == "back":
            return bool(t.back) or t.query is not None
        if name == "forward":
            return bool(t.forward)
        if name in ("terminal", "admin", "in_nemo", "copy_folder_path"):
            return t.uri.startswith("file:")
        if name in ("same_pane", "switch_pane"):
            return len(self.panes) > 1
        if name == "bookmark":
            u = self._bookmark_uri()
            return model.is_real(u) or bookmarks().has(u)
        if name == "reopen_tab":
            return bool(self.pane.closed)
        return True

    def text(self, name):
        s = self.tab.selected()
        if name in ("undo", "redo"):
            st = getattr(ops.manager, name + "_stack")
            base = _(ACTIONS[name][0])
            return "%s: %s" % (base, st[-1][0]) if st else base
        if name == "rename" and len(s) > 1:
            return ngettext("Rename %d item …", "Rename %d items …", len(s))
        if name == "star" and s and s[0].target_uri in model.starred().uris():
            return _("Remove star")
        if name == "bookmark" and bookmarks().has(self._bookmark_uri()):
            return _("Remove from sidebar")
        if name == "copy_folder_path":
            return _("Copy path")
        return _(ACTIONS[name][0])

    def run(self, name):
        if name.startswith("view_"):
            self.tab.set_view(name[5:])
        elif name in CHECKS:
            settings[CHECKS[name]] = not settings[CHECKS[name]]
        elif name.startswith("go_"):
            self.tab.browse({"trash": model.TRASH, "computer": model.COMPUTER, "network": model.NETWORK,
                             "recent": model.RECENT, "starred": model.STARRED}[name[3:]])
        elif hasattr(self, "do_" + name):
            getattr(self, "do_" + name)()
        else:
            getattr(self.app, "act_" + name)(self, self.tab)

    def do_new_window(self):
        self.app.new_window(self.tab.uri)

    def do_new_tab(self):
        self.pane.add_tab(self.tab.uri)

    def do_close_tab(self):
        self.pane.close_tab(self.tab)

    def do_reopen_tab(self):
        self.pane.add_tab(self.pane.closed.pop())

    def do_close_window(self):
        self.close()

    def do_quit(self):
        for w in list(self.app.get_windows()):
            w.close()

    def do_back(self):
        if self.tab.query is not None:
            self._search_stop()
        else:
            self.tab.go(-1)

    def do_forward(self):
        self.tab.go(1)

    def do_up(self):
        self.tab.up()

    def do_home(self):
        self.tab.browse(GLib.filename_to_uri(GLib.get_home_dir(), None))

    def do_reload(self):
        self.tab.reload()

    def do_zoom_in(self):
        self.tab.zoom(1)

    def do_zoom_out(self):
        self.tab.zoom(-1)

    def do_zoom_reset(self):
        self.tab.zoom(0)

    def do_tree(self):
        settings["sidebar_mode"] = "places" if settings["sidebar_mode"] == "tree" else "tree"
        if not settings["sidebar"]:
            settings["sidebar"] = True

    def do_reverse(self):
        s, r = self.tab.sorting()
        self.tab.sort_by(s, not r)

    def do_reset_view(self):
        self.tab.reset_view()

    def do_dual(self):
        if len(self.panes) > 1:
            self.close_pane(next(p for p in self.panes if p is not self.pane))
            return
        p = Pane(self)
        self.panes.append(p)
        if self.paned.get_child1() is None:
            self.paned.pack1(p, True, False)
        else:
            self.paned.pack2(p, True, False)
        a = self.paned.get_allocation()
        self.paned.set_position((a.height if settings["dual_vertical"] else a.width) // 2)
        p.add_tab(self.tab.uri)
        for q in self.panes:
            q.update()
        self.pane = None
        self.set_active_pane(p)
        GLib.idle_add(lambda: p.tab.view.grab_focus() and False)

    def close_pane(self, p):
        self.panes.remove(p)
        p.close_all()
        p.destroy()
        rest = self.panes[0]
        self.pane = None
        self.set_active_pane(rest)
        rest.get_style_context().remove_class("mf-active")
        rest.update()
        rest.tab.view.grab_focus()

    @property
    def other(self):
        return next((p for p in self.panes if p is not self.pane), None)

    def do_switch_pane(self):
        o = self.other
        self.set_active_pane(o)
        o.tab.view.grab_focus()

    def do_same_pane(self):
        self.other.tab.browse(self.tab.uri)

    def do_fullscreen(self):
        self.unfullscreen() if self._fs else self.fullscreen()

    def do_next_tab(self, d=1):
        t = self.pane.tabs
        self.pane.show_tab(t[(t.index(self.tab) + d) % len(t)])

    def do_prev_tab(self):
        self.do_next_tab(-1)

    def do_quick(self):
        if self.quickwin and self.quickwin.get_visible():
            self.quickwin.close()
            return
        s = self.tab.selected()
        if s:
            self.quickwin = QuickPreview(self)
            self.quickwin.connect("destroy", lambda *_a: setattr(self, "quickwin", None))
            self.quickwin.show_items(s)
            self.quickwin.present()

    def do_select_all(self):
        self.tab.select([i.uri for i in self.tab.view.items], scroll=False)

    def do_invert(self):
        sel = {i.uri for i in self.tab.selected()}
        self.tab.select([i.uri for i in self.tab.view.items if i.uri not in sel], scroll=False)

    def do_rename(self):
        s = self.tab.selected()
        if len(s) > 1:
            BulkRename(self, s).show_all()
        else:
            self.tab.start_rename()

    def _bookmark_uri(self):
        s = self.tab.selected()
        return s[0].target_uri if len(s) == 1 and s[0].is_dir else self.tab.uri

    def do_bookmark(self):
        u = self._bookmark_uri()
        if bookmarks().has(u):
            bookmarks().remove(u)
        else:
            bookmarks().add(u)

    def do_copy_folder_path(self):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(Gio.File.new_for_uri(self.tab.uri).get_parse_name(), -1)

    # ------------------------------------------------------------ menus
    def _item(self, text, fn, sensitive=True, icon=None):
        if icon:
            i = Gtk.MenuItem(sensitive=sensitive)
            h = Gtk.Box(spacing=8)
            im = Gtk.Image.new_from_gicon(icon, Gtk.IconSize.MENU)
            im.set_pixel_size(16)
            h.pack_start(im, False, False, 0)
            h.pack_start(label(text), True, True, 0)
            i.add(h)
        else:
            i = Gtk.MenuItem(label=text, sensitive=sensitive)
        i.connect("activate", lambda *_a: fn())
        return i

    def _sub(self, text, menu):
        i = Gtk.MenuItem(label=text)
        i.set_submenu(menu)
        return i

    def _tool(self, name):
        """One icon of the row at the top of the context menu"""
        i = css(Gtk.MenuItem(sensitive=self.enabled(name)), "mf-tool")
        i.add(Gtk.Image(icon_name="monterra-files-%s-symbolic" % TOOLS[name], pixel_size=18))
        text = self.text(name).rstrip(" …")
        i.get_accessible().set_name(text)
        acc = ACTIONS[name][1]
        i.set_tooltip_text("%s (%s)" % (text, Gtk.accelerator_get_label(*Gtk.accelerator_parse(acc[0]))) if acc else text)
        i.connect("activate", lambda *_a: self.run(name))
        return i

    def _fill(self, menu, spec):
        """spec: action names, None = line, (action name, other text), (text, spec or Menu), finished menu items,
        list of action names = one row of icons; unavailable ones are left out, except in rows"""
        sep = False
        row = any(isinstance(e, list) for e in spec)
        for e in spec:
            if e is None:
                sep = bool(menu.get_children())
                continue
            if isinstance(e, list):
                for n, name in enumerate(e):
                    menu.attach(self._tool(name), n, n + 1, 0, 1)
                continue
            text = None
            if isinstance(e, tuple) and isinstance(e[1], str):
                e, text = e
            if isinstance(e, str):
                must = e.endswith("!")          # also shown when not available
                e = e.rstrip("!")
                ok = self.enabled(e)
                if not ok and not must:
                    continue
                if e in CHECKS or e in ("dual", "tree", "reverse") or e.startswith("view_"):
                    on = settings[CHECKS[e]] if e in CHECKS else len(self.panes) > 1 if e == "dual" else \
                        settings["sidebar_mode"] == "tree" if e == "tree" else self.tab.sorting()[1] if e == "reverse" \
                        else self.tab.view_name == e[5:]
                    i = Gtk.CheckMenuItem(label=self.text(e), active=on)
                    i.set_draw_as_radio(e.startswith("view_"))
                else:
                    i = Gtk.MenuItem(label=text or self.text(e), sensitive=ok)
                i.connect("activate", lambda _i, n=e: self.run(n))
                acc = ACTIONS.get(e, ("", []))[1]
                if acc:
                    k, mo = Gtk.accelerator_parse(acc[0])
                    if row:             # GTK would add the width of the shortcuts to every icon of the row
                        h, t = Gtk.Box(spacing=26), i.get_child().get_text()
                        i.remove(i.get_child())
                        h.pack_start(label(t), True, True, 0)
                        h.pack_end(label(Gtk.accelerator_get_label(k, mo), "mf-accel"), False, False, 0)
                        i.add(h)
                        i.get_accessible().set_name(t)
                    else:
                        i.get_child().set_accel(k, mo)
            elif isinstance(e, tuple):
                sub = e[1] if isinstance(e[1], Gtk.Menu) else self._fill(Gtk.Menu(), e[1])
                if not sub.get_children():
                    continue
                i = self._sub(e[0], sub)
            else:
                i = e
            if sep:
                menu.append(Gtk.SeparatorMenuItem())
                sep = False
            menu.append(i)
        return menu

    def _pop(self, widget, menu, ev=None):
        menu.show_all()
        tidy(menu)
        menu.attach_to_widget(widget if widget is not None else self, None)
        menu.connect("selection-done", lambda m: GLib.timeout_add(1000, lambda: m.destroy() and False))
        self._menu = menu
        if ev is not None:
            menu.popup_at_pointer(ev)
        else:
            menu.popup_at_widget(widget, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, Gtk.get_current_event())

    def view_popup(self):
        return self._fill(Gtk.Menu(), ["view_" + k for k, _n in VIEWS])

    def sort_menu(self):
        m = Gtk.Menu()
        by, s = self.tab.grouping(), self.tab.sorting()[0]
        g = Gtk.Menu()
        for k, n in model.GROUPS:
            i = Gtk.CheckMenuItem(label=_(n), active=k == by, draw_as_radio=True)
            i.connect("activate", lambda _i, x=k: self.tab.group_by(x))
            g.append(i)
        sorts = []
        extra = [("trashed", "Trashed on")] if self.tab.uri == model.TRASH else []
        for k, n in model.SORTS + extra:
            i = Gtk.CheckMenuItem(label=_(n), active=k == s, draw_as_radio=True)
            i.connect("activate", lambda _i, x=k: self.tab.sort_by(x, False if x != s else None))
            sorts.append(i)
        head = css(Gtk.MenuItem(label=_("Sort by"), sensitive=False), "mf-menu-title")
        return self._fill(m, [(_("Group by"), g), None, head] + sorts +
                          [None, "reverse", "folders_first", "favorites_first"])

    def tags_menu(self):
        m = Gtk.Menu()
        items = self.tab.selected()
        for k, c, _n in TAGS:
            i = Gtk.CheckMenuItem(active=bool(items) and all(x.tag == k for x in items), draw_as_radio=True)
            h = Gtk.Box(spacing=8)
            d = label("●")
            d.set_markup('<span foreground="%s">●</span>' % c)
            h.pack_start(d, False, False, 0)
            h.pack_start(label(tag_name(k)), True, True, 0)
            i.add(h)
            i.connect("activate", lambda _i, x=k: self.tab.toggle_tag(x))
            m.append(i)
        return m

    def _tag_item(self):
        """Row of coloured dots inside the context menu"""
        i = Gtk.MenuItem()
        row = TagRow(self.tab)
        row.items = self.tab.selected()
        i.add(row)
        css(i, "mf-tagitem")

        def rel(_w, ev):
            for key, d in row.buttons.items():
                p = d.get_parent()
                x, _y = i.translate_coordinates(p, int(ev.x), int(ev.y))
                if 0 <= x < p.get_allocated_width():
                    self.tab.toggle_tag(key)
            self._menu.deactivate()
            return True
        i.connect("button-release-event", rel)
        return i

    def share_menu(self):
        m = Gtk.Menu()
        paths = [i.path for i in self.tab.selected()]
        for name, argv in self.app.share_targets(paths):
            m.append(self._item(name, lambda a=argv: spawn(a, parent=self)))
        return self._fill(m, [None, "copy_path", "compress"])

    def _open_with(self, items):
        m = Gtk.Menu()
        apps = self.app.apps_for(items)
        for a in apps:
            m.append(self._item(a.get_display_name(), lambda x=a: self.app.launch(x, items, self), icon=a.get_icon()))
        return self._fill(m, [None, "open_with"])

    def _new_document(self):
        def build(entries):
            m = Gtk.Menu()
            for n, p in entries:
                if isinstance(p, list):
                    m.append(self._sub(n, build(p)))
                else:
                    ic = Gio.content_type_get_icon(Gio.content_type_guess(p, None)[0])
                    m.append(self._item(os.path.splitext(n)[0], lambda x=p: self.app.new_from_template(self.tab, x), icon=ic))
            return m
        return self._fill(build(nemoext.templates()), [None, "new_file"])

    def _scripts(self):
        def build(entries):
            m = Gtk.Menu()
            for n, p in entries:
                m.append(self._sub(n, build(p)) if isinstance(p, list) else self._item(
                    n, lambda x=p: nemoext.run_script(x, self.tab.selected(), self.tab.uri, self)))
            return m
        s = nemoext.scripts()
        if not s:
            return None
        m = build(s)
        d = nemoext.script_dir()
        return self._fill(m, [None, self._item(_("Open scripts folder"), lambda: self.tab.browse(
            GLib.filename_to_uri(d, None)))])

    def _dest_menu(self, move):
        """Copy to / move to"""
        m = Gtk.Menu()
        seen = {self.tab.uri}
        lst = [GLib.filename_to_uri(GLib.get_home_dir(), None)]
        lst += [GLib.filename_to_uri(p, None) for p in (xdg_dir(d) for _k, d, _n in XDG) if p]
        lst += [None] + [u for u, _n in bookmarks().list] + [None] + settings["recent_dests"]
        spec = ["move_other" if move else "copy_other", None]
        for u in lst:
            if u is None:
                spec.append(None)
            elif u not in seen:
                seen.add(u)
                spec.append(self._item(model.location_title(u), lambda x=u: self.app.transfer_to(self.tab, x, move)))
        return self._fill(m, spec + [None, "move_to" if move else "copy_to"])

    def _actions(self):
        """Nemo actions for the menu, and those that stand in for an own entry which is not available here: {name: item}"""
        def plain(s):
            return re.sub(r"[_.…\s]", "", s).casefold()
        t = self.tab
        folder_only = not t.selected() or len(t.selected()) == 1 and t.selected()[0].is_dir
        own = {plain(self.text(n)): n for n in ("compress", "extract_here", "extract_to", "terminal", "admin")}
        here = {"compress": self.app.has_program("file-roller"), "terminal": folder_only, "admin": folder_only}
        out, instead = [], {}
        if t.query is None or t.selected():
            folder = Gio.File.new_for_uri(t.uri).get_path() or ""
            s = t.selected()
            for a in nemoext.actions.matching(s, t.uri):
                name = own.get(plain(a.title(s, folder)))
                if name and here.get(name, self.enabled(name)):
                    continue                # the menu has the same already
                i = self._item(a.title(s, folder), lambda x=a: x.run(s, t.uri, self),
                               icon=Gio.ThemedIcon.new(a.icon) if a.icon and not os.path.isabs(a.icon) else None)
                if a.comment:
                    i.set_tooltip_text(a.comment)
                if name:
                    instead[name] = i
                else:
                    out.append(i)
        return [(_("Actions"), out)] if len(out) > 2 else out, instead

    def context_menu(self, tab, ev):
        s = tab.selected()
        trash = tab.uri.startswith(model.TRASH)
        if trash:
            spec = ["restore", "delete", None, "properties"] if s else \
                [self._item(_("Empty trash"), lambda: self.run("empty_trash"), bool(tab.directory.items)),
                 None, "properties"]
        elif s:
            dirs = all(i.is_dir for i in s)
            one = dirs and len(s) == 1
            spec = [["cut", "copy"] + (["paste_into"] if one else []) + ["rename", "trash"], None, "open"]
            if not dirs:
                spec.append((_("Open with"), self._open_with(s)))
            else:
                places = [("open_tab", _("New tab")), ("open_window", _("New window")), ("open_other_pane", _("Other pane"))]
                if one and s[0].path:
                    places += [None, self._item(_("Administrator window"), lambda: self.app.open_admin(s[0].target_uri, self))]
                spec.append((_("Open in"), places))
            if tab.query is not None or not model.is_real(tab.uri):
                spec.append("open_folder")
            spec.append("quick")
            if one and s[0].path:
                spec.append(self._item(_("Open in terminal"), lambda: self.app.open_terminal(s[0].target_uri, self)))
            elif len(s) == 1 and self.app.runnable(s[0]):
                spec.append(self._item(_("Run in terminal"), lambda: self.app.run_in_terminal(s[0].path, self)))
            acts, instead = self._actions()
            spec += [None] + [instead.get(n, n) for n in ("extract_here", "extract_to")] + [None, self._tag_item()]
            sort = ["star"] if model.starred().x else []
            if one:
                sort.append("bookmark")
            sort.append("group_folder")
            if dirs and all(model.is_real(i.target_uri) for i in s):
                sort += [None, (_("Folder colour"), self._folder_colors(s))]
            edit = ["duplicate", "link", instead.get("compress", "compress"), None, (_("Copy to"), self._dest_menu(False)),
                    (_("Move to"), self._dest_menu(True)), None]
            if settings["show_delete"]:
                edit.append("delete")
            spec += [None, (_("Edit"), edit), (_("Organise"), sort), (_("Share"), self.share_menu()), None]
            spec += acts
            sc = self._scripts()
            if sc:
                spec.append((_("Scripts"), sc))
            spec += [None, "properties"]
        else:
            spec = ["new_folder"]
            if self.enabled("new_file"):
                spec.append((_("New document"), self._new_document()))
            spec += [None, "paste!" if tab.writable else "paste", "paste_link", None,
                     (_("View"), ["view_" + k for k, _n in VIEWS]), (_("Group and sort"), self.sort_menu()), "hidden", None]
            acts, instead = self._actions()
            spec += acts + list(instead.values())
            sc = self._scripts()
            if sc:
                spec.append((_("Scripts"), sc))
            spec += ["terminal", "admin", None, "properties"]
        m = self._fill(Gtk.Menu(), spec)
        if ev is not None and ev.type == Gdk.EventType.KEY_PRESS:
            m.show_all()
            tidy(m)
            m.attach_to_widget(self, None)
            self._menu = m
            if s and tab.view_name in ("grid", "compact"):
                r = Gdk.Rectangle()
                r.x, r.y, r.width, r.height = tab.view.item_rect(s[0].uri)[:4]
                m.popup_at_rect(tab.view.get_window(), r, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, ev)
            else:
                m.popup_at_widget(tab.view.root, Gdk.Gravity.CENTER, Gdk.Gravity.NORTH_WEST, ev)
        else:
            self._pop(None, m, ev)

    def _folder_colors(self, items):
        m = Gtk.Menu()
        for name, color, theme in self.app.folder_colors():
            i = Gtk.MenuItem()
            h = Gtk.Box(spacing=8)
            d = label("")
            d.set_markup('<span foreground="%s">●</span>' % color)
            h.pack_start(d, False, False, 0)
            h.pack_start(label(_(name)), True, True, 0)
            i.add(h)
            i.connect("activate", lambda _i, t=theme: self.app.color_folders(items, t))
            m.append(i)
        return self._fill(m, [None, self._item(_("Default"), lambda: self.app.color_folders(items, None))])

    SPEC = {
        "File": ["new_window", "new_tab", "new_folder!", ("New document", "_new_document"), None, "open", "open_tab",
                 "quick", None, "connect", None, "properties", "empty_trash", None, "close_tab", "reopen_tab",
                 "close_window"],
        "Edit": ["undo!", "redo!", None, "cut!", "copy!", "paste!", "paste_link", "copy_path", None, "rename!", "duplicate",
                 "link", ("Copy to", "_copy_menu"), ("Move to", "_move_menu"), "compress", "group_folder", None, "trash!",
                 "delete", "restore", None, "select_all", "select_pattern", "invert", None, "preferences"],
        "View": ["view_grid", "view_list", "view_compact", "view_columns", "view_gallery", None,
                 ("Group and sort", "sort_menu"), "hidden", "item_info", None, "sidebar", "tree", "preview", "pathbar",
                 "statusbar", "menubar", None, "dual", "same_pane", None, "zoom_in", "zoom_out", "zoom_reset", None,
                 "reset_view", "reload", "fullscreen"],
        "Go": ["back!", "forward!", "up", None, "home", "go_recent", "go_starred", "go_computer", "go_network", "go_trash",
               None, "location", "search", None, "terminal", "admin", "in_nemo"],
        "Help": ["shortcuts", "about"],
    }

    def _copy_menu(self):
        return self._dest_menu(False) if self.enabled("copy_to") else Gtk.Menu()

    def _move_menu(self):
        return self._dest_menu(True) if self.enabled("move_to") else Gtk.Menu()

    def _spec(self, name):
        out = []
        for e in self.SPEC[name]:
            if isinstance(e, tuple):
                if e[1] == "_new_document" and not self.enabled("new_file"):
                    continue
                e = (_(e[0]), getattr(self, e[1])())
            out.append(e)
        return out

    def main_menu(self):
        """The ••• button"""
        m = Gtk.Menu()
        return self._fill(m, ["undo", "redo", None, "new_folder", "group_folder", "new_tab", "new_window", None, "paste",
                              "select_all", None, "dual", "preview", "hidden", None] +
                          [(_(n), self._spec(n)) for n in ("File", "Edit", "View", "Go")] +
                          [None, "connect", "preferences", "shortcuts", "about"])

    def _show_menubar(self, on):
        if on and not self.menubar.get_children():
            for n in self.SPEC:
                i = Gtk.MenuItem(label=_(n))
                i.set_submenu(Gtk.Menu())
                i.get_submenu().append(Gtk.MenuItem(label="…"))
                i.connect("select", self._menubar_open, n)
                self.menubar.append(i)
                i.show_all()
        self.menubar.set_visible(on)

    def _menubar_open(self, i, n):
        m = i.get_submenu()
        for c in m.get_children():
            m.remove(c)
        tidy(self._fill(m, self._spec(n)))
        m.show_all()
        if not getattr(m, "hooked", False):
            m.hooked = True
            m.connect("hide", lambda *_a: settings["menubar"] or GLib.timeout_add(
                300, lambda: self.menubar.get_selected_item() is None and self._show_menubar(settings["menubar"]) and False))

    # ------------------------------------------------------------ short messages
    def toast(self, text, button=None, fn=None):
        clear(self.toast_box)
        self.toast_box.pack_start(label(text, ellipsize=Pango.EllipsizeMode.MIDDLE), False, False, 0)
        if button:
            b = css(Gtk.Button(label=button, relief=Gtk.ReliefStyle.NONE, focus_on_click=False), "mf-link")
            b.connect("clicked", lambda *_a: (self.toast_rev.set_reveal_child(False), fn()))
            self.toast_box.pack_start(b, False, False, 0)
        self.toast_rev.show_all()
        self.toast_rev.set_reveal_child(True)
        if self._toast_t:
            GLib.source_remove(self._toast_t)

        def hide():
            self._toast_t = 0
            self.toast_rev.set_reveal_child(False)
            return False
        self._toast_t = GLib.timeout_add(5000 if button else 3500, hide)
