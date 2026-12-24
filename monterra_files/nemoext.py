# Monterra Files – uses the actions (.nemo_action), scripts and templates of Nemo
# License: GPL-3.0-or-later
import fnmatch
import glob
import os
import re
import shlex
import shutil
import subprocess

from . import netdrive
from .base import Gio, GLib, LANG, debug, settings, spawn, split_ext

SECTION = "Nemo Action"


def action_dirs():
    return [os.path.join(d, "nemo", "actions") for d in [GLib.get_user_data_dir()] + GLib.get_system_data_dirs()]


def script_dir():
    return os.path.join(GLib.get_user_data_dir(), "nemo", "scripts")


def terminal():
    """argv prefix of the terminal, and the option that runs a command"""
    own = settings["terminal"]
    if own:
        a = shlex.split(own)
        if a and shutil.which(a[0]):
            return a, "--" if "gnome-terminal" in a[0] else "-e"
    try:
        src = Gio.SettingsSchemaSource.get_default()
        if src.lookup("org.cinnamon.desktop.default-applications.terminal", True):
            g = Gio.Settings.new("org.cinnamon.desktop.default-applications.terminal")
            a = shlex.split(g.get_string("exec"))
            if a and shutil.which(a[0]):
                arg = g.get_string("exec-arg") or "-e"
                return a, "--" if "gnome-terminal" in a[0] else arg
    except (GLib.Error, ValueError):
        pass
    for t, o in (("gnome-terminal", "--"), ("x-terminal-emulator", "-e"), ("xterm", "-e")):
        if shutil.which(t):
            return [t], o
    return None, None


class NemoAction:
    def __init__(self, path):
        self.file, self.dir = path, os.path.dirname(path)
        kf = GLib.KeyFile()
        kf.load_from_file(path, GLib.KeyFileFlags.KEEP_TRANSLATIONS)

        def s(k, default=""):
            try:
                return kf.get_string(SECTION, k)
            except GLib.Error:
                return default

        def loc(k):
            try:
                return kf.get_locale_string(SECTION, k, LANG)
            except GLib.Error:
                return s(k)

        def lst(k):
            return [x.strip() for x in s(k).split(";") if x.strip()]
        self.active = s("Active", "true").lower() != "false"
        self.name, self.comment = loc("Name"), loc("Comment")
        self.exec = s("Exec")
        self.icon = s("Icon-Name")
        self.selection = s("Selection", "s").lower()
        self.exts = [x.lower() for x in lst("Extensions")]
        self.mimes = lst("Mimetypes")
        self.deps, self.conditions = lst("Dependencies"), lst("Conditions")
        self.scheme = s("UriScheme")
        self.files, self.locations = lst("Files"), lst("Locations")
        try:
            self.separator = kf.get_value(SECTION, "Separator")
        except GLib.Error:
            self.separator = " "
        self.terminal = s("Terminal").lower() == "true"
        if not self.name or not self.exec:
            raise ValueError("incomplete action")
        self.usable = self.active and all(self._dep(d) for d in self.deps)

    def _dep(self, d):
        neg = d.startswith("!")
        d = d.lstrip("!")
        ok = os.path.exists(d) if os.path.isabs(d) else shutil.which(d) is not None
        return ok != neg

    @property
    def id(self):
        return os.path.basename(self.file)

    def _program(self, text):
        """<script.py …> means a program in the folder of the action"""
        text = text.strip()
        if text.startswith("<") and ">" in text:
            inner = text[1:text.rindex(">")]
            parts = shlex.split(inner)
            for base in (self.dir, os.path.join(self.dir, self.id.replace(".nemo_action", ""))):
                if os.path.exists(os.path.join(base, parts[0])):
                    parts[0] = os.path.join(base, parts[0])
                    break
            return parts
        return shlex.split(text)

    def matches(self, items, folder_uri):
        if not self.usable:
            return False
        n, s = len(items), self.selection
        if s.startswith("s") and n != 1 or s.startswith("m") and n < 2 or s == "notnone" and n < 1 or \
                s == "none" and n != 0 or s.isdigit() and n != int(s):
            return False
        if self.scheme and not folder_uri.startswith(self.scheme + ":"):
            return False
        path = Gio.File.new_for_uri(folder_uri).get_path() or ""
        if self.locations and not any(self._location(loc, path) for loc in self.locations):
            return False
        for i in items:
            if not self._item(i):
                return False
        return all(self._condition(c, items, path) for c in self.conditions)

    def _location(self, pat, path):
        neg, pat = pat.startswith("!"), os.path.expanduser(pat.lstrip("!"))
        return (fnmatch.fnmatch(path, pat) or path == pat.rstrip("/")) != neg

    def _item(self, i):
        if self.files:
            if not any(fnmatch.fnmatch(i.name, p) for p in self.files):
                return False
        if not self.exts and not self.mimes:
            return True
        for e in self.exts:
            if e == "any" or e == "dir" and i.is_dir or e == "nodirs" and not i.is_dir or \
                    e == "none" and not i.is_dir and not split_ext(i.name)[1] or \
                    not i.is_dir and i.name.lower().endswith("." + e.lstrip(".")):
                return True
        ct = "inode/directory" if i.is_dir else i.ctype
        return any(Gio.content_type_is_a(ct, m) or m.endswith("/*") and ct.startswith(m[:-1]) for m in self.mimes)

    def _condition(self, c, items, path):
        w = c.split()
        try:
            if w[0] == "desktop":
                return path == GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
            if w[0] == "removable":
                m = items[0].gfile.find_enclosing_mount(None) if items else None
                return bool(m and m.get_drive() and m.get_drive().is_removable())
            if w[0] == "gsettings":
                if not Gio.SettingsSchemaSource.get_default().lookup(w[1], True):
                    return False
                g = Gio.Settings.new(w[1])
                if w[2] not in g.list_keys():
                    return False
                v = g.get_value(w[2])
                if len(w) == 3:
                    return v.unpack() is True
                want = GLib.Variant.parse(None, " ".join(w[5:]) if w[3] != "s" or w[5][0] in "'\"" else
                                          repr(" ".join(w[5:])), None, None).unpack()
                a = v.unpack()
                return {"eq": a == want, "ne": a != want, "gt": a > want, "lt": a < want}[w[4]]
            if w[0] == "dbus":
                bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                  "NameHasOwner", GLib.Variant("(s)", (w[1],)), None, 0, 300, None)
                return r.unpack()[0]
            if w[0] == "exec":
                argv = self.expand(self._program(c[4:].strip()), items, path)
                return subprocess.run(argv, timeout=2, cwd=self.dir, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL).returncode == 0
        except (GLib.Error, IndexError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as e:
            debug("condition:", c, e)
            return False
        return False

    def _token(self, t, items, folder, xid=""):
        """Values of a token as a list"""
        f = Gio.File.new_for_path(folder) if folder else None
        first = items[0] if items else None
        if t == "U":
            return [i.target_uri for i in items]
        if t == "F":
            return [i.path or i.target_uri for i in items]
        if t == "P":
            return [folder]
        if t in "fN":
            return [first.display if first else ""]
        if t == "e":
            return [split_ext(first.display)[0] if first else ""]
        if t == "p":
            return [GLib.filename_display_basename(folder) if f else ""]
        if t == "D":
            m = None
            try:
                m = first.gfile.find_enclosing_mount(None) if first else None
            except GLib.Error:
                pass
            v = m.get_volume() if m else None
            return [(v.get_identifier("unix-device") if v else None) or ""]
        if t == "X":
            return [str(xid)]
        return ["%"] if t == "%" else ["%" + t]

    def expand(self, argv, items, folder, xid=""):
        """Replaces the tokens inside finished arguments. File names never pass through a shell."""
        out = []
        for a in argv:
            m = re.fullmatch(r"%([UFPfNepDX%])", a)
            if m:
                v = self._token(m.group(1), items, folder, xid)
                out += v if self.separator.strip() == "" else [self.separator.join(v)]
                continue
            shell = " " in a.strip() and re.search(r"%[UFPfNep]", a)       # e.g. bash -c "… %F"

            def rep(k):
                v = self._token(k.group(1), items, folder, xid)
                return self.separator.join(shlex.quote(x) if shell and k.group(1) in "UFPfNep" else x for x in v)
            if shell:
                a = re.sub(r"""(['"])(%[UFPfNep])\1""", r"\2", a)
            out.append(re.sub(r"%([UFPfNepDX%])", rep, a))
        return out

    def title(self, items, folder):
        return re.sub(r"%([fNepP%])", lambda k: self._token(k.group(1), items, folder)[0], self.name).replace("_", "", 1)

    def run(self, items, folder_uri, win=None):
        folder = Gio.File.new_for_uri(folder_uri).get_path() or ""
        xid = ""
        try:
            xid = win.get_window().get_xid()
        except AttributeError:
            pass
        argv = self.expand(self._program(self.exec), items, folder, xid)
        if self.terminal:
            t, opt = terminal()
            if t:
                argv = t + [opt] + argv
        spawn(argv, cwd=folder or None, parent=win)


class Actions:
    """All installed actions; read again when a folder changes"""

    def __init__(self):
        self.list = None
        self.monitors = []

    def _scan(self):
        self.list, seen = [], set()
        for d in action_dirs():
            for p in sorted(glob.glob(os.path.join(glob.escape(d), "*.nemo_action"))):
                n = os.path.basename(p)
                if n in seen:
                    continue
                seen.add(n)
                try:
                    self.list.append(NemoAction(p))
                except (GLib.Error, ValueError) as e:
                    debug("action:", p, e)
        if not self.monitors:
            for d in action_dirs():
                m = Gio.File.new_for_path(d).monitor_directory(0, None)     # also reports when it is created later
                m.connect("changed", lambda *_a: setattr(self, "list", None))
                self.monitors.append(m)

    def all(self):
        if self.list is None:
            self._scan()
        return self.list

    def off(self):
        """Actions switched off here or in Nemo"""
        off = set(settings["disabled_actions"])
        src = Gio.SettingsSchemaSource.get_default()
        if src and src.lookup("org.nemo.plugins", True):
            g = Gio.Settings.new("org.nemo.plugins")
            if "disabled-actions" in g.list_keys():
                off |= set(g.get_strv("disabled-actions"))
        return off

    def matching(self, items, folder_uri):
        off = self.off()
        return [a for a in self.all() if a.id not in off and a.matches(items, folder_uri)]


actions = Actions()


def _entries(folder, wanted):
    """[(name, path or [sub entries])]; links to folders are left out, they could lead in circles"""
    out = []
    try:
        names = sorted(os.listdir(folder), key=str.casefold)
    except OSError:
        return out
    for n in names:
        p = os.path.join(folder, n)
        if n.startswith("."):
            continue
        if os.path.isdir(p):
            sub = _entries(p, wanted) if not os.path.islink(p) else []
            if sub:
                out.append((n, sub))
        elif wanted(p):
            out.append((n, p))
    return out


def scripts():
    return _entries(script_dir(), lambda p: os.access(p, os.X_OK))


def templates(folder=None):
    d = folder or GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_TEMPLATES)
    if not d or not netdrive.usable(d) or os.path.realpath(d) == os.path.realpath(GLib.get_home_dir()):
        return []
    return _entries(d, lambda _p: True)


def run_script(path, items, folder_uri, win):
    a = win.get_allocation()
    env = dict(os.environ)
    paths = [i.path for i in items if i.path]
    x, y = win.get_position()
    env.update({
        "NEMO_SCRIPT_SELECTED_FILE_PATHS": "".join(p + "\n" for p in paths),
        "NEMO_SCRIPT_SELECTED_URIS": "".join(i.target_uri + "\n" for i in items),
        "NEMO_SCRIPT_CURRENT_URI": folder_uri,
        "NEMO_SCRIPT_WINDOW_GEOMETRY": "%dx%d+%d+%d" % (a.width, a.height, x, y)})
    folder = Gio.File.new_for_uri(folder_uri).get_path()
    spawn([path] + [os.path.basename(p) if folder and os.path.dirname(p) == folder else p for p in paths],
          cwd=folder, parent=win, env=env)
