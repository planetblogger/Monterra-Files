# Tests of the file operations – run with: python3 tests/test_ops.py
import os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from monterra_files import ops
from monterra_files.base import GLib, Gio
from monterra_files.ops import *
F = Gio.File.new_for_path
answers, asked = [], []
def ask(job, q):
    asked.append(q)
    a = answers.pop(0) if answers else "skip"
    if callable(a): a = a(q)
    q.reply(*(a if isinstance(a, tuple) else (a,)))
manager.ask = ask
def run(job, *ans, history=True, undo=None):
    answers[:] = ans; asked.clear(); out = []
    if undo == "undo": manager.undo(out.append)
    elif undo == "redo": manager.redo(out.append)
    else: manager.add(job, out.append, history)
    c = GLib.MainContext.default(); t = time.time()
    while not out:
        c.iteration(False); time.sleep(.001)
        assert time.time() - t < 30, "timeout"
    return out[0]
def w(p, s="x"):
    os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "w").write(s)
def r(p): return open(p).read()
def tree(d):
    return sorted(os.path.relpath(os.path.join(a, x), d) for a, b, c in os.walk(d) for x in b + c)
base = tempfile.mkdtemp(dir=os.path.expanduser("~")); other = tempfile.mkdtemp(dir="/dev/shm")
def fresh():
    for b in (base, other):
        for x in os.listdir(b):
            p = os.path.join(b, x)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
B = lambda *p: os.path.join(base, *p); O = lambda *p: os.path.join(other, *p)
n = 0
def test(fn):
    global n
    fresh(); fn(); n += 1; print("ok", fn.__name__)

@test
def copy_undo_redo():
    w(B("a/x.txt"), "1"); w(B("a/sub/y"), "2"); os.symlink("x.txt", B("a/l")); os.mkdir(B("t"))
    os.chmod(B("a/x.txt"), 0o640)
    j = run(Transfer([F(B("a"))], F(B("t")))); assert j.state == "done", j.errors
    assert tree(B("a")) == tree(B("t/a")) and os.readlink(B("t/a/l")) == "x.txt"
    assert os.stat(B("t/a/x.txt")).st_mode & 0o777 == 0o640
    run(None, undo="undo"); assert not os.path.exists(B("t/a")) and os.path.exists(B("a/x.txt"))
    run(None, undo="redo"); assert r(B("t/a/sub/y")) == "2"
    run(None, undo="undo"); assert not os.path.exists(B("t/a"))
@test
def copy_same_folder():
    w(B("a.tar.gz"))
    run(Transfer([F(B("a.tar.gz"))], F(base))); run(Transfer([F(B("a.tar.gz"))], F(base)))
    assert len(tree(base)) == 3 and all(x.endswith(".tar.gz") for x in tree(base)), tree(base)
@test
def conflict_answers():
    for a, exp in (("skip", "old"), ("replace", "new")):
        w(B("s/f"), "new"); w(B("t/f"), "old")
        run(Transfer([F(B("s/f"))], F(B("t"))), a); assert r(B("t/f")) == exp and r(B("s/f")) == "new"
        assert tree(B("t")) == ["f"]
    w(B("t/f"), "old"); run(Transfer([F(B("s/f"))], F(B("t"))), "rename")
    assert r(B("t/f")) == "old" and r(B("t/f (2)")) == "new"
    run(None, undo="undo"); assert tree(B("t")) == ["f"] and r(B("t/f")) == "old"
    run(Transfer([F(B("s/f"))], F(B("t"))), ("rename", False, "own")); assert r(B("t/own")) == "new"
@test
def merge():
    w(B("s/d/a"), "A2"); w(B("s/d/b"), "B"); w(B("t/d/a"), "A1"); w(B("t/d/c"), "C")
    j = run(Transfer([F(B("s/d"))], F(B("t"))), "merge", "skip")
    assert r(B("t/d/a")) == "A1" and r(B("t/d/b")) == "B" and r(B("t/d/c")) == "C"
    run(None, undo="undo"); assert tree(B("t")) == ["d", "d/a", "d/c"]
@test
def merge_move_keeps_skipped():
    w(B("s/d/a"), "A2"); w(B("s/d/b"), "B"); w(B("t/d/a"), "A1")
    run(Transfer([F(B("s/d"))], F(B("t")), True), "merge", "skip")
    assert r(B("s/d/a")) == "A2" and r(B("t/d/a")) == "A1" and r(B("t/d/b")) == "B" and not os.path.exists(B("s/d/b"))
    run(None, undo="undo"); assert r(B("s/d/b")) == "B" and not os.path.exists(B("t/d/b"))
@test
def move_same_drive():
    w(B("s/d/a")); os.mkdir(B("t"))
    run(Transfer([F(B("s/d"))], F(B("t")), True)); assert tree(B("s")) == [] and tree(B("t")) == ["d", "d/a"]
    run(None, undo="undo"); assert tree(B("s")) == ["d", "d/a"] and tree(B("t")) == []
@test
def move_other_drive():
    w(B("d/a"), "1"); w(B("d/e/b"), "2"); os.symlink("/nope", B("d/broken")); os.symlink(B("d/e"), B("d/ln"))
    j = run(Transfer([F(B("d"))], F(other), True)); assert j.state == "done", j.errors
    assert tree(base) == [] and r(O("d/e/b")) == "2" and os.readlink(O("d/broken")) == "/nope" and os.path.islink(O("d/ln"))
    run(None, undo="undo"); assert r(B("d/a")) == "1" and r(B("d/e/b")) == "2", tree(base)
@test
def move_other_drive_replace():
    w(B("f"), "new"); w(O("f"), "old"); run(Transfer([F(B("f"))], F(other), True), "replace")
    assert r(O("f")) == "new" and tree(base) == [] and tree(other) == ["f"]
@test
def into_itself():
    w(B("a/x")); os.mkdir(B("a/b"))
    for mv in (False, True):
        run(Transfer([F(B("a"))], F(B("a/b")), mv)); assert tree(base) == ["a", "a/b", "a/x"], tree(base)
    os.symlink(B("a/b"), B("ln")); run(Transfer([F(B("a"))], F(B("ln")))); assert tree(B("a")) == ["b", "x"]
@test
def onto_itself():
    w(B("a/x"), "keep"); os.symlink(B("a"), B("ln"))
    for mv in (False, True):
        run(Transfer([F(B("a/x"))], F(B("ln")), mv), "replace", "replace"); assert r(B("a/x")) == "keep", mv
    w(B("t/y"), "z"); os.symlink(B("t/y"), B("a/y"))
    run(Transfer([F(B("t/y"))], F(B("a"))), "replace"); assert r(B("t/y")) == "z"
    run(Transfer([F(B("t/y"))], F(B("a")), True), "replace"); assert r(B("t/y")) == "z"
@test
def mixed():
    w(B("s/x"), "file"); w(B("t/x/inner"), "k"); run(Transfer([F(B("s/x"))], F(B("t")), True), "replace")
    assert r(B("t/x/inner")) == "k" and r(B("s/x")) == "file"
@test
def cancel_big():
    open(B("big"), "wb").truncate(3 << 30); w(O("big"), "old")
    j = Transfer([F(B("big"))], F(other)); GLib.timeout_add(60, lambda: j.stop() and False)
    run(j, "replace"); assert j.state == "cancelled", j.state
    assert r(O("big")) == "old" and tree(other) == ["big"], tree(other)
    j = Transfer([F(B("big"))], F(O("n")), True); os.mkdir(O("n")); GLib.timeout_add(60, lambda: j.stop() and False)
    run(j); assert j.state == "cancelled" and tree(O("n")) == [] and os.path.exists(B("big"))
@test
def pause():
    open(B("big"), "wb").truncate(400 << 20)
    j = Transfer([F(B("big"))], F(other)); j.pause(); manager.add(j); c = GLib.MainContext.default()
    t = time.time()
    while time.time() - t < .3: c.iteration(False); time.sleep(.01)
    assert j.state == "running" and tree(other) == []; j.resume()
    while j.state == "running": c.iteration(False); time.sleep(.01)
    assert os.path.getsize(O("big")) == 400 << 20
    while manager.jobs: c.iteration(False)
@test
def trash_restore():
    w(B("d/a"), "1"); w(B("f ä#%.txt"), "2")
    j = run(Trash([F(B("d")), F(B("f ä#%.txt"))])); assert j.state == "done" and tree(base) == [], asked
    j = run(None, undo="undo"); assert r(B("d/a")) == "1" and r(B("f ä#%.txt")) == "2", (j.errors, tree(base))
    run(None, undo="redo"); assert tree(base) == []; j = run(None, undo="undo"); assert len(tree(base)) == 3, (j, j.errors, j.origins, tree(base), asked)
@test
def delete_links():
    w(B("keep/k")); w(B("d/x")); os.symlink(B("keep"), B("d/ln")); os.symlink(B("keep"), B("ln2"))
    run(Delete([F(B("d")), F(B("ln2"))])); assert tree(base) == ["keep", "keep/k"]
@test
def rename():
    w(B("a"), "1"); w(B("b"), "2"); w(B("c"), "3")
    run(Rename([(F(B("a")), "b"), (F(B("b")), "a")])); assert r(B("a")) == "2" and r(B("b")) == "1"
    run(None, undo="undo"); assert r(B("a")) == "1" and r(B("b")) == "2"
    j = run(Rename([(F(B("a")), "c")])); assert j.state == "failed" and r(B("c")) == "3" and r(B("a")) == "1"
    j = run(Rename([(F(B("a")), "z"), (F(B("b")), "z")])); assert j.state == "failed" and tree(base) == ["a", "b", "c"]
    run(Rename([(F(B("a")), "b"), (F(B("b")), "d")])); assert r(B("b")) == "1" and r(B("d")) == "2"
@test
def create_link_perms():
    run(Create(F(base), "New", directory=True)); run(Create(F(base), "New", directory=True)); assert tree(base) == ["New", "New (2)"]
    run(None, undo="undo"); assert tree(base) == ["New"]
    w(B("New/f")); os.chmod(B("New/f"), 0o644)
    run(Link([F(B("New"))], F(base))); assert sum(os.path.islink(B(x)) for x in os.listdir(base)) == 1
    run(Permissions([F(B("New"))], lambda m: m & ~0o077, lambda m: m & ~0o077, True))
    assert os.stat(B("New/f")).st_mode & 0o777 == 0o600; run(None, undo="undo"); assert os.stat(B("New/f")).st_mode & 0o777 == 0o644
@test
def replace_all():
    for x in "abc": w(B("s", x), "n"); w(B("t", x), "o")
    run(Transfer([F(B("s", x)) for x in "abc"], F(B("t"))), ("replace", True)); assert len(asked) == 1 and r(B("t/c")) == "n"
@test
def no_space_or_permission():
    w(B("a"), "1"); j = run(Transfer([F(B("a"))], F("/proc"), True), "retry", "skip"); assert r(B("a")) == "1" and len(asked) == 2
    os.mkfifo(B("p")); os.mkdir(B("t")); run(Transfer([F(B("p"))], F(B("t")))); assert tree(B("t")) == []
@test
def move_other_drive_undo_complete():
    w(B("d/e/b"), "2"); os.mkdir(B("d/empty")); os.chmod(B("d/e"), 0o750)
    run(Transfer([F(B("d"))], F(other), True)); assert tree(base) == []
    run(None, undo="undo"); assert tree(base) == ["d", "d/e", "d/e/b", "d/empty"], tree(base)
    assert tree(other) == [] and os.stat(B("d/e")).st_mode & 0o777 == 0o750, tree(other)
@test
def retry_is_no_error():
    w(B("a"), "1"); os.mkdir(B("t")); os.chmod(B("t"), 0o500)
    j = run(Transfer([F(B("a"))], F(B("t"))), lambda q: os.chmod(B("t"), 0o700) or "retry")
    assert r(B("t/a")) == "1" and j.errors == [], j.errors
@test
def restore_redo_takes_the_right_one():
    w(B("same"), "old"); run(Trash([F(B("same"))])); time.sleep(3)
    w(B("same"), "new"); j = run(Trash([F(B("same"))]))
    run(Restore(origins=list(j.trashed))); assert r(B("same")) == "new"
    run(None, undo="undo"); assert tree(base) == []
    run(None, undo="redo"); assert r(B("same")) == "new", r(B("same"))
@test
def rename_failure_gives_names_back():
    w(B("a"), "1"); w(B("b"), "2"); w(B("c"), "3")
    j = run(Rename([(F(B("a")), "b"), (F(B("b")), "x" * 300)])); assert j.state == "failed"
    assert tree(base) == ["a", "b", "c"] and r(B("a")) == "1" and r(B("b")) == "2", tree(base)
    j = run(Rename([(F(B("c")), "b"), (F(B("b")), "a"), (F(B("a")), "y" * 300)])); assert j.state == "failed"
    assert [r(B(x)) for x in "abc"] == ["1", "2", "3"], tree(base)
@test
def permissions_undo_closed_folder():
    w(B("d/f")); os.chmod(B("d/f"), 0o600); os.chmod(B("d"), 0)
    run(Permissions([F(B("d"))], lambda m: 0o644, lambda m: 0o755, True)); assert os.stat(B("d/f")).st_mode & 0o777 == 0o644
    run(None, undo="undo"); assert os.stat(B("d")).st_mode & 0o777 == 0; os.chmod(B("d"), 0o700)
    assert os.stat(B("d/f")).st_mode & 0o777 == 0o600
@test
def folder_together_with_its_contents():
    a = ["d", "d/e", "d/e/f", "da", "x"]; f = [F(B(x)) for x in a]; w(B("d/e/f")); w(B("da")); w(B("x"))
    assert [os.path.basename(i.get_path()) for i in ops.outermost(f)] == ["d", "da", "x"]
    run(Transfer(f, F(other), True)); assert tree(other) == ["d", "d/e", "d/e/f", "da", "x"] and tree(base) == [], tree(other)
    run(None, undo="undo"); assert len(tree(base)) == 5; run(Trash(f)); assert tree(base) == []; run(None, undo="undo"); assert len(tree(base)) == 5
    run(Delete(f)); assert tree(base) == [] and not asked, asked
@test
def marks_go_along():
    w(B("a"), "1"); w(B("d/b"), "2"); os.mkdir(B("t")); tag = lambda f: F(f).query_info("metadata::*", 0, None).get_attribute_as_string("metadata::monterra-tags")
    for x in ("a", "d", "d/b"): F(B(x)).set_attribute_string("metadata::monterra-tags", "red", 0, None)
    if tag(B("a")) != "red": return             # no metadata service here
    j = run(Transfer([F(B("a")), F(B("d"))], F(B("t")))); assert [tag(B("t", x)) for x in ("a", "d", "d/b")] == ["red"] * 3 and len(j.marked) == 3, j.marked
    run(Transfer([F(B("a"))], F(other), True)); assert tag(other + "/a") == "red"
shutil.rmtree(base); shutil.rmtree(other)
print(n, "tests passed")
