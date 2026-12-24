# Monterra Files – network drives that do not answer
# License: GPL-3.0-or-later
#
# When a server disappears, its drive stays mounted, and every question about it blocks the asking program inside
# the kernel, often for minutes and without a way to end it. So nothing here touches such a drive itself: a small
# helper process asks. If the answer does not come, only the helper is stuck.
import os
import re
import subprocess
import time

from gi.repository import Gio, GLib

TYPES = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "autofs", "afs", "ceph", "glusterfs", "9p", "davfs", "ncpfs"}
FRESH = 30                      # seconds an answer counts

_table = (0.0, frozenset())
_drives = {}                    # mount point -> Drive


def _mounts():
    """Mount points of network drives; reading this list never blocks"""
    global _table
    if time.monotonic() - _table[0] > 2:
        found = set()
        try:
            with open("/proc/self/mounts", encoding="utf-8", errors="surrogateescape") as f:
                for line in f:
                    p = line.split(" ")
                    if p[2] in TYPES or p[2].startswith("fuse.") and (":" in p[0] or "ssh" in p[2] or "rclone" in p[2]):
                        # blanks and the like are written as \\040
                        found.add(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), p[1]))
        except (OSError, IndexError):
            pass
        _table = (time.monotonic(), frozenset(found))
    return _table[1]


def remote(path):
    """The mount point of the network drive the path lies on, or None. Links are followed by hand: only up to the drive."""
    mounts = _mounts()
    if not path or not mounts:
        return None
    todo, cur, links = [x for x in path.split("/") if x and x != "."][::-1], "", 0
    while todo:
        x = todo.pop()
        if x == "..":
            cur = cur.rpartition("/")[0]
            continue
        cur += "/" + x
        if cur in mounts:
            return cur
        try:
            to = os.readlink(cur)
        except OSError:
            continue
        links += 1
        if links > 40:
            return None
        cur = "" if to.startswith("/") else cur.rpartition("/")[0]
        todo += [y for y in to.split("/") if y and y != "."][::-1]
    return None


class Drive:
    def __init__(self, mount):
        self.mount = mount
        self.answered = 0.0         # time of the last answer
        self.asked = 0.0
        self.running = False
        self.space = None           # (total, free for us, free) in bytes
        self.waiting = []

    def fresh(self):
        return self.answered and time.monotonic() - self.answered < FRESH

    def ask(self, cb=None, timeout=5):
        """cb(True) as soon as the drive answers, cb(False) when it does not in time"""
        if cb and self.running and time.monotonic() - self.asked > timeout:
            cb(False)                   # somebody is waiting in vain already
            return
        if cb:
            w = [cb, 0]

            def late():
                w[1] = 0
                self.waiting.remove(w)
                cb(False)
                return False
            w[1] = GLib.timeout_add(int(timeout * 1000), late)
            self.waiting.append(w)
        if self.running:
            return
        self.running, self.asked = True, time.monotonic()
        try:
            p = Gio.Subprocess.new(["stat", "-f", "-c", "%S %b %a %f", self.mount],
                                   Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            p.communicate_utf8_async(None, None, self._answer)
        except GLib.Error:
            self._done(False)

    def _answer(self, p, res):
        try:
            _ok, out, _err = p.communicate_utf8_finish(res)
            size, total, avail, free = (int(x) for x in (out or "").split())
            self.space = total * size, avail * size, free * size
        except (GLib.Error, ValueError):
            self.space = None           # an answer too, for example “stale file handle”
        self._done(True)

    def _done(self, ok):
        self.running = False
        self.answered = time.monotonic() if ok else 0.0
        waiting, self.waiting = self.waiting, []
        for cb, source in waiting:
            GLib.source_remove(source)
            cb(ok)


def _drive(path):
    m = remote(path)
    return _drives.setdefault(m, Drive(m)) if m else None


def when_ready(path, cb, timeout=5):
    """cb(True), at once for everything that lies on this computer; cb(False) when the drive does not answer"""
    d = _drive(path)
    if d is None or d.fresh():
        cb(True)
    else:
        d.ask(cb, timeout)


def silent_ones(mounts, cb, timeout=1.5):
    """cb(set of the mount points that do not answer in time)"""
    mounts, silent = set(mounts), set()
    left = [len(mounts)]

    def answer(m, ok):
        if not ok:
            silent.add(m)
        left[0] -= 1
        if not left[0]:
            cb(silent)
    if not mounts:
        cb(silent)
    for m in mounts:
        when_ready(m, lambda ok, m=m: answer(m, ok), timeout)


def usable(path):
    """Without waiting: may the path be looked at? Drives not asked yet or not answering: no"""
    d = _drive(path)
    if d is None:
        return True
    if not d.fresh() and not d.running:
        d.ask()
    return bool(d.answered) and not (d.running and time.monotonic() - d.asked > 2)


def space(path, cb=None):
    """(total, available, free) in bytes or None. For network drives the last answer; cb() when a new one has come"""
    d = _drive(path)
    if d is None:
        try:
            s = os.statvfs(path)
        except OSError:
            return None
        return s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize, s.f_bfree * s.f_frsize
    if not d.fresh() and not d.running:
        d.ask(lambda ok: ok and cb and cb(), 60)
    return d.space if usable(path) else None


def is_folder(path):
    """For the start with an address: waits two seconds at most. None = unknown"""
    if remote(path) is None:
        return os.path.isdir(path) if os.path.exists(path) else None
    try:
        p = subprocess.Popen(["stat", "-L", "-c", "%f", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 2
        while p.poll() is None:
            if time.monotonic() > end:
                return None
            time.sleep(.02)
        out = p.stdout.read().strip()
        return int(out, 16) & 0o170000 == 0o040000 if out else None
    except (OSError, ValueError):
        return None


def drives_in(folder):
    """{name: mount point} of the network drives, or links to them, that lie directly in the folder"""
    if not _mounts():
        return {}
    out = {m.rpartition("/")[2]: m for m in _mounts() if (m.rpartition("/")[0] or "/") == os.path.realpath(folder)}
    try:
        with os.scandir(folder) as s:
            for e in s:
                if e.name not in out and e.is_symlink():
                    m = remote(os.path.join(folder, e.name))
                    if m:
                        out[e.name] = m
    except OSError:
        pass
    return out
