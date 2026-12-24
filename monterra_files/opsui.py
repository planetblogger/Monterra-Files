# Monterra Files – progress window and questions of the file operations
# License: GPL-3.0-or-later
from .base import (GLib, Gtk, Pango, _, css, fmt_date, fmt_duration, fmt_size, icon_button, label, now)
from . import model, ops
from .preview import Picture


def name_of(f):
    return GLib.filename_display_name(f.get_basename() or f.get_uri())


class JobRow(Gtk.Box):
    def __init__(self, job):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=14)
        self.job = job
        self.t0, self.b0, self.speed = now(), 0, 0.0
        self.title = label(job.title, "mf-job-title", ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.title.set_max_width_chars(48)
        self.pack_start(self.title, False, False, 0)
        h = Gtk.Box(spacing=8)
        self.bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER, pulse_step=0.06)
        h.pack_start(self.bar, True, True, 0)
        self.pause = icon_button("pause", _("Pause"), self._pause)
        self.now = icon_button("play", _("Start now"), lambda: ops.manager.start(job))
        h.pack_end(icon_button("close", _("Cancel"), lambda: ops.manager.stop(job)), False, False, 0)
        h.pack_end(self.pause, False, False, 0)
        h.pack_end(self.now, False, False, 0)
        self.pack_start(h, False, False, 0)
        self.info = label("", "mf-dim", ellipsize=Pango.EllipsizeMode.MIDDLE)
        self.pack_start(self.info, False, False, 0)
        self.show_all()
        self.tick()

    def _pause(self):
        j = self.job
        j.resume() if j.paused else j.pause()
        self.pause.get_child().set_from_icon_name("monterra-files-%s-symbolic" % ("play" if j.paused else "pause"),
                                                  Gtk.IconSize.MENU)
        self.pause.set_tooltip_text(_("Continue") if j.paused else _("Pause"))
        self.tick()

    def tick(self):
        j = self.job
        self.title.set_text(j.title)
        wait = j.state == "waiting"
        self.now.set_visible(wait)
        self.pause.set_visible(not wait)
        if wait:
            self.info.set_text(_("Waiting for another operation"))
            return
        if j.paused:
            self.info.set_text(_("Paused"))
            return
        t = now()
        if t - self.t0 > 0.4:
            v = max(0, j.done_bytes - self.b0) / (t - self.t0)
            self.speed = v if not self.speed else self.speed * 0.8 + v * 0.2
            self.t0, self.b0 = t, j.done_bytes
        if j.total_bytes:
            self.bar.set_fraction(min(1, j.done_bytes / j.total_bytes))
            txt = _("%s of %s") % (fmt_size(j.done_bytes), fmt_size(j.total_bytes))
            if self.speed > 1000:
                left = (j.total_bytes - j.done_bytes) / self.speed
                txt += " – " + _("%s/s, about %s left") % (fmt_size(int(self.speed)), fmt_duration(left))
        elif j.total_files > 1:
            self.bar.set_fraction(min(1, j.done_files / j.total_files))
            txt = _("%d of %d") % (min(j.done_files, j.total_files), j.total_files)
        else:
            self.bar.pulse()
            txt = ""
        self.info.set_text(txt)


class Progress:
    """Shows a small window when an operation takes longer than a moment"""

    def __init__(self, app):
        self.app, self.win, self.rows = app, None, {}
        self.timer = 0
        ops.manager.listeners.append(self._event)
        ops.manager.ask = self.ask
        self.asking = 0

    def _event(self, job, ev):
        if ev == "start":
            self.app.hold()
            job.shown_at = now()
            if not self.timer:
                self.timer = GLib.timeout_add(200, self.tick)
        else:
            self.app.release()
            r = self.rows.pop(job, None)
            if r:
                r.destroy()
            if self.win and not self.rows:
                self.win.hide()
            if self.win and self.rows:
                self.win.resize(1, 1)
        self.app.each_window(lambda w: w.jobs_changed())

    def fraction(self):
        j = [x for x in ops.manager.jobs if x.total_bytes]
        t = sum(x.total_bytes for x in j)
        return sum(x.done_bytes for x in j) / t if t else 0

    def tick(self):
        jobs = ops.manager.jobs
        for j in jobs:
            if j not in self.rows and not self.asking and now() - j.shown_at > 0.9:
                self._add(j)
        for r in self.rows.values():
            r.tick()
        self.app.each_window(lambda w: w.jobs_changed())
        if not jobs:
            self.timer = 0
            return False
        return True

    def _add(self, job):
        if self.win is None:
            self.win = Gtk.Window(title=_("File operations"), resizable=False, type_hint=1)
            self.win.set_focus_on_map(False)        # only shows something: the main window stays active
            self.win.set_default_size(440, -1)
            css(self.win, "mf-window")
            self.win.set_position(Gtk.WindowPosition.CENTER)
            self.win.connect("delete-event", lambda w, _e: w.hide() or True)
            self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self.box.set_size_request(440, -1)
            self.win.add(self.box)
            self.box.show()
        r = JobRow(job)
        self.rows[job] = r
        self.box.pack_start(r, False, False, 0)
        w = self.app.get_active_window()
        if len(self.rows) == 1 and w and w is not self.win:
            self.win.set_transient_for(w if isinstance(w, Gtk.Window) else None)
        self.win.show()

    def show(self):
        for j in ops.manager.jobs:
            if j not in self.rows:
                self._add(j)
        if self.win and self.rows:
            self.win.present()

    # ------------------------------------------------------------ questions
    def parent(self):
        w = self.app.get_active_window()
        return w or (self.win if self.win and self.win.get_visible() else None)

    def ask(self, job, q):
        self.asking += 1
        d = self._conflict(job, q) if q.kind == "conflict" else self._error(job, q)
        job.cancel.connect(lambda *_a: GLib.idle_add(self._close, d, q))
        d.show_all()
        d.present()
        return False

    def _close(self, d, q):
        if not q.event.is_set():
            self._answer(d, q, "cancel")
        return False

    def _answer(self, d, q, *a):
        if not q.event.is_set():
            self.asking -= 1
            q.reply(*a)
            d.destroy()

    def _error(self, job, q):
        p = self.parent()
        titles = {"copy": _("“%s” could not be copied"), "read": _("“%s” could not be read"),
                  "delete": _("“%s” could not be deleted"), "folder": _("The folder “%s” could not be created"),
                  "trash": _("“%s” cannot be moved to the trash"), "link": _("The link “%s” could not be created"),
                  "perms": _("The permissions of “%s” could not be changed"),
                  "inside": _("“%s” cannot be placed here")}
        d = Gtk.MessageDialog(transient_for=p, message_type=Gtk.MessageType.WARNING, buttons=Gtk.ButtonsType.NONE,
                              text=titles.get(q.sub, "%s") % name_of(q.file))
        d.format_secondary_text(q.message)
        many = job.total_files > 1
        d.add_button(_("Cancel"), 1)
        d.add_button(_("Skip"), 2)
        if not q.final:
            if many:
                d.add_button(_("Skip all"), 3)
            if q.sub == "trash" and q.can_delete:
                css(d.add_button(_("Delete permanently"), 5), "destructive-action")
                if many:
                    css(d.add_button(_("Delete all"), 6), "destructive-action")
            else:
                d.add_button(_("Try again"), 4)

        def resp(_d, r):
            self._answer(d, q, *{2: ("skip",), 3: ("skip", True), 4: ("retry",), 5: ("delete",),
                                 6: ("delete", True)}.get(r, ("cancel",)))
        d.connect("response", resp)
        return d

    def _conflict(self, job, q):
        name, folder = name_of(q.dst), model.location_title(q.dst.get_parent().get_uri())
        a, b = model.query_item(q.dst), model.query_item(q.src)
        d = Gtk.Dialog(transient_for=self.parent(), title="", use_header_bar=False)
        if q.merge:
            title = _("Merge folder “%s”?") % name
            text = _("“%s” already contains a folder with this name. Merging keeps the existing files and asks "
                     "before anything in it is replaced.") % folder
        elif q.mixed:
            title = _("“%s” already exists") % name
            text = _("A folder and a file with the same name cannot replace each other.")
        else:
            title = _("Replace “%s”?") % name
            text = _("“%s” already contains a file with this name.") % folder
            if a and b:
                text += " " + (_("The existing file is newer.") if a.mtime > b.mtime else
                               _("The existing file is older.") if a.mtime < b.mtime else "")
        box = d.get_content_area()
        box.set_spacing(10)
        box.set_property("margin", 18)
        box.pack_start(label(title, "mf-dialog-title", wrap=True), False, False, 0)
        t = label(text, wrap=True)
        t.set_max_width_chars(58)
        box.pack_start(t, False, False, 0)
        g = Gtk.Grid(column_spacing=14, row_spacing=12, margin_top=6)
        for n, (it, head) in enumerate(((a, _("Existing")), (b, _("New")))):
            if it is None:
                continue
            pic = Picture(64)
            pic.show_item(it)
            g.attach(pic, 0, n, 1, 1)
            v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
            v.pack_start(label(head, "mf-bold"), False, False, 0)
            if not it.is_dir:
                v.pack_start(label(_("Size: %s") % fmt_size(it.size), "mf-dim"), False, False, 0)
            v.pack_start(label(_("Modified: %s") % fmt_date(it.mtime), "mf-dim"), False, False, 0)
            g.attach(v, 1, n, 1, 1)
        box.pack_start(g, False, False, 0)
        ex = Gtk.Expander(label=_("Choose a new name"))
        e = Gtk.Entry(text=ops.free_name(q.dst.get_parent(), q.dst.get_basename()), margin_top=6)
        ex.add(e)
        box.pack_start(ex, False, False, 0)
        every = Gtk.CheckButton(label=_("Do this for all further conflicts"))
        if len(getattr(job, "sources", ())) > 1 or not q.merge and job.total_files != 1:
            box.pack_start(every, False, False, 0)
        d.add_button(_("Cancel"), 1)
        d.add_button(_("Skip"), 2)
        keep = d.add_button(_("Keep both"), 3)
        if not q.mixed:
            css(d.add_button(_("Merge") if q.merge else _("Replace"), 4), "suggested-action")
            d.set_default_response(4)
        ex.connect("notify::expanded", lambda *_a: keep.set_label(_("Rename") if ex.get_expanded() else _("Keep both")))

        def resp(_d, r):
            al = every.get_active()
            if r == 3 and ex.get_expanded() and e.get_text().strip():
                self._answer(d, q, "rename", False, e.get_text().strip())
            else:
                self._answer(d, q, *{2: ("skip", al), 3: ("rename", al), 4: ("replace", al)}.get(r, ("cancel",)))
        d.connect("response", resp)
        return d
