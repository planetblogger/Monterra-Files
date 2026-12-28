# Monterra Files – transparent menus
# License: GPL-3.0-or-later
#
# All menus of the program get the background colour of the theme, a little transparent. The
# Cinnamon extension blurs what lies behind; without it the menus stay opaque.
from .base import Gdk, Gio, GLib, Gtk, settings

BLUR = "monterra-files-blur@monterra"


class MenuGlass:
    def __init__(self):
        self.css = Gtk.CssProvider()
        self.on = False
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.cinnamon = None
        src = Gio.SettingsSchemaSource.get_default()
        if src and src.lookup("org.cinnamon", True):
            self.cinnamon = Gio.Settings.new("org.cinnamon")
            self.cinnamon.connect("changed::enabled-extensions", self.update)
        gs = Gtk.Settings.get_default()
        for p in ("gtk-theme-name", "gtk-application-prefer-dark-theme"):
            gs.connect("notify::" + p, lambda *_a: GLib.idle_add(self.update))
        settings.listen(lambda key: self.update() if key == "glass_menu" else None)
        self.update()

    def possible(self):
        return self.cinnamon is not None and BLUR in self.cinnamon.get_strv("enabled-extensions")

    def update(self, *_a):
        """The theme decides on the colour, the setting on the strength"""
        self.css.load_from_data(b"")
        self.on = False
        part = min(90, settings["glass_menu"]) / 100
        if part > 0 and self.possible():
            c = self.color()
            if c.alpha > 0.5:           # otherwise the theme draws its menus in another way
                self.on = True
                self.css.load_from_data(("menu, .csd menu { background-color: rgba(%d, %d, %d, %.3f); }" % (
                    round(c.red * 255), round(c.green * 255), round(c.blue * 255), c.alpha * (1 - part))).encode())
        return False

    @staticmethod
    def color():
        m = Gtk.Menu()
        c = m.get_style_context().get_property("background-color", Gtk.StateFlags.NORMAL)
        m.destroy()
        return c
