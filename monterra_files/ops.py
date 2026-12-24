# Monterra Files – file operations: copy, move, trash, delete, restore … with undo
# License: GPL-3.0-or-later
#
# Every job runs in its own thread and never touches the user interface. Questions
# (file exists, error) go through Job.ask(), which waits for the answer of the main thread.
#
# Rules for the safety of the data:
#  - An existing file is replaced only after a clear answer, and only once the new copy is
#    complete (copy under a temporary name, then rename).
#  - When moving to another drive, the original is deleted only after everything was copied.
#  - A folder is never copied into itself, a file never onto itself.
#  - Symbolic links are copied as links and never followed when deleting.
import os
import threading
import time
from urllib.parse import unquote_to_bytes

from .base import Gio, GLib, _, debug, ngettext, split_ext
from . import model

NOFOLLOW = Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS
CF = Gio.FileCopyFlags
IOE = Gio.IOErrorEnum
FT = Gio.FileType


def is_err(e, code):
    return e.matches(Gio.io_error_quark(), code)


class Cancelled(Exception):
    pass


class Question:
    """conflict: answers replace, skip, rename – error: retry, skip (+ delete for the trash)"""
    final = False                       # nothing to retry

    def __init__(self, kind, **kw):
        self.kind = kind
        self.__dict__.update(kw)
        self.answer = None
        self.all = False
        self.new_name = None
        self.event = threading.Event()

    def reply(self, answer, all_=False, new_name=None):
        self.answer, self.all, self.new_name = answer, all_, new_name
        self.event.set()


def ftype(f):
    try:
        return f.query_file_type(NOFOLLOW, None)
    except GLib.Error:
        return FT.UNKNOWN


def exists(f):
    """Also true for broken links."""
    return ftype(f) != FT.UNKNOWN


def file_id(f):
    try:
        i = f.query_info("id::file", Gio.FileQueryInfoFlags.NONE, None)
        return i.get_attribute_string("id::file")
    except GLib.Error:
        return None


def outermost(files):
    """Without what lies inside another one of the folders: it goes along with it anyway"""
    uris = {f.get_uri().rstrip("/") for f in files}

    def inside(u):
        while "/" in u:
            u = u.rpartition("/")[0]
            if u in uris:
                return True
        return False
    return [f for f in files if not inside(f.get_uri().rstrip("/"))]


def free_name(folder, name, is_dir=False, copy=False):
    """A name that does not exist yet: 'a.txt' -> 'a (copy).txt', 'a (copy 2).txt' or 'a (2).txt'"""
    if not copy and not exists(folder.get_child(name)):
        return name
    stem, ext = (name, "") if is_dir else split_ext(name)
    n = 1 if copy else 2
    while True:
        if copy:
            s = " (%s)" % _("copy") if n == 1 else " (%s %d)" % (_("copy"), n)
        else:
            s = " (%d)" % n
        base = stem
        while len((base + s + ext).encode()) > 250 and base:
            base = base[:-1]
        cand = base + s + ext
        if not exists(folder.get_child(cand)):
            return cand
        n += 1


class Job:
    title = ""
    queued = False       # copy jobs wait for each other

    def __init__(self):
        self.cancel = Gio.Cancellable()
        self._run = threading.Event()
        self._run.set()
        self.state = "waiting"
        self.total_bytes = self.done_bytes = 0
        self.total_files = self.done_files = 0
        self.policy = {}                # answers "for all"
        self.errors = []
        self.manager = None
        self.results = []               # created files, selected in the view afterwards
        self.marked = []                # copied files with a tag, an own icon or emblems
        self.on_done = None

    # -- control (main thread)
    def pause(self):
        self._run.clear()

    def resume(self):
        self._run.set()

    @property
    def paused(self):
        return not self._run.is_set()

    def stop(self):
        self.cancel.cancel()
        self._run.set()

    # -- worker thread
    def check(self):
        if not self._run.is_set():
            self._run.wait()
        if self.cancel.is_cancelled():
            raise Cancelled()

    def ask(self, q):
        if (q.kind, q.sub) in self.policy:
            return self.policy[(q.kind, q.sub)]
        if self.manager is None or self.manager.ask is None:
            return "skip"
        GLib.idle_add(self.manager.ask, self, q)
        while not q.event.wait(0.1):
            if self.cancel.is_cancelled():
                raise Cancelled()
        if q.answer == "cancel":
            self.cancel.cancel()
            raise Cancelled()
        if q.all:
            self.policy[(q.kind, q.sub)] = q.answer
        return q.answer

    def attempt(self, fn, f, what):
        """Runs fn; on an error: retry, skip or cancel. True = done"""
        while True:
            self.check()
            try:
                fn()
                return True
            except GLib.Error as e:
                if is_err(e, IOE.CANCELLED):
                    raise Cancelled()
                if self.ask(Question("error", sub=what, file=f, message=e.message)) != "retry":
                    self.errors.append((f.get_uri(), e.message))
                    return False

    def folders(self):
        """Addresses of the folders something was added to or taken from"""
        uris = self.results + [f.get_uri() for f in getattr(self, "sources", []) + getattr(self, "files", [])]
        return {u.rstrip("/").rpartition("/")[0] for u in uris}

    def work(self):
        raise NotImplementedError

    def run(self):
        try:
            self.work()
            self.state = "done"
        except Cancelled:
            self.state = "cancelled"
        except GLib.Error as e:
            self.state = "cancelled" if is_err(e, IOE.CANCELLED) else "failed"
            if self.state == "failed":
                self.errors.append(("", e.message))
        except Exception as e:
            self.state = "failed"
            self.errors.append(("", str(e)))
            debug("job:", repr(e))
        if self.manager:
            GLib.idle_add(self.manager._finished, self)

    def scan(self, files):
        """Counts files and bytes for the progress display."""
        stack = list(files)
        while stack:
            self.check()
            f = stack.pop()
            try:
                i = f.query_info("standard::type,standard::size", NOFOLLOW, self.cancel)
            except GLib.Error:
                continue
            self.total_files += 1
            if i.get_file_type() == FT.DIRECTORY:
                try:
                    en = f.enumerate_children("standard::name,standard::type,standard::size", NOFOLLOW, self.cancel)
                    for c in en:
                        self.check()
                        if c.get_file_type() == FT.DIRECTORY:
                            stack.append(f.get_child(c.get_name()))
                        else:
                            self.total_files += 1
                            self.total_bytes += c.get_size()
                    en.close(None)
                except GLib.Error:
                    pass
            else:
                self.total_bytes += i.get_size()


class Transfer(Job):
    """Copy or move."""
    queued = True

    def __init__(self, sources, dest, move=False, duplicate=False, targets=None):
        super().__init__()
        self.sources = outermost(sources) if move and not targets else list(sources)
        self.dest, self.move, self.duplicate = dest, move, duplicate
        self.targets = targets          # exact target files (undo of a move)
        self.created = []               # (source, target) that did not exist before
        self.moved = []                 # (source, target, replaced an existing file?)
        n = len(self.sources)
        name = GLib.filename_display_name(self.sources[0].get_basename() or "") if n == 1 else n
        to = model.location_title(dest.get_uri()) if dest else ""
        if not dest:
            self.title = _("Restoring files")
        elif n == 1:
            self.title = (_("Moving “%s” to “%s”") if move else _("Copying “%s” to “%s”")) % (name, to)
        else:
            self.title = (_("Moving %d items to “%s”") if move else _("Copying %d items to “%s”")) % (n, to)

    def work(self):
        if not self.move or not self._same_drive():
            self.scan(self.sources)
        else:
            self.total_files = len(self.sources)
        for n, src in enumerate(self.sources):
            self.check()
            if self.targets:
                dst = self.targets[n]
                par = dst.get_parent()
                if par and not exists(par):
                    self.attempt(lambda: par.make_directory_with_parents(self.cancel), par, "folder")
            else:
                folder = self.dest
                name = src.get_basename()
                same = src.get_parent() is not None and src.get_parent().equal(folder)
                if same and self.move:
                    continue
                if same or self.duplicate:
                    name = free_name(folder, name, ftype(src) == FT.DIRECTORY, copy=True)
                dst = folder.get_child(name)
            self.results.append(dst.get_uri())
            self.item(src, dst)

    def _same_drive(self):
        try:
            d = self.dest or self.targets[0].get_parent()
            did = d.query_info("id::filesystem", 0, None).get_attribute_string("id::filesystem")
            return all(s.query_info("id::filesystem", NOFOLLOW, None).get_attribute_string("id::filesystem") == did
                       for s in self.sources)
        except GLib.Error:
            return False

    # -- one file or folder; True = arrived completely
    def item(self, src, dst):
        self.check()
        st = ftype(src)
        if st == FT.UNKNOWN:
            if not self.attempt(lambda: src.query_info("standard::type", NOFOLLOW, self.cancel), src, "read"):
                return False
            st = ftype(src)
        if st == FT.DIRECTORY and (dst.equal(src) or dst.has_prefix(src) or self._inside(src, dst)):
            self.ask(Question("error", sub="inside", file=src, final=True,
                              message=_("A folder cannot be copied or moved into itself.")))
            return False
        dt = ftype(dst)
        replace = False
        if dt != FT.UNKNOWN:
            if self._same_file(src, dst):
                return False
            merge = st == FT.DIRECTORY and dt == FT.DIRECTORY
            mixed = (st == FT.DIRECTORY) != (dt == FT.DIRECTORY)
            q = Question("conflict", sub="merge" if merge else "mixed" if mixed else "file", src=src, dst=dst,
                         merge=merge, mixed=mixed)
            a = self.ask(q)
            if a == "skip" or (mixed and a == "replace"):
                return False
            if a == "rename":
                name = q.new_name if q.new_name and not q.all else None
                if not name or "/" in name or exists(dst.get_parent().get_child(name)):
                    name = free_name(dst.get_parent(), dst.get_basename(), st == FT.DIRECTORY)
                new = dst.get_parent().get_child(name)
                if self.results and self.results[-1] == dst.get_uri():
                    self.results[-1] = new.get_uri()
                dst, dt = new, FT.UNKNOWN
            elif merge:
                return self.folder(src, dst, True)
            else:
                replace = True
        if self.move and self._rename(src, dst, replace):
            return True
        if st == FT.DIRECTORY:
            return self.folder(src, dst, False)
        return self.file(src, dst, replace)

    def _inside(self, src, dst):
        """The same through links: is the target folder inside the source?"""
        a, b = src.get_path(), dst.get_parent().get_path() if dst.get_parent() else None
        if not a or not b:
            return False
        a, b = os.path.realpath(a), os.path.realpath(b)
        return b == a or b.startswith(a + "/")

    def _same_file(self, a, b):
        if a.equal(b):
            return True
        x = file_id(a)
        if x is None or x != file_id(b):
            return False
        pa, pb = a.get_path(), b.get_path()
        if pa and pb:                   # hard links and links to the file are different directory entries
            return os.path.join(os.path.realpath(os.path.dirname(pa)), os.path.basename(pa)) == \
                os.path.join(os.path.realpath(os.path.dirname(pb)), os.path.basename(pb)) or os.path.islink(pb)
        return True

    def _rename(self, src, dst, replace):
        """Moving on the same drive is only a new name. False = has to be copied"""
        flags = CF.NOFOLLOW_SYMLINKS | CF.NO_FALLBACK_FOR_MOVE | (CF.OVERWRITE if replace else CF.NONE)
        try:
            src.move(dst, flags, self.cancel, None)
        except GLib.Error as e:
            if is_err(e, IOE.CANCELLED):
                raise Cancelled()
            return False
        self.moved.append((src, dst, replace))
        self.done_files += 1
        return True

    def folder(self, src, dst, merging):
        before = len(self.moved)
        if not merging:
            if not self.attempt(lambda: dst.make_directory(self.cancel), dst, "folder"):
                return False
            if not self.move:
                self.created.append((src, dst))
        ok, names = True, []

        def read():
            names.clear()
            en = src.enumerate_children("standard::name", NOFOLLOW, self.cancel)
            for c in en:
                names.append(c.get_name())
            en.close(None)
        if not self.attempt(read, src, "read"):
            return False
        for n in names:
            ok = self.item(src.get_child(n), dst.get_child(n)) and ok
        if not merging:
            try:
                src.copy_attributes(dst, CF.NOFOLLOW_SYMLINKS | CF.ALL_METADATA, self.cancel)
            except GLib.Error as e:
                debug("attributes:", e.message)
        self._marks(src, dst)
        self.done_files += 1
        if self.move and ok:
            # only an empty folder can be removed this way – nothing gets lost
            ok = self.attempt(lambda: src.delete(self.cancel), src, "delete")
            if ok and not merging:      # undo then takes back the folder as a whole
                self.moved[before:] = [(src, dst, False)]
        return ok

    def file(self, src, dst, replace):
        base = self.done_bytes

        def progress(cur, _total, *_a):
            self.done_bytes = base + cur
            if not self._run.is_set():
                self._run.wait()

        flags = CF.NOFOLLOW_SYMLINKS | CF.ALL_METADATA

        def copy():
            self.done_bytes = base
            target = dst
            if replace:
                target = dst.get_parent().get_child(".monterra-%d-%d.part" % (os.getpid(), time.monotonic_ns()))
            try:
                src.copy(target, flags, self.cancel, progress, None)
                if replace:
                    target.move(dst, CF.OVERWRITE | CF.NOFOLLOW_SYMLINKS | CF.NO_FALLBACK_FOR_MOVE, None, None)
            except GLib.Error as e:
                if replace or not is_err(e, IOE.EXISTS):       # remove the incomplete copy
                    try:
                        target.delete(None)
                    except GLib.Error:
                        pass
                raise

        if not self.attempt(copy, src, "copy"):
            return False
        try:
            self.done_bytes = base + src.query_info("standard::size", NOFOLLOW, None).get_size()
        except GLib.Error:
            pass
        self._marks(src, dst)
        self.done_files += 1
        if self.move:
            if not self.attempt(lambda: src.delete(self.cancel), src, "delete"):
                return False
            self.moved.append((src, dst, replace))
        elif not replace:
            self.created.append((src, dst))
        return True

    def _marks(self, src, dst):
        """Tag, own icon and emblems. GLib leaves them behind when it copies a file."""
        try:
            i = src.query_info("metadata::*", NOFOLLOW, None)
            if i.list_attributes("metadata"):
                dst.set_attributes_from_info(i, NOFOLLOW, None)
                self.marked.append(dst.get_uri())
        except GLib.Error as e:
            debug("marks:", e.message)

    def make_undo(self):
        if self.move:
            pairs = [(s, d) for s, d, r in self.moved]
            if not pairs:
                return None
            n = len(self.sources)
            return (ngettext("Move of %d item", "Move of %d items", n),
                    lambda: Transfer([d for s, d in pairs], None, True, targets=[s for s, d in pairs]),
                    lambda: Transfer([s for s, d in pairs], None, True, targets=[d for s, d in pairs]))
        tops = []
        for s, d in self.created:       # only what was not there before
            if not any(d.has_prefix(t) for _s, t in tops):
                tops.append((s, d))
        if not tops:
            return None
        return (ngettext("Copy of %d item", "Copy of %d items", len(self.sources)),
                lambda: Trash([d for s, d in tops]),
                lambda: Transfer([s for s, d in tops], None, False, targets=[d for s, d in tops]))


class Link(Job):
    def __init__(self, sources, dest):
        super().__init__()
        self.sources, self.dest = list(sources), dest
        self.title = _("Creating links")
        self.made = []

    def work(self):
        for s in self.sources:
            path = s.get_path()
            name = s.get_basename()
            if s.get_parent() and s.get_parent().equal(self.dest):
                name = _("Link to %s") % name
            name = free_name(self.dest, name, ftype(s) == FT.DIRECTORY)
            d = self.dest.get_child(name)
            if path is None:
                raise GLib.Error(_("Links can only be made to files on this computer."))
            if self.attempt(lambda: d.make_symbolic_link(path, self.cancel), d, "link"):
                self.made.append(d)
                self.results.append(d.get_uri())

    def make_undo(self):
        if not self.made:
            return None
        made = list(self.made)
        return (_("Create link"), lambda: Trash(made), lambda: Link(self.sources, self.dest))


class Trash(Job):
    def __init__(self, files):
        super().__init__()
        self.files = outermost(files)
        self.title = _("Moving to the trash")
        self.trashed = []

    def work(self):
        self.total_files = len(self.files)
        for f in self.files:
            self.check()
            t = int(time.time())
            while True:
                try:
                    f.trash(self.cancel)
                    self.trashed.append((f, t))
                    break
                except GLib.Error as e:
                    if is_err(e, IOE.CANCELLED):
                        raise Cancelled()
                    a = self.ask(Question("error", sub="trash", file=f, message=e.message,
                                          can_delete=exists(f)))
                    if a == "delete":
                        Delete.remove(self, f)
                        break
                    if a != "retry":
                        break
            self.done_files += 1

    def make_undo(self):
        if not self.trashed:
            return None
        items = list(self.trashed)
        return (ngettext("Move %d item to the trash", "Move %d items to the trash", len(items)),
                lambda: Restore(origins=items), lambda: Trash([f for f, _t in items]))


class Delete(Job):
    """Deletes for good."""

    def __init__(self, files):
        super().__init__()
        self.files = outermost(files)
        self.title = _("Deleting")

    def work(self):
        if len(self.files) == 1 and self.files[0].get_uri() == model.TRASH:
            self.title = _("Emptying the trash")
            en = self.files[0].enumerate_children("standard::name", NOFOLLOW, self.cancel)
            self.files = [en.get_child(i) for i in en]
            in_trash = True
        else:
            in_trash = all(f.get_uri().startswith("trash:") for f in self.files)
        if in_trash:
            # the trash deletes whole folders by itself
            self.total_files = len(self.files)
            for f in self.files:
                self.attempt(lambda: f.delete(self.cancel), f, "delete")
                self.done_files += 1
            return
        self.scan(self.files)
        self.total_bytes = 0
        for f in self.files:
            self.remove(f)

    def remove(self, f):
        self.check()
        if ftype(f) == FT.DIRECTORY:         # a link to a folder is not a folder here
            names = []

            def read():
                names.clear()
                en = f.enumerate_children("standard::name", NOFOLLOW, self.cancel)
                for c in en:
                    names.append(c.get_name())
                en.close(None)
            if not self.attempt(read, f, "read"):
                return False
            if not all([Delete.remove(self, f.get_child(n)) for n in names]):
                return False
        ok = self.attempt(lambda: f.delete(self.cancel), f, "delete")
        self.done_files += 1
        return ok


class Restore(Transfer):
    """Back from the trash. files: trash:/// addresses, or origins: [(original file, time)]"""

    def __init__(self, files=(), origins=None):
        super().__init__([Gio.File.new_for_uri("trash:///x")], None, True)
        self.trash_files, self.origins = list(files), origins
        self.infos = {}                 # file in the trash -> its .trashinfo
        self.title = _("Restoring from the trash")

    def work(self):
        src, dst = [], []
        if self.origins is not None:
            # Undo: look into the trash folders directly. trash:/// lists new files with a delay
            # and misses some when the same name is trashed twice in a row.
            for f, t in self.origins:
                hit = self._find(f, t)
                if hit:
                    src.append(Gio.File.new_for_path(hit[0]))
                    dst.append(f)
                    self.infos[src[-1].get_uri()] = hit[1]
                else:
                    self.errors.append((f.get_uri(), _("not found in the trash")))
        else:
            for f in self.trash_files:
                i = f.query_info("trash::orig-path", NOFOLLOW, self.cancel)
                p = i.get_attribute_byte_string("trash::orig-path")
                if p:
                    src.append(f)
                    dst.append(Gio.File.new_for_path(p))
        self.sources, self.targets = src, dst
        if src:
            try:
                super().work()
            finally:
                for s, _d, _r in self.moved:
                    info = self.infos.get(s.get_uri())
                    if info:
                        try:
                            os.unlink(info)
                        except OSError:
                            pass

    def _find(self, f, t):
        """(file in the trash, its .trashinfo) for a file trashed at time t"""
        path = f.get_path()
        if not path:
            return None
        parent = os.path.dirname(path)
        path = os.path.join(os.path.realpath(parent), os.path.basename(path))
        dirs = [(os.path.join(GLib.get_user_data_dir(), "Trash"), None)]
        top = parent
        while not os.path.exists(top):
            top = os.path.dirname(top)
        top = os.path.realpath(top)
        while not os.path.ismount(top):
            top = os.path.dirname(top)
        dirs += [(os.path.join(top, ".Trash", str(os.getuid())), top), (os.path.join(top, ".Trash-%d" % os.getuid()), top)]
        best = None
        for d, root in dirs:
            try:
                names = [n for n in os.listdir(os.path.join(d, "info")) if n.endswith(".trashinfo")]
            except OSError:
                continue
            for n in names:
                info = os.path.join(d, "info", n)
                kf = GLib.KeyFile()
                try:
                    if os.path.getmtime(info) < t - 2:
                        continue
                    kf.load_from_file(info, GLib.KeyFileFlags.NONE)
                    p = os.fsdecode(unquote_to_bytes(kf.get_value("Trash Info", "Path")))
                except (GLib.Error, OSError):
                    continue
                if root and not os.path.isabs(p):
                    p = os.path.join(root, p)
                if os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)) != path:
                    continue
                real = os.path.join(d, "files", n[:-10])
                m = os.path.getmtime(info)
                if os.path.lexists(real) and (best is None or m < best[2]):
                    best = (real, info, m)
        return best

    def make_undo(self):
        back = [d for s, d, _r in self.moved]
        if not back:
            return None
        again = []

        def undo():
            again.append(Trash(back))
            return again[-1]
        # by the time of this undo: an older file of the same name may lie in the trash as well
        return (_("Restore from the trash"), undo, lambda: Restore(origins=list(again[-1].trashed)))


class Rename(Job):
    """pairs: [(file, new name)] – also swaps names safely (a -> b, b -> a)."""

    def __init__(self, pairs):
        super().__init__()
        self.pairs = list(pairs)
        self.title = _("Renaming")
        self.done = []

    def work(self):
        self.total_files = len(self.pairs)
        olds = {f.get_uri() for f, _n in self.pairs}
        plan, news = [], set()
        for f, name in self.pairs:
            d = f.get_parent().get_child(name)
            if d.equal(f):
                continue
            if d.get_uri() in news or (exists(d) and d.get_uri() not in olds and not self._case_only(f, d)):
                raise GLib.Error(_("The name “%s” is already in use.") % name)
            news.add(d.get_uri())
            plan.append((f, name, d))
        now = []                        # [original file, where it is at the moment, new name]
        try:
            # files whose old name is somebody's new name step aside first
            for f, name, _d in plan:
                now.append([f, self._aside(f) if f.get_uri() in news else f, name])
            for x in now:
                x[1] = x[1].set_display_name(x[2], self.cancel)
                self.done.append((x[0], x[1]))
                self.results.append(x[1].get_uri())
                self.done_files += 1
        except GLib.Error:
            self._give_back(now)
            raise

    @staticmethod
    def _aside(f):
        return f.set_display_name(".monterra-%d-%d" % (os.getpid(), time.monotonic_ns()), None)

    def _give_back(self, now):
        """All or nothing: after an error every file gets its old name again"""
        self.done, self.results = [], []
        away = [x for x in now if not x[1].equal(x[0])]
        for step in (lambda x: self._aside(x[1]), lambda x: x[1].set_display_name(x[0].get_basename(), None)):
            for x in away:
                try:
                    x[1] = step(x)
                except GLib.Error as e:
                    debug("old name:", e.message)

    def _case_only(self, a, b):
        return a.get_basename().casefold() == b.get_basename().casefold() and file_id(a) == file_id(b)

    def make_undo(self):
        if not self.done:
            return None
        d = list(self.done)
        return (ngettext("Rename %d item", "Rename %d items", len(d)),
                lambda: Rename([(new, old.get_basename()) for old, new in d]),
                lambda: Rename([(old, new.get_basename()) for old, new in d]))


class Create(Job):
    """New folder, empty file, or file from a template or from data"""

    def __init__(self, folder, name, template=None, directory=False, data=None):
        super().__init__()
        self.folder, self.name, self.template, self.directory = folder, name, template, directory
        self.data = data
        self.title = _("Creating “%s”") % name
        self.made = None

    def work(self):
        name = self.name
        while True:
            name = free_name(self.folder, name, self.directory)
            f = self.folder.get_child(name)
            try:
                if self.directory:
                    f.make_directory(self.cancel)
                elif self.template:
                    self.template.copy(f, CF.TARGET_DEFAULT_PERMS, self.cancel, None, None)
                else:
                    s = f.create(Gio.FileCreateFlags.NONE, self.cancel)
                    if self.data:
                        s.write_all(self.data, self.cancel)
                    s.close(None)
                break
            except GLib.Error as e:
                if not is_err(e, IOE.EXISTS):
                    raise
        self.made = f
        self.results.append(f.get_uri())

    def make_undo(self):
        if not self.made:
            return None
        f = self.made
        return (_("Create “%s”") % self.name, lambda: Trash([f]),
                lambda: Create(self.folder, self.name, self.template, self.directory, self.data))


class Permissions(Job):
    """Changes modes: file_mode / dir_mode are functions old -> new mode; also owner and group."""

    def __init__(self, files, file_mode=None, dir_mode=None, recursive=False, uid=None, gid=None, saved=None):
        super().__init__()
        self.files, self.file_mode, self.dir_mode, self.recursive = list(files), file_mode, dir_mode, recursive
        self.uid, self.gid, self.saved = uid, gid, saved
        self.title = _("Changing permissions")
        self.old = []

    def work(self):
        if self.saved:
            for f, mode in reversed(self.saved):        # folders that were closed at last
                self.attempt(lambda: self._set(f, mode), f, "perms")
            return
        for f in self.files:
            self.one(f, top=True)

    def _set(self, f, mode):
        f.set_attribute_uint32("unix::mode", mode, Gio.FileQueryInfoFlags.NONE, self.cancel)

    def one(self, f, top=False):
        self.check()
        try:
            i = f.query_info("standard::type,unix::mode", NOFOLLOW, self.cancel)
        except GLib.Error:
            return
        t = i.get_file_type()
        if t == FT.SYMBOLIC_LINK:
            if not top:
                return
            try:
                i = f.query_info("standard::type,unix::mode", Gio.FileQueryInfoFlags.NONE, self.cancel)
            except GLib.Error:
                return
            t = i.get_file_type()
        d = t == FT.DIRECTORY
        for attr, v in (("unix::uid", self.uid), ("unix::gid", self.gid)):
            if v is not None:
                self.attempt(lambda: f.set_attribute_uint32(attr, v, Gio.FileQueryInfoFlags.NONE, self.cancel), f, "perms")
        old = i.get_attribute_uint32("unix::mode")
        fn = self.dir_mode if d else self.file_mode
        new = fn(old & 0o7777) if fn else old & 0o7777

        def apply():
            if new != old & 0o7777:
                if self.attempt(lambda: self._set(f, new), f, "perms"):
                    self.old.append((f, old & 0o7777))
        # open the folder first, so that its contents can be reached; close it last
        last = d and new & 0o700 != 0o700
        if not last:
            apply()
        if d and self.recursive:
            try:
                en = f.enumerate_children("standard::name", NOFOLLOW, self.cancel)
                for c in [en.get_child(x) for x in en]:
                    self.one(c)
            except GLib.Error as e:
                self.errors.append((f.get_uri(), e.message))
        if last:
            apply()

    def make_undo(self):
        if not self.old:
            return None
        old = list(self.old)
        return (_("Change permissions"), lambda: Permissions([], saved=old),
                lambda: Permissions(self.files, self.file_mode, self.dir_mode, self.recursive, self.uid, self.gid))


class Manager:
    """Starts jobs, keeps the order of copy jobs and the undo history. Lives in the main thread."""

    def __init__(self):
        self.jobs = []
        self.undo_stack, self.redo_stack = [], []
        self.ask = None                 # set by the user interface
        self.listeners = []             # fn(job, event)  event: start, end
        self.parallel = lambda: False

    def add(self, job, on_done=None, history=True):
        job.manager = self
        job.on_done = on_done
        job.history = history
        self.jobs.append(job)
        self._tell(job, "start")
        self._next()
        return job

    def _tell(self, job, ev):
        for fn in list(self.listeners):
            fn(job, ev)

    def _next(self):
        busy = any(j.queued and j.state == "running" for j in self.jobs)
        for j in self.jobs:
            if j.state != "waiting":
                continue
            if j.queued and busy and not self.parallel():
                continue
            if j.queued:
                busy = True
            self.start(j)

    def start(self, j):
        if j.state == "waiting":
            j.state = "running"
            threading.Thread(target=j.run, daemon=False).start()

    def stop(self, j):
        j.stop()
        if j.state == "waiting":
            j.state = "cancelled"
            self._finished(j)

    def _finished(self, j):
        if j in self.jobs:
            self.jobs.remove(j)
        moves = getattr(j, "moved", None) or getattr(j, "done", None)
        if moves and (isinstance(j, Rename) or getattr(j, "move", False)):
            for m in moves:
                model.moved_uri(m[0].get_uri(), m[1].get_uri())
        if j.history is True or j.history == "redo":
            u = j.make_undo() if hasattr(j, "make_undo") else None
            if u:
                self.undo_stack.append(u)
                del self.undo_stack[:-50]
                if j.history is True:
                    self.redo_stack.clear()
        self._tell(j, "end")
        if j.on_done:
            j.on_done(j)
        self._next()
        return False

    def undo(self, on_done=None):
        if self.undo_stack and not self.jobs:
            u = self.undo_stack.pop()
            job = u[1]()

            def done(j):
                if j.state == "done":
                    self.redo_stack.append(u)
                if on_done:
                    on_done(j)
            return self.add(job, done, history=False)

    def redo(self, on_done=None):
        if self.redo_stack and not self.jobs:
            return self.add(self.redo_stack.pop()[2](), on_done, history="redo")


manager = Manager()
