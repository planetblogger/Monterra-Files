# Monterra Files – files, folders, sorting and grouping
# License: GPL-3.0-or-later
import fnmatch
import os
import re
import stat
import threading
import time

from gi.repository import GObject

from . import netdrive
from .base import (Gio, GLib, Gtk, TAGS, _, debug, fmt_date, fmt_size, local_time, natural_key, ngettext, settings,
                   split_ext, tag_name)

ATTRS = ("standard::*,time::modified,time::access,time::created,unix::mode,unix::uid,unix::gid,"
         "owner::user,owner::group,access::*,metadata::*,trash::*,recent::modified")
NOFOLLOW = Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS
FT = Gio.FileType

RECENT = "recent:///"
TRASH = "trash:///"
COMPUTER = "computer:///"
NETWORK = "network:///"
STARRED = "monterra-starred:"
TAGGED = "monterra-tag:"
SEARCH = "monterra-search:"


class FileItem:
    __slots__ = ("gfile", "info", "uri", "name", "display", "is_dir", "hidden", "size", "mtime", "ctype", "key",
                 "count", "tag", "is_link", "broken", "layout", "_icon")

    def __init__(self, gfile, info):
        self.gfile = gfile
        self.uri = gfile.get_uri()
        self.count = None
        self.info = info
        self.name = info.get_name()
        self.display = info.get_display_name() or self.name
        t = info.get_file_type()
        flag = info.get_attribute_boolean       # not every backend fills in all attributes
        self.is_link = flag("standard::is-symlink")
        self.broken = t == FT.SYMBOLIC_LINK
        self.is_dir = t in (FT.DIRECTORY, FT.MOUNTABLE) or \
            (t == FT.SHORTCUT and info.get_attribute_string("standard::content-type") == "inode/directory")
        self.hidden = flag("standard::is-hidden") or flag("standard::is-backup")
        self.size = info.get_attribute_uint64("standard::size") if t == FT.REGULAR else -1
        if info.has_attribute("recent::modified"):
            self.mtime = info.get_attribute_int64("recent::modified")
        else:
            self.mtime = info.get_attribute_uint64("time::modified")
        self.ctype = info.get_attribute_string("standard::content-type") or "application/octet-stream"
        self.key = natural_key(self.display)
        tg = info.get_attribute_as_string("metadata::monterra-tags")
        self.tag = (tg or "").split(",")[-1]        # older versions allowed several: the latest one counts
        self._icon = None
        self.layout = None

    # ------------------------------------------------------------ properties
    @property
    def target_uri(self):
        """Where the item really is (recent files, network shares)."""
        t = self.info.get_attribute_string("standard::target-uri")
        return t or self.uri

    @property
    def target(self):
        t = self.info.get_attribute_string("standard::target-uri")
        return Gio.File.new_for_uri(t) if t else self.gfile

    @property
    def own(self):
        """What trash and delete work on: for recent files the file and not the entry in the list"""
        return self.target if self.uri.startswith("recent:") else self.gfile

    @property
    def path(self):
        return self.target.get_path()

    @property
    def icon(self):
        if self._icon is None:
            self._icon = self._find_icon()
        return self._icon

    def _find_icon(self):
        i = self.info
        uri = i.get_attribute_as_string("metadata::custom-icon")
        if uri:
            f = Gio.File.new_for_uri(uri) if "://" in uri else self.gfile.resolve_relative_path(uri)
            p = f.get_path()
            if p and netdrive.usable(p) and os.path.exists(p):
                return Gio.FileIcon.new(f)
        name = i.get_attribute_as_string("metadata::custom-icon-name")
        if name:
            return Gio.ThemedIcon.new(name)
        if self.name.endswith(".desktop") and self.ctype == "application/x-desktop":
            ic = desktop_icon(self.gfile.get_path())
            if ic:
                return ic
        ic = i.get_attribute_object("standard::icon")
        if ic is None:
            return Gio.ThemedIcon.new("folder" if self.is_dir else "text-x-generic")
        return ic

    @property
    def emblems(self):
        out = []
        if self.is_link:
            out.append("emblem-symbolic-link")
        i = self.info
        if i.has_attribute("access::can-read") and not i.get_attribute_boolean("access::can-read"):
            out.append("emblem-unreadable")
        elif i.has_attribute("access::can-write") and not i.get_attribute_boolean("access::can-write") \
                and not self.uri.startswith(("trash:", "recent:", "network:", "computer:")):
            out.append("emblem-readonly")
        out += self.custom_emblems
        return out

    @property
    def custom_emblems(self):
        i = self.info
        if i.get_attribute_type("metadata::emblems") == Gio.FileAttributeType.STRINGV:
            return list(i.get_attribute_stringv("metadata::emblems") or [])
        return []

    @property
    def kind(self):
        if self.broken:
            return _("Link (broken)")
        if self.is_dir:
            return _("Folder") if self.info.get_file_type() != FT.MOUNTABLE else _("Volume")
        if self.name.endswith(".desktop") and self.ctype == "application/x-desktop":
            return _("Application")
        return Gio.content_type_get_description(self.ctype)

    @property
    def size_text(self):
        if self.is_dir:
            if self.count is None or self.count < 0:
                return "–"
            return ngettext("%d item", "%d items", self.count)
        return fmt_size(self.size)

    @property
    def is_desktop(self):
        return self.ctype == "application/x-desktop"

    @property
    def can_execute(self):
        return self.info.get_attribute_boolean("access::can-execute")

    def date(self, what):
        if what == "trashed":
            d = self.info.get_deletion_date()
            return d.to_unix() if d else 0
        return self.info.get_attribute_uint64("time::" + what)


def desktop_icon(path):
    if not path:
        return None
    try:
        kf = GLib.KeyFile()
        kf.load_from_file(path, GLib.KeyFileFlags.NONE)
        ic = kf.get_string("Desktop Entry", "Icon")
    except GLib.Error:
        return None
    if os.path.isabs(ic):
        return Gio.FileIcon.new(Gio.File.new_for_path(ic))
    return Gio.ThemedIcon.new(re.sub(r"\.(png|svg|xpm)$", "", ic))


def desktop_link(path):
    """Address of a saved web link (.desktop file of the type Link), or None"""
    kf = GLib.KeyFile()
    try:
        kf.load_from_file(path, GLib.KeyFileFlags.NONE)
        return kf.get_string("Desktop Entry", "URL") if kf.get_string("Desktop Entry", "Type") == "Link" else None
    except GLib.Error:
        return None


def query_item(gfile):
    """FileItem for one file, or None."""
    try:
        info = gfile.query_info(ATTRS, Gio.FileQueryInfoFlags.NONE, None)
    except GLib.Error:
        try:
            info = gfile.query_info(ATTRS, NOFOLLOW, None)
        except GLib.Error:
            return None
    return FileItem(gfile, info)


# --------------------------------------------------------------------- sorting and grouping
SORTS = [("name", "Name"), ("mtime", "Date modified"), ("size", "Size"), ("type", "Type"),
         ("created", "Date created"), ("atime", "Date accessed"), ("ext", "Extension"), ("tags", "Tags")]
GROUPS = [("none", "None"), ("type", "Type"), ("mtime", "Date modified"), ("size", "Size"), ("name", "First letter"),
          ("tags", "Tags")]


def sort_key(field):
    if field == "mtime":
        return lambda i: (-i.mtime, i.key)
    if field == "created":
        return lambda i: (-i.date("created"), i.key)
    if field == "atime":
        return lambda i: (-i.date("access"), i.key)
    if field == "trashed":
        return lambda i: (-i.date("trashed"), i.key)
    if field == "size":
        return lambda i: (-(i.size if not i.is_dir else (i.count if i.count is not None else -1)), i.key)
    if field == "type":
        return lambda i: (i.kind.casefold(), i.key)
    if field == "ext":
        return lambda i: (split_ext(i.name)[1].lower(), i.key)
    if field == "tags":
        return lambda i: (i.tag or "~", i.key)
    if field in ("owner", "group", "perms", "where", "mime", "origin"):
        return lambda i: (column_text(i, field).casefold(), i.key)
    return lambda i: i.key


def sort_items(items, field, reverse, folders_first, starred=()):
    out = sorted(items, key=sort_key(field), reverse=reverse)
    if folders_first:
        out.sort(key=lambda i: not i.is_dir)
    if starred:
        out.sort(key=lambda i: i.uri not in starred)
    return out


def perms_text(info):
    if not info.has_attribute("unix::mode"):
        return "–"
    return stat.filemode(info.get_attribute_uint32("unix::mode"))


def nice_path(gfile):
    p = gfile.get_path()
    if p:
        home = GLib.get_home_dir()
        return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p
    return gfile.get_parse_name()


COLUMNS = [("mtime", "Date modified"), ("size", "Size"), ("type", "Type"), ("created", "Date created"),
           ("atime", "Date accessed"), ("ext", "Extension"), ("mime", "MIME type"), ("owner", "Owner"),
           ("group", "Group"), ("perms", "Permissions"), ("tags", "Tags"), ("where", "Location"),
           ("trashed", "Trashed on"), ("origin", "Original location")]


def column_text(i, col):
    if col == "mtime":
        return fmt_date(i.mtime)
    if col == "size":
        return i.size_text
    if col == "type":
        return i.kind
    if col == "created":
        return fmt_date(i.date("created"))
    if col == "atime":
        return fmt_date(i.date("access"))
    if col == "ext":
        return split_ext(i.name)[1].lstrip(".") if not i.is_dir else ""
    if col == "mime":
        return i.ctype
    if col == "owner":
        return i.info.get_attribute_as_string("owner::user") or "–"
    if col == "group":
        return i.info.get_attribute_as_string("owner::group") or "–"
    if col == "perms":
        return perms_text(i.info)
    if col == "where":
        p = i.target.get_parent()
        return nice_path(p) if p else ""
    if col == "trashed":
        return fmt_date(i.date("trashed"))
    if col == "origin":
        o = i.info.get_attribute_byte_string("trash::orig-path")
        return nice_path(Gio.File.new_for_path(os.path.dirname(o))) if o else ""
    return ""


def group_of(i, by):
    """(sort value, title) of the group"""
    if by == "type":
        if i.is_dir:
            return (0, _("Folders"))
        major = i.ctype.split("/")[0]
        if major in ("image", "audio", "video"):
            return ({"image": 1, "video": 2, "audio": 3}[major],
                    {"image": _("Pictures"), "video": _("Videos"), "audio": _("Music")}[major])
        c = i.ctype
        if major == "text" or any(x in c for x in ("pdf", "document", "office", "word", "excel", "powerpoint", "epub")):
            return (4, _("Documents"))
        if any(x in c for x in ("zip", "tar", "compressed", "rar", "7z", "archive", "cd-image")):
            return (5, _("Archives"))
        return (6, _("Other"))
    if by == "mtime":
        now, d = GLib.DateTime.new_now_local(), local_time(i.mtime)
        if d is None:                    # no date, or a damaged one
            return (100000, _("Other"))
        mid = GLib.DateTime.new_local(now.get_year(), now.get_month(), now.get_day_of_month(), 0, 0, 0).to_unix()
        t = i.mtime
        if t >= mid:
            return (0, _("Today"))
        if t >= mid - 86400:
            return (1, _("Yesterday"))
        if t >= mid - 7 * 86400:
            return (2, _("Previous 7 days"))
        if t >= mid - 30 * 86400:
            return (3, _("Previous 30 days"))
        if d.get_year() == now.get_year():
            return (4 + 12 - d.get_month(), d.format("%OB").capitalize())
        return (100 + now.get_year() - d.get_year(), str(d.get_year()))
    if by == "size":
        if i.is_dir:
            return (9, _("Folders"))
        for n, (lim, name) in enumerate(((1e9, _("Larger than 1 GB")), (1e8, _("100 MB to 1 GB")),
                                         (1e7, _("10 to 100 MB")), (1e6, _("1 to 10 MB")))):
            if i.size >= lim:
                return (n, name)
        return (5, _("Smaller than 1 MB"))
    if by == "tags":
        if i.tag:
            order = [k for k, _c, _n in TAGS]
            return (order.index(i.tag) if i.tag in order else 50, tag_name(i.tag))
        return (99, _("No tag"))
    c = i.display.lstrip(".")[:1].upper()
    return (0, c) if c.isalpha() else (-1, "#")


def group_items(items, by):
    """[(title, [items])] – the order inside the groups stays"""
    if by == "none":
        return [(None, items)]
    g = {}
    for i in items:
        g.setdefault(group_of(i, by), []).append(i)
    return [(k[1], g[k]) for k in sorted(g)]


# --------------------------------------------------------------------- starred files (shared with Nemo via XApp)
class Starred:
    def __init__(self):
        self.x = None
        try:
            import gi
            gi.require_version("XApp", "1.0")
            from gi.repository import XApp
            self.x = XApp.Favorites.get_default()
        except (ImportError, ValueError, AttributeError):
            debug("XApp favourites not available")

    def uris(self):
        if not self.x:
            return []
        try:
            return [f.uri for f in (self.x.get_favorites(None) or [])]
        except TypeError:
            return []

    def add(self, uri):
        if self.x:
            self.x.add(uri)

    def remove(self, uri):
        if self.x:
            self.x.remove(uri)

    def connect(self, fn):
        if self.x:
            self.x.connect("changed", lambda *_a: fn())


_starred = None


def starred():
    global _starred
    if _starred is None:
        _starred = Starred()
    return _starred


# --------------------------------------------------------------------- tags
def set_tag(items, tag):
    """A file has one tag or none (""); a new one replaces the old one"""
    reg = settings["tagged"]
    for i in items:
        f = i.target
        try:
            f.set_attribute_string("metadata::monterra-tags", tag, Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error as e:
            debug("tag:", e)
            continue
        i.tag, i.layout = tag, None
        u = f.get_uri()
        if tag and u not in reg:
            reg.append(u)
        elif not tag and u in reg:
            reg.remove(u)
    settings.touch()


def note_tagged(item):
    """Tagged files that came here without us, for example as a copy, join the list of the tag"""
    u = item.target_uri
    if u not in settings["tagged"] and is_real(u):
        settings["tagged"].append(u)
        settings.touch()


def moved_uri(old, new):
    """A file was renamed or moved by us: the list of tagged files and the folder views follow."""
    def m(u):
        return new + u[len(old):] if u == old or u.startswith(old.rstrip("/") + "/") else u
    settings.data["tagged"] = [m(u) for u in settings["tagged"]]
    settings.data["folders"] = {m(k): v for k, v in settings["folders"].items()}
    settings.touch()


# --------------------------------------------------------------------- folder contents
def silent_info(name):
    """What is known of a network drive that does not answer"""
    i = Gio.FileInfo()
    i.set_name(name)
    i.set_display_name(GLib.filename_display_name(name))
    i.set_file_type(FT.DIRECTORY)
    i.set_content_type("inode/directory")
    i.set_icon(Gio.ThemedIcon.new_from_names(["folder-remote", "folder"]))
    i.set_attribute_boolean("standard::is-hidden", name.startswith("."))
    return i


class Directory(GObject.GObject):
    """Contents of one location. Loads in the background and follows changes."""

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),        # items added / removed / updated
        "loaded": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "failed": (GObject.SignalFlags.RUN_FIRST, None, (object,)),  # GLib.Error
        "gone": (GObject.SignalFlags.RUN_FIRST, None, ()),           # the folder itself was deleted
    }

    def __init__(self, uri):
        super().__init__()
        self.uri = uri
        self.gfile = Gio.File.new_for_uri(uri)
        self.items = {}
        self.loading = False
        self.monitor = None
        self.cancel = Gio.Cancellable()
        self._pending = set()
        self._timer = 0
        self._emit_timer = 0
        self._closed = False
        self._fresh = {}                # filled while loading
        self._first = False
        self._left = 0                  # changed files still being looked at

    def load(self):
        self.cancel.cancel()
        self.cancel = Gio.Cancellable()
        self.loading = True
        self._fresh = {}
        self._first = True
        token, path = self.cancel, self.gfile.get_path() if self.gfile.is_native() else None

        def start(ok):
            if token is not self.cancel or self._closed:
                return
            if not ok:
                self.loading = False
                self.emit("failed", GLib.Error.new_literal(Gio.io_error_quark(), _("The network drive does not answer."),
                                                           Gio.IOErrorEnum.TIMED_OUT))
                return
            inside = netdrive.drives_in(path) if path else {}

            def answer(silent):
                if token is not self.cancel or self._closed:
                    return
                if silent:
                    self._load_without(path, {n for n, m in inside.items() if m in silent}, token)
                else:
                    enum()
            netdrive.silent_ones(inside.values(), answer)

        def enum():
            self.gfile.enumerate_children_async(ATTRS, Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, token,
                                                self._on_enum, token)
        netdrive.when_ready(path, start, 8)

    def _load_without(self, path, silent, token):
        """A network drive in this folder does not answer: show the folder all the same, the drive as a plain folder"""
        def work():
            out, err = {}, None
            try:
                for n in os.listdir(path):
                    f = self.gfile.get_child(n)
                    it = FileItem(f, silent_info(n)) if n in silent else query_item(f)
                    if it:
                        out[it.uri] = it
            except OSError as e:
                err = GLib.Error.new_literal(Gio.io_error_quark(), e.strerror, Gio.IOErrorEnum.FAILED)
            GLib.idle_add(done, out, err)

        def done(out, err):
            if token is self.cancel and not self._closed:
                self.loading = False
                if err:
                    self.emit("failed", err)
                else:
                    self.items = out
                    self._watch()
                    self.emit("changed")
                    self.emit("loaded")
            return False
        threading.Thread(target=work, daemon=True).start()

    def _on_enum(self, f, res, token):
        try:
            en = f.enumerate_children_finish(res)
        except GLib.Error as e:
            if token is self.cancel and not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                self.loading = False
                self.emit("failed", e)
            return
        if token is not self.cancel or self._closed:
            return
        self._watch()
        en.next_files_async(100, GLib.PRIORITY_DEFAULT, token, self._on_files, token)

    def _on_files(self, en, res, token):
        try:
            infos = en.next_files_finish(res)
        except GLib.Error as e:
            if token is self.cancel and not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                self.loading = False
                self.items = self._fresh
                self.emit("changed")
                self.emit("failed", e)
            return
        if token is not self.cancel or self._closed:
            return
        for info in infos:
            f = en.get_child(info)
            old = self.items.get(f.get_uri())
            it = FileItem(f, info)
            if old is not None:
                it.count = old.count
            self._fresh[it.uri] = it
            if it.tag:
                note_tagged(it)
        if infos:
            if self._first and not self.items:       # show the first files at once
                self._first = False
                self.items = self._fresh
                self.emit("changed")
            elif self.items is self._fresh:
                self._emit_soon()
            en.next_files_async(1000, GLib.PRIORITY_DEFAULT, token, self._on_files, token)
            return
        en.close_async(GLib.PRIORITY_LOW, None, None)
        self.items = self._fresh
        self.loading = False
        self._cancel_emit()
        self.emit("changed")
        self.emit("loaded")

    def _emit_soon(self):
        if not self._emit_timer:
            def fire():
                self._emit_timer = 0
                self.emit("changed")
                return False
            self._emit_timer = GLib.timeout_add(250, fire)

    def _cancel_emit(self):
        if self._emit_timer:
            GLib.source_remove(self._emit_timer)
            self._emit_timer = 0

    # ------------------------------------------------------------ changes
    def _watch(self):
        if self.monitor:
            return
        try:
            self.monitor = self.gfile.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self.monitor.set_rate_limit(200)
            self.monitor.connect("changed", self._on_monitor)
        except GLib.Error as e:
            debug("no monitoring:", self.uri, e.message)

    def _on_monitor(self, _m, f, other, ev):
        if self._closed:
            return
        E = Gio.FileMonitorEvent
        if f.equal(self.gfile):
            if ev in (E.DELETED, E.UNMOUNTED, E.MOVED_OUT):
                if not self.gfile.query_exists(None):
                    self.emit("gone")
            return
        if ev == E.PRE_UNMOUNT:
            return
        self._pending.add(f.get_uri())
        if other is not None and ev in (E.RENAMED, E.MOVED_IN, E.MOVED_OUT):
            par = other.get_parent()
            if par and par.equal(self.gfile):
                self._pending.add(other.get_uri())
        if not self._timer:
            self._timer = GLib.timeout_add(120 if len(self.items) < 3000 else 500, self._apply_pending)

    def _apply_pending(self):
        self._timer = 0
        todo, self._pending = self._pending, set()
        if len(todo) > 400:
            self.load()
            return False
        self._left += len(todo)
        for uri in todo:
            f = Gio.File.new_for_uri(uri)
            f.query_info_async(ATTRS, Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, None, self._on_info, True)
        return False

    def _on_info(self, f, res, follow):
        try:
            info = f.query_info_finish(res)
        except GLib.Error as e:
            if follow and e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_FOUND):    # broken link?
                f.query_info_async(ATTRS, NOFOLLOW, GLib.PRIORITY_DEFAULT, None, self._on_info, False)
                return
            info = None
        uri = f.get_uri()
        if info is None:
            self.items.pop(uri, None)
            self._fresh.pop(uri, None)
        else:
            it = FileItem(f, info)                  # a new object, so views and previews notice the change
            old = self.items.get(uri)
            if old is not None and old.mtime == it.mtime:
                it.count = old.count
            self.items[uri] = it
            if it.tag:
                note_tagged(it)
            if self.loading:                        # also into the list that replaces this one in a moment
                self._fresh[uri] = it
        self._left -= 1
        if self._left <= 0 and not self._closed:
            self._left = 0
            self.emit("changed")

    def refresh_items(self, uris):
        """After an own change the monitor does not report (tags, emblems)."""
        mine = [u for u in uris if u in self.items]
        if not mine:
            return
        self._pending.update(mine)
        if not self._timer:
            self._timer = GLib.timeout_add(20, self._apply_pending)

    def close(self):
        self._closed = True
        self.cancel.cancel()
        self._cancel_emit()
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self.monitor:
            self.monitor.cancel()
            self.monitor = None


class ListDirectory(Directory):
    """Starred or tagged files: a list of addresses, not a real folder."""

    def _uris(self):
        if self.uri == STARRED:
            return starred().uris()
        return list(settings["tagged"])

    def load(self):
        self.cancel.cancel()
        self.cancel = Gio.Cancellable()
        self.loading = True
        token, uris = self.cancel, self._uris()
        tag = self.uri[len(TAGGED):] if self.uri.startswith(TAGGED) else None

        def work(silent):
            out = {}
            for u in uris:
                f = Gio.File.new_for_uri(u)
                if silent and netdrive.remote(f.get_path()) in silent:
                    continue
                it = query_item(f)
                if it and (tag is None or it.tag == tag):
                    out[u] = it
            GLib.idle_add(done, out)

        def done(out):
            if token is self.cancel and not self._closed:
                self.items = out
                self.loading = False
                self.emit("changed")
                self.emit("loaded")
            return False
        netdrive.silent_ones({netdrive.remote(Gio.File.new_for_uri(u).get_path()) for u in uris} - {None},
                             lambda silent: threading.Thread(target=work, args=(silent,), daemon=True).start())

    def refresh_items(self, _uris):
        self.load()


class SearchQuery:
    def __init__(self, text="", root=None, content="", regex=False, case=False, recursive=True, kind="any",
                 since=0, hidden=False):
        self.text, self.root, self.content = text, root, content
        self.regex, self.case, self.recursive, self.kind = regex, case, recursive, kind
        self.since, self.hidden = since, hidden
        self.days = 0                   # the choice in the search bar that belongs to “since”

    def name_matcher(self):
        t = self.text
        if not t:
            return lambda n: True
        flags = 0 if self.case else re.I
        if self.regex:
            r = re.compile(t, flags)
            return lambda n: r.search(n) is not None
        if any(c in t for c in "*?["):
            r = re.compile(fnmatch.translate(t), flags)
            return lambda n: r.match(n) is not None
        words = t.split() if self.case else t.casefold().split()
        if self.case:
            return lambda n: all(w in n for w in words)
        return lambda n: all(w in n.casefold() for w in words)

    def content_matcher(self):
        if not self.content:
            return None
        flags = 0 if self.case else re.I
        r = re.compile(self.content if self.regex else re.escape(self.content), flags)

        def text_of(path, ctype):
            if any(x in ctype for x in ("officedocument", "opendocument")):
                import zipfile
                with zipfile.ZipFile(path) as z:
                    parts = [n for n in z.namelist() if n.endswith(".xml") and
                             (n == "content.xml" or n.startswith(("word/", "ppt/slides/", "xl/sharedStrings")))]
                    total = 0
                    for n in parts:
                        total += z.getinfo(n).file_size
                        if total > 60_000_000:
                            return
                        yield re.sub(r"<[^>]+>", " ", z.read(n).decode("utf-8", "replace"))
                return
            if ctype == "application/pdf":
                import subprocess
                p = subprocess.run(["pdftotext", "-q", path, "-"], capture_output=True, timeout=30)
                yield p.stdout.decode("utf-8", "replace")
                return
            with open(path, "rb") as f:
                head = f.read(4096)
                if b"\0" in head:
                    return
                f.seek(0)
                tail = ""
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        return
                    s = tail + b.decode("utf-8", "replace")
                    yield s
                    tail = s[-200:]

        def match(path, ctype):
            try:
                return any(r.search(t) for t in text_of(path, ctype))
            except Exception:       # damaged document, missing helper, no permission: simply no hit
                return False
        return match


class SearchDirectory(Directory):
    """Search results; filled by a thread while it is still searching."""

    LIMIT = 20000

    def __init__(self, query):
        super().__init__(SEARCH)
        self.query = query
        self.truncated = False

    def load(self):
        self.cancel.cancel()
        self.cancel = Gio.Cancellable()
        self.loading = True
        self.items = {}
        self.truncated = False
        threading.Thread(target=self._work, args=(self.cancel, self.query), daemon=True).start()

    def _work(self, token, q):
        found, last = [], time.monotonic()
        total = 0
        try:
            name_ok, content_ok = q.name_matcher(), q.content_matcher()
        except re.error as e:
            GLib.idle_add(self._error, token, e)
            return
        major = {"folder": "inode/directory", "image": "image/", "video": "video/", "audio": "audio/"}

        def kind_ok(info, d):
            if q.kind == "any":
                return True
            c = info.get_content_type() or ""
            if q.kind == "folder":
                return d
            if q.kind == "document":
                return not d and group_of(FileItem(Gio.File.new_for_path("/x"), info), "type")[0] == 4
            return c.startswith(major[q.kind])

        stack = [Gio.File.new_for_uri(q.root)]
        while stack and not token.is_cancelled():
            d = stack.pop()
            try:
                en = d.enumerate_children(ATTRS, NOFOLLOW, token)
            except GLib.Error:
                continue
            sub = []
            while not token.is_cancelled():
                try:
                    info = en.next_file(token)
                except GLib.Error:
                    break
                if info is None:
                    break
                if info.get_attribute_boolean("standard::is-hidden") and not q.hidden:
                    continue
                f = d.get_child(info.get_name())
                isdir = info.get_file_type() == FT.DIRECTORY
                if isdir and q.recursive:
                    p = f.get_path()
                    if p not in ("/proc", "/sys", "/dev"):
                        sub.append(f)
                if not name_ok(info.get_display_name()) or not kind_ok(info, isdir):
                    continue
                if q.since and info.get_attribute_uint64("time::modified") < q.since:
                    continue
                if content_ok is not None:
                    p = f.get_path()
                    if isdir or not p or info.get_file_type() != FT.REGULAR or \
                            not content_ok(p, info.get_content_type() or ""):
                        continue
                if info.get_file_type() == FT.SYMBOLIC_LINK:
                    try:                                # show the link like in its folder
                        info = f.query_info(ATTRS, Gio.FileQueryInfoFlags.NONE, token)
                    except GLib.Error:
                        pass
                found.append((f, info))
                total += 1
                if total >= self.LIMIT:
                    self.truncated = True
                    stack.clear()
                    sub.clear()
                    break
                if time.monotonic() - last > 0.25:
                    GLib.idle_add(self._add, token, found)
                    found, last = [], time.monotonic()
            en.close(None)
            stack.extend(reversed(sub))
            if found and time.monotonic() - last > 0.25:
                GLib.idle_add(self._add, token, found)
                found, last = [], time.monotonic()
        GLib.idle_add(self._add, token, found, True)

    def _error(self, token, e):
        if token is self.cancel:
            self.loading = False
            self.emit("failed", GLib.Error(str(e)))
        return False

    def _add(self, token, found, done=False):
        if token is not self.cancel or self._closed:
            return False
        for f, info in found:
            it = FileItem(f, info)
            self.items[it.uri] = it
        if done:
            self.loading = False
        if found or done:
            self.emit("changed")
        if done:
            self.emit("loaded")
        return False

    def refresh_items(self, uris):
        mine = [u for u in uris if u in self.items]
        for u in mine:
            new = query_item(self.items.pop(u).gfile)
            if new:
                self.items[u] = new
        if mine:
            self.emit("changed")

    def follow(self, pairs):
        """Files renamed or moved by ourselves stay in the results. pairs: [(old file, new file)]"""
        for a, b in pairs:
            if self.items.pop(a.get_uri(), None):
                new = query_item(b)
                if new:
                    self.items[new.uri] = new

    def drop_missing(self):
        gone = [u for u, i in self.items.items() if netdrive.usable(i.path) and not i.gfile.query_exists(None)]
        for u in gone:
            self.items.pop(u)
        self.emit("changed")


def open_directory(uri):
    if uri == STARRED or uri.startswith(TAGGED):
        return ListDirectory(uri)
    return Directory(uri)


def location_title(uri):
    if uri == STARRED:
        return _("Starred")
    if uri.startswith(TAGGED):
        return tag_name(uri[len(TAGGED):])
    special = {RECENT: _("Recents"), TRASH: _("Trash"), COMPUTER: _("Computer"), NETWORK: _("Network"),
               "file:///": _("File system")}
    if uri in special:
        return special[uri]
    f = Gio.File.new_for_uri(uri)
    p = f.get_path()
    if p == GLib.get_home_dir():
        return _("Home folder")
    m = None
    try:
        if not p or p.startswith(("/media/", "/mnt/", "/run/media/", "/run/user/")) and not netdrive.remote(p):
            m = f.find_enclosing_mount(None)
    except GLib.Error:
        pass
    if m and m.get_root().equal(f):
        return m.get_name()
    return GLib.filename_display_basename(p) if p else (GLib.Uri.unescape_string(f.get_basename() or uri, None) or uri)


def location_icon(uri):
    return {RECENT: "document-open-recent", TRASH: "user-trash", COMPUTER: "computer", NETWORK: "network-workgroup",
            "file:///": "drive-harddisk"}.get(uri, "folder")


def is_real(uri):
    """Can files be created here?"""
    return not uri.startswith(("monterra-", "recent:", "trash:", "computer:", "network:"))


# --------------------------------------------------------------------- number of items in folders
class Counter:
    """Counts folder contents in one background thread."""

    def __init__(self):
        self.queue = []
        self.cond = threading.Condition()
        self.thread = None

    def want(self, item, cb):
        if item.count is not None or not item.is_dir:
            return
        mode = settings["item_counts"]
        if mode == "never" or (mode == "local" and not item.gfile.is_native()) or \
                item.path and not netdrive.usable(item.path):
            return
        item.count = -1
        with self.cond:
            self.queue.append((item, cb))
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True)
                self.thread.start()
            self.cond.notify()

    def _run(self):
        while True:
            with self.cond:
                while not self.queue:
                    self.cond.wait()
                batch, self.queue = self.queue[:200], self.queue[200:]
            done, hidden = {}, settings["show_hidden"]
            for item, cb in batch:
                p = item.gfile.get_path()
                try:
                    if p:
                        with os.scandir(p) as s:
                            item.count = sum(1 for e in s if hidden or not e.name.startswith("."))
                    else:
                        continue
                except OSError:
                    continue
                done[id(cb)] = cb
            for cb in done.values():
                GLib.idle_add(lambda f=cb: f() and False)


counter = Counter()


def theme_lookup(gicon, size, scale=1):
    return Gtk.IconTheme.get_default().lookup_by_gicon_for_scale(gicon, size, scale, Gtk.IconLookupFlags.FORCE_SIZE)
