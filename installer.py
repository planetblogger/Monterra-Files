#!/usr/bin/python3
# Monterra Files – graphical installer; the work is done by install.sh
# License: GPL-3.0-or-later
import os
import re
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from monterra_files import VERSION, base  # noqa: E402
from monterra_files.base import Gdk, GdkPixbuf, Gio, GLib, Gtk, css, is_dark, label, rounded  # noqa: E402

APP = os.path.expanduser("~/.local/share/monterra-files")
T = {
    "en": {"title": "Set up Monterra Files", "head": "Monterra Files",
           "text": "The file manager of the Monterra family – light, clear and with everything you know from Nemo.",
           "lang": "Language", "default": "Use as the default file manager",
           "default2": "Folders open with Monterra Files from now on. Nemo stays installed and keeps drawing the desktop; "
                       "you can switch back in the preferences at any time.",
           "install": "Install", "update": "Update", "remove": "Remove", "close": "Close", "start": "Open Monterra Files",
           "new": "Version %s – no password needed", "old": "Version %s is installed – this is version %s",
           "done": "Monterra Files is ready. You will find it in the menu under Accessories.",
           "removed": "Monterra Files has been removed. Nemo is the default file manager again.",
           "fail": "That did not work"},
    "de": {"title": "Monterra Files einrichten", "head": "Monterra Files",
           "text": "Der Dateimanager der Monterra-Familie – leicht, übersichtlich und mit allem, was du von Nemo kennst.",
           "lang": "Sprache", "default": "Als Standard-Dateimanager verwenden",
           "default2": "Ordner öffnen sich künftig mit Monterra Files. Nemo bleibt installiert und zeichnet weiter den "
                       "Schreibtisch; in den Einstellungen kannst du jederzeit zurückwechseln.",
           "install": "Installieren", "update": "Aktualisieren", "remove": "Entfernen", "close": "Schließen",
           "start": "Monterra Files öffnen", "new": "Version %s – ohne Passwort",
           "old": "Installiert ist Version %s – dies ist Version %s",
           "done": "Monterra Files ist bereit. Du findest es im Menü unter Zubehör.",
           "removed": "Monterra Files wurde entfernt. Nemo ist wieder der Standard-Dateimanager.",
           "fail": "Das hat nicht geklappt"},
    "es": {"title": "Configurar Monterra Files", "head": "Monterra Files",
           "text": "El gestor de archivos de la familia Monterra: ligero, claro y con todo lo que conoces de Nemo.",
           "lang": "Idioma", "default": "Usar como gestor de archivos predeterminado",
           "default2": "Las carpetas se abrirán con Monterra Files. Nemo sigue instalado y dibuja el escritorio; "
                       "puedes volver a él en las preferencias en cualquier momento.",
           "install": "Instalar", "update": "Actualizar", "remove": "Eliminar", "close": "Cerrar",
           "start": "Abrir Monterra Files", "new": "Versión %s, sin contraseña",
           "old": "Está instalada la versión %s; esta es la versión %s",
           "done": "Monterra Files está listo. Lo encontrarás en el menú, en Accesorios.",
           "removed": "Monterra Files se ha eliminado. Nemo vuelve a ser el gestor predeterminado.",
           "fail": "No ha funcionado"},
}
CSS = b"""
.mi-title { font-size: 22px; font-weight: 800; }
.mi-card { padding: 14px 16px; border-radius: 14px; background-color: alpha(@theme_fg_color, 0.05); }
"""


def installed():
    try:
        with open(os.path.join(APP, "monterra_files", "__init__.py"), encoding="utf-8") as f:
            return re.search(r'VERSION = "([^"]+)"', f.read()).group(1)
    except (OSError, AttributeError):
        return None


class Hero(Gtk.DrawingArea):
    def __init__(self, dark):
        super().__init__()
        self.set_size_request(600, 176)
        self.pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(HERE, "assets", "hero-%s.jpg" % ("dark" if dark else "light")))
        self.connect("draw", self._draw)

    def _draw(self, w, cr):
        f = w.get_allocated_width() / self.pb.get_width()
        rounded(cr, 0, 0, w.get_allocated_width(), w.get_allocated_height(), 16)
        cr.clip()
        cr.scale(f, f)
        Gdk.cairo_set_source_pixbuf(cr, self.pb, 0, 0)
        cr.paint()


class Installer(Gtk.Window):
    def __init__(self):
        super().__init__(resizable=False)
        css(self, "mf-window")
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_from_file(os.path.join(HERE, "icons", "monterra-files.svg"))
        self.hb = Gtk.HeaderBar(show_close_button=True)
        self.set_titlebar(self.hb)
        self.lang = base.LANG
        a = Gio.AppInfo.get_default_for_type("inode/directory", False)
        self.default = bool(a and a.get_id() == "monterra-files.desktop")
        self.connect("destroy", Gtk.main_quit)
        self.build()

    def build(self):
        t = T[self.lang]
        if self.get_child():
            self.remove(self.get_child())
        self.hb.set_title(t["title"])
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=24)
        b.set_margin_top(12)
        self.add(b)
        b.pack_start(Hero(is_dark(self)), False, False, 0)
        b.pack_start(label(t["head"], "mi-title", margin_top=6), False, False, 0)
        self.text = label(t["text"], wrap=True)
        self.text.set_max_width_chars(70)
        b.pack_start(self.text, False, False, 0)
        old = installed()
        self.info = label(t["old"] % (old, VERSION) if old else t["new"] % VERSION, "mf-dim")
        b.pack_start(self.info, False, False, 0)
        self.card = css(Gtk.Box(spacing=16), "mi-card")
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        v.pack_start(label(t["default"], "mf-bold"), False, False, 0)
        d = label(t["default2"], "mf-dim", wrap=True)
        d.set_max_width_chars(62)
        v.pack_start(d, False, False, 0)
        self.card.pack_start(v, True, True, 0)
        self.sw = Gtk.Switch(active=self.default, valign=Gtk.Align.CENTER)
        self.sw.connect("notify::active", lambda w, _p: setattr(self, "default", w.get_active()))
        self.card.pack_end(self.sw, False, False, 0)
        b.pack_start(self.card, False, False, 0)
        h = Gtk.Box(spacing=10, margin_top=8)
        c = Gtk.ComboBoxText(tooltip_text=t["lang"])
        for k, n in (("de", "Deutsch"), ("en", "English"), ("es", "Español")):
            c.append(k, n)
        c.set_active_id(self.lang)
        c.connect("changed", lambda w: (setattr(self, "lang", w.get_active_id()), GLib.idle_add(self.build)))
        h.pack_start(c, False, False, 0)
        self.go = css(Gtk.Button(label=t["update"] if old else t["install"]), "suggested-action")
        self.go.connect("clicked", lambda *_a: self.run("--text", "--yes", "--default=" + ("yes" if self.default else "no")))
        h.pack_end(self.go, False, False, 0)
        self.rm = Gtk.Button(label=t["remove"], sensitive=bool(old))
        self.rm.connect("clicked", lambda *_a: self.run("--remove"))
        h.pack_end(self.rm, False, False, 0)
        b.pack_start(h, False, False, 0)
        self.box = h
        self.show_all()
        return False

    def run(self, *args):
        self.box.set_sensitive(False)
        p = Gio.Subprocess.new(["bash", os.path.join(HERE, "install.sh"), "--lang=" + self.lang] + list(args),
                               Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)

        def done(q, res):
            t = T[self.lang]
            _ok, out, _err = q.communicate_utf8_finish(res)
            self.box.set_sensitive(True)
            self.card.hide()
            self.info.hide()
            good = q.get_exit_status() == 0
            rm = "--remove" in args
            self.text.set_text(t["removed" if rm else "done"] if good else t["fail"] + ":\n" + (out or ""))
            for w in self.box.get_children():
                self.box.remove(w)
            c = Gtk.Button(label=t["close"])
            c.connect("clicked", lambda *_a: self.destroy())
            self.box.pack_end(c, False, False, 0)
            if good and not rm:
                s = css(Gtk.Button(label=t["start"]), "suggested-action")
                s.connect("clicked", lambda *_a: (base.spawn([os.path.expanduser("~/.local/bin/monterra-files")]),
                                                  self.destroy()))
                self.box.pack_end(s, False, False, 0)
            self.box.show_all()
        p.communicate_utf8_async(None, None, done)


if __name__ == "__main__":
    GLib.set_prgname("monterra-files-installer")
    prov = Gtk.CssProvider()
    with open(os.path.join(HERE, "monterra_files", "style.css"), "rb") as f:
        prov.load_from_data(f.read() + CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Installer()
    Gtk.main()
