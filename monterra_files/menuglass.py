# Monterra Files – transparent menus with blur
# License: GPL-3.0-or-later
#
# All menus of the program get the background colour of the theme, a little transparent. What lies
# behind is blurred by the program itself in X11 sessions, and by the Cinnamon extension under
# Wayland. Where neither is possible the menus stay as they are.
from gi.repository import GObject

from .backdrop import Backdrop, blur, picture
from .base import Gdk, Gio, GLib, Gtk, rounded, settings

BLUR = "monterra-files-blur@monterra"
RADIUS = 13         # as in style.css


class MenuBackdrop(Backdrop):
    """What lies behind a menu: put together and blurred once, when it opens"""

    def __init__(self, win):            # no timer: a menu is only open for a moment
        self.win, self.pics = win, {}
        self.look()

    def later(self):
        pass

    def look(self):
        for key, raw, w, h in self.small():
            self.pics[key] = picture(blur(raw, w, h), w, h)


class MenuGlass:
    def __init__(self):
        self.css = Gtk.CssProvider()
        self.on = False
        self.backs = {}                 # window of an open menu -> what lies behind it
        screen = Gdk.Screen.get_default()
        Gtk.StyleContext.add_provider_for_screen(screen, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.x11 = Backdrop.possible(Gtk.Invisible())
        self.cinnamon = None
        src = Gio.SettingsSchemaSource.get_default()
        if not self.x11 and src and src.lookup("org.cinnamon", True):
            self.cinnamon = Gio.Settings.new("org.cinnamon")
            self.cinnamon.connect("changed::enabled-extensions", self.update)
        gs = Gtk.Settings.get_default()
        for p in ("gtk-theme-name", "gtk-application-prefer-dark-theme"):
            gs.connect("notify::" + p, lambda *_a: GLib.idle_add(self.update))
        screen.connect("composited-changed", self.update)
        settings.listen(lambda key: self.update() if key == "glass_menu" else None)
        if self.x11:
            GObject.add_emission_hook(Gtk.Menu, "map", self._map)
        self.update()

    def possible(self):
        screen = Gdk.Screen.get_default()
        if not screen.is_composited() or screen.get_rgba_visual() is None:
            return False
        return self.x11 or (self.cinnamon is not None and BLUR in self.cinnamon.get_strv("enabled-extensions"))

    def update(self, *_a):
        """The theme decides on the colour, the setting on the strength"""
        self.css.load_from_data(b"")
        self.on = False
        part = min(90, settings["glass_menu"]) / 100
        if part > 0 and self.possible():
            c = self.color()
            if c.alpha > 0.5:           # otherwise the theme draws its menus in another way
                self.on, self.rgb = True, (c.red, c.green, c.blue)
                self.css.load_from_data(("menu, .csd menu { background-color: rgba(%d, %d, %d, %.3f); }" % (
                    round(c.red * 255), round(c.green * 255), round(c.blue * 255), c.alpha * (1 - part))).encode())
        return False

    @staticmethod
    def color():
        m = Gtk.Menu()
        c = m.get_style_context().get_property("background-color", Gtk.StateFlags.NORMAL)
        m.destroy()
        return c

    # ------------------------------------------------------------ X11: the program blurs itself
    def _map(self, menu, *_a):
        if self.on and isinstance(menu, Gtk.Menu):      # “map” is a signal of all widgets
            win = menu.get_toplevel()
            if not hasattr(win, "mf_menu"):
                win.mf_menu = menu
                win.connect("draw", self._draw)
                win.connect("unmap", lambda w: self.backs.pop(w, None))
            self.backs[win] = None
        return True

    def _draw(self, win, cr):
        if win not in self.backs or not Gtk.cairo_should_draw_window(cr, win.get_window()):
            return False
        back = self.backs[win]
        if back is None:                # only now the position is certain
            back = self.backs[win] = MenuBackdrop(win)
        m = win.mf_menu
        x, y = m.translate_coordinates(win, 0, 0)
        w, h = m.get_allocated_width(), m.get_allocated_height()
        _ok, ox, oy = win.get_window().get_origin()
        cr.save()
        rounded(cr, x, y, w, h, RADIUS)
        cr.clip()
        if back.pics:
            back.paint(cr, ox, oy)
        else:                           # no desktop picture found: opaque, as without transparency
            cr.set_source_rgb(*self.rgb)
            cr.paint()
        cr.restore()
        return False
