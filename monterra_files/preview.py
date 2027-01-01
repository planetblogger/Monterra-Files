# Monterra Files – previews: details panel, large preview, quick preview (space bar)
# License: GPL-3.0-or-later
import shutil
import subprocess
import tempfile
import threading
from types import SimpleNamespace

from gi.repository import Pango, PangoCairo

from .base import (Gdk, GdkPixbuf, Gio, GLib, Gtk, TAGS, _, clear, css, debug, fmt_date, fmt_size,
                   icon_button, label, ngettext, rgba, rounded, tag_name, theme_color)
from . import model
from .thumbs import item_surface, load_scaled, pixbuf_can, surface_size

TEXT_TYPES = ("application/json", "application/xml", "application/javascript", "application/x-shellscript",
              "application/x-desktop", "application/x-yaml", "application/toml", "application/x-perl",
              "application/x-php", "application/x-ruby", "application/sql", "application/x-subrip")

_gst = None


def gst():
    """GStreamer, only loaded when the first audio or video file is previewed"""
    global _gst
    if _gst is None:
        try:
            import gi
            gi.require_version("Gst", "1.0")
            from gi.repository import Gst
            Gst.init(None)
            _gst = Gst
        except (ImportError, ValueError):
            _gst = False
    return _gst


def media_info(uri):
    """[(name, value)] of an audio or video file; runs in a thread"""
    if not gst():
        return []
    try:
        import gi
        gi.require_version("GstPbutils", "1.0")
        from gi.repository import GstPbutils
        i = GstPbutils.Discoverer.new(8 * _gst.SECOND).discover_uri(uri)
    except (ImportError, ValueError, GLib.Error):
        return []
    out = []
    v = i.get_video_streams()
    if v:
        out.append((_("Dimensions"), "%d × %d" % (v[0].get_width(), v[0].get_height())))
    if i.get_duration() and i.get_duration() < 1 << 62:
        s = i.get_duration() // _gst.SECOND
        out.append((_("Duration"), "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60) if s >= 3600
                    else "%d:%02d" % (s // 60, s % 60)))
    tags = i.get_tags()
    if tags:
        for t, name in (("title", _("Title")), ("artist", _("Artist")), ("album", _("Album"))):
            ok, val = tags.get_string(t)
            if ok and val:
                out.append((name, val))
    if v:
        out.append((_("Codec"), GstPbutils.pb_utils_get_codec_description(v[0].get_caps()) or "–"))
    return out


def details(item):
    """Extra details that need a look into the file; runs in a thread"""
    p = item.path
    if item.is_dir or not p:
        return []
    if pixbuf_can(item.ctype):
        f, w, h = GdkPixbuf.Pixbuf.get_file_info(p)
        return [(_("Dimensions"), "%d × %d" % (w, h))] if f else []
    if item.ctype.startswith(("audio/", "video/")):
        return media_info(item.target_uri)
    if item.ctype == "application/pdf" and shutil.which("pdfinfo"):
        try:
            o = subprocess.run(["pdfinfo", p], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
            return []
        n = [x.split(":")[1].strip() for x in o.splitlines() if x.startswith("Pages:")]
        return [(_("Pages"), n[0])] if n else []
    return []


class Picture(Gtk.DrawingArea):
    """Icon or preview picture of an item, fitted into the available space"""

    def __init__(self, size, radius=6):
        super().__init__()
        self.size, self.item, self.radius = size, None, radius
        self.set_size_request(size, size)
        self.connect("draw", self._draw)

    def show_item(self, item):
        self.item = item
        self.queue_draw()

    def _ready(self):
        self.queue_draw()

    def _draw(self, _w, cr):
        if not self.item:
            return False
        sc = self.get_scale_factor()
        s, pic = item_surface(self.item, self.size, sc, self._ready)
        w, h = surface_size(s, sc)
        x, y = int((self.get_allocated_width() - w) / 2), int((self.get_allocated_height() - h) / 2)
        if pic:
            rounded(cr, x, y, w, h, self.radius)
            cr.clip()
        cr.set_source_surface(s, x, y)
        cr.paint()
        return False


class TagRow(Gtk.Box):
    """Seven coloured dots to choose the tag; the same one again removes it"""

    def __init__(self, tab):
        super().__init__(spacing=2)
        self.tab, self.items, self.buttons = tab, [], {}
        for key, color, _n in TAGS:
            b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False)
            css(b, "mf-dot")
            b.set_tooltip_text(tag_name(key))
            d = Gtk.DrawingArea()
            d.set_size_request(18, 18)
            d.connect("draw", self._dot, key, color)
            b.add(d)
            b.connect("clicked", lambda _b, k=key: self.tab.toggle_tag(k, self.items))
            self.buttons[key] = d
            self.pack_start(b, False, False, 0)

    def _dot(self, _w, cr, key, color):
        on = bool(self.items) and all(i.tag == key for i in self.items)
        Gdk.cairo_set_source_rgba(cr, rgba(color))
        cr.arc(9, 9, 6.5, 0, 6.2832)
        cr.fill()
        if on:
            cr.set_source_rgba(1, 1, 1, 0.95)
            cr.set_line_width(1.8)
            cr.move_to(6, 9.2)
            cr.line_to(8.2, 11.4)
            cr.line_to(12.2, 6.8)
            cr.stroke()

    def show_items(self, items):
        self.items = items
        for d in self.buttons.values():
            d.queue_draw()


class InfoPanel:
    """Details of the selection"""

    def __init__(self, tab, picture=True):
        self.tab, self.token = tab, 0
        self.root = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        css(self.root, "mf-info")
        self.root.set_hexpand(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=16)
        self.root.add(box)
        self.pic = Picture(200) if picture else None
        if picture:
            box.pack_start(self.pic, False, False, 6)
        self.title = label("", "mf-info-title", wrap=True, selectable=True, can_focus=False)
        self.title.set_max_width_chars(24)
        self.sub = label("", "mf-dim", wrap=True)
        box.pack_start(self.title, False, False, 0)
        box.pack_start(self.sub, False, False, 0)
        self.head = label(_("Information"), "mf-info-head", margin_top=10)
        box.pack_start(self.head, False, False, 0)
        self.grid = Gtk.Grid(row_spacing=5, column_spacing=10)
        box.pack_start(self.grid, False, False, 0)
        self.taghead = label(_("Tags"), "mf-info-head", margin_top=10)
        box.pack_start(self.taghead, False, False, 0)
        self.tags = TagRow(tab)
        box.pack_start(self.tags, False, False, 0)
        self.more = Gtk.Button(label=_("More …"), relief=Gtk.ReliefStyle.NONE, halign=Gtk.Align.START, margin_top=6)
        css(self.more, "mf-link")
        self.more.connect("clicked", lambda *_a: tab.win.run("properties"))
        box.pack_start(self.more, False, False, 0)
        box.show_all()

    def _rows(self, rows):
        for k, v in rows:
            n = self.count
            a = label(k, "mf-dim", valign=Gtk.Align.START)
            b = label(v, wrap=True, xalign=1.0, hexpand=True, selectable=True, can_focus=False)
            b.set_max_width_chars(18)
            self.grid.attach(a, 0, n, 1, 1)
            self.grid.attach(b, 1, n, 1, 1)
            self.count += 1
        self.grid.show_all()

    def show(self, items):
        self.token += 1
        token = self.token
        clear(self.grid)
        self.count = 0
        vis = bool(items)
        for w in (self.head, self.grid, self.taghead, self.tags, self.more):
            w.set_visible(vis)
        self.tags.show_items(items)
        if self.pic:
            self.pic.set_visible(vis)
        if not items:
            self.title.set_text(model.location_title(self.tab.uri))
            self.sub.set_text(ngettext("%d item", "%d items", len(self.tab.view.items)) if self.tab.view else "")
            if self.pic:
                self.pic.show_item(None)
            return
        if self.pic:
            self.pic.show_item(items[0])
        if len(items) > 1:
            self.title.set_text(ngettext("%d item", "%d items", len(items)))
            self.sub.set_text(fmt_size(sum(i.size for i in items if i.size > 0)))
            for w in (self.head, self.grid):
                w.hide()
            return
        i = items[0]
        self.title.set_text(i.display)
        model.counter.want(i, lambda: self.token == token and self.sub.set_text(" – ".join(
            x for x in (i.kind, i.size_text) if x != "–")))
        self.sub.set_text(" – ".join(x for x in (i.kind, i.size_text) if x != "–"))
        rows = [(_("Created"), fmt_date(i.date("created"))), (_("Modified"), fmt_date(i.mtime)),
                (_("Opened"), fmt_date(i.date("access")))]
        self._rows([r for r in rows if r[1] != "–"])

        def work():
            d = details(i)
            GLib.idle_add(lambda: (self._rows(d) if token == self.token else None) and False)
        if not i.is_dir and i.path and i.target.is_native():
            threading.Thread(target=work, daemon=True).start()


class BigPreview:
    """Fills the available space with the contents of a file. rich = as in the quick preview: colours of the
    picture around it, a card for folders and files without a preview, page buttons by the window"""

    def __init__(self, rich=False, paged=None):
        self.token, self.item = 0, None
        self.rich, self.paged = rich, paged or (lambda: None)
        self.margin = 28 if rich else 12
        self.glow = None
        self.root = Gtk.Stack()
        self.surface = None
        self.canvas = Gtk.DrawingArea()
        self.canvas.connect("draw", self._draw)
        self.canvas.connect("size-allocate", self._resized)
        self.canvas.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        self.canvas.connect("scroll-event", self._scroll)
        self.root.add_named(self.canvas, "canvas")
        self.text = Gtk.TextView(editable=False, cursor_visible=False, monospace=True, left_margin=18, right_margin=18,
                                 top_margin=14, bottom_margin=14, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        css(self.text, "mf-text")
        sw = Gtk.ScrolledWindow()
        sw.add(self.text)
        self.root.add_named(sw, "text")
        self.media = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.root.add_named(self.media, "media")
        self.gif = Gtk.Image()
        self.root.add_named(self.gif, "gif")
        if rich:
            css(sw, "mf-ql-paper")
            css(self.media, "mf-ql-media")
            self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, margin=24)
            self.root.add_named(self.card, "card")
        self.page, self.pages, self.pdf = 1, 0, False
        self.play, self.kind = None, "icon"
        self._sz = (0, 0)
        self._t = 0
        self._acc = 0
        self.root.connect("destroy", lambda *_a: self.stop())
        self.root.show_all()

    def show(self, item):
        self.token += 1
        self.item = item
        self.stop()
        self.pdf, self.page, self.pages = False, 1, 0
        self.surface = self.glow = None
        self.paged()
        if item is None:
            self.canvas.queue_draw()
            self.root.set_visible_child_name("canvas")
            return
        c, p = item.ctype, item.path
        if item.is_dir or not p or item.size == 0:
            kind = "icon"
        elif c == "image/gif" and item.size < 20_000_000 and self._fits(p):
            kind = "gif"
        elif pixbuf_can(c):
            kind = "image"
        elif c == "application/pdf" and shutil.which("pdftoppm"):
            kind, self.pdf = "pdf", True
        elif Gio.content_type_is_a(c, "text/plain") or c in TEXT_TYPES or c.startswith("text/"):
            kind = "text"
        elif c.startswith(("audio/", "video/")) and gst():
            kind = "media"
        else:
            kind = "icon"
        self.kind = kind
        if kind == "text":
            self._load_text(p)
        elif kind == "media":
            self._load_media(item)
        elif kind == "gif":
            self.gif.set_from_file(p)
            self.root.set_visible_child_name("gif")
        elif kind == "icon" and self.rich:
            self._load_card(item)
        else:
            self.root.set_visible_child_name("canvas")
            self.canvas.queue_draw()
            if kind in ("image", "pdf"):
                self._load_picture()

    def _low(self):
        """Room for the page buttons below a page"""
        return 40 if self.rich and self.pdf else 0

    def _fits(self, path):
        """Animations are shown in their real size; larger ones would push the window apart"""
        _f, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
        a = self.root.get_allocation()
        return w <= max(480, a.width) and h <= max(360, a.height)

    def _load_card(self, i):
        """Folders and files without a preview: large icon and the most important details"""
        clear(self.card)
        token = self.token
        pic = Picture(176, 10)
        pic.show_item(i)
        self.card.pack_start(pic, False, False, 0)
        self.card.pack_start(label(i.display, "mf-ql-title", wrap=True, xalign=0.5, justify=Gtk.Justification.CENTER,
                                   max_width_chars=36), False, False, 0)
        self.card.pack_start(label(i.kind, "mf-dim", xalign=0.5), False, False, 0)
        box = css(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=14), "mf-cards")
        box.set_size_request(340, -1)
        size = label("", xalign=1.0)
        parent = i.gfile.get_parent()
        for k, v in ((_("Contents") if i.is_dir else _("Size"), size), (_("Modified"), fmt_date(i.mtime)),
                     (_("Created"), fmt_date(i.date("created"))),
                     (_("Location"), parent.get_parse_name().replace(GLib.get_home_dir(), "~", 1) if parent else "–")):
            if v == "–":
                continue
            row = css(Gtk.Box(spacing=16), "mf-prop-row")
            row.pack_start(label(k, "mf-dim"), False, False, 0)
            row.pack_start(v if isinstance(v, Gtk.Widget) else label(v, xalign=1.0, ellipsize=Pango.EllipsizeMode.MIDDLE), True, True, 0)
            box.pack_start(row, False, False, 0)
        self.card.pack_start(box, False, False, 0)
        size.set_text(i.size_text)
        model.counter.want(i, lambda: token == self.token and size.set_text(i.size_text))
        self.card.show_all()
        self.root.set_visible_child_name("card")

    def _load_text(self, p):
        token = self.token

        def work():
            try:
                with open(p, "rb") as f:
                    b = f.read(400_000)
            except OSError as e:
                b = str(e).encode()
            if b"\0" in b[:4000]:
                t = b.decode("utf-16", "replace") if b[:2] in (b"\xff\xfe", b"\xfe\xff") else _("No preview")
            else:
                try:
                    t = b.decode("utf-8")
                except UnicodeDecodeError as e:
                    t = b.decode("utf-8", "replace") if len(b) == 400_000 and e.start > len(b) - 5 else b.decode("latin-1")
            t = "\n".join(line[:3000] for line in t.replace("\0", " ").split("\n"))

            def done():
                if token == self.token:
                    self.text.get_buffer().set_text(t)
                    self.root.set_visible_child_name("text")
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def _load_picture(self):
        a = self.canvas.get_allocation()
        sc = self.canvas.get_scale_factor()
        w, h = max(200, a.width - 2 * self.margin) * sc, max(200, a.height - 2 * self.margin - self._low()) * sc
        self._sz = (a.width, a.height)
        token, item, page, pdf = self.token, self.item, self.page, self.pdf

        def work():
            pb, n, glow = None, 0, None
            try:
                if pdf:
                    with tempfile.TemporaryDirectory(prefix="monterra-files-") as d:
                        subprocess.run(["pdftoppm", "-png", "-singlefile", "-f", str(page), "-l", str(page), "-scale-to",
                                        str(min(3000, max(w, h))), item.path, d + "/p"], timeout=30,
                                       stderr=subprocess.DEVNULL)
                        pb = load_scaled(d + "/p.png", w, h)
                    n = int(dict(details(item)).get(_("Pages"), 1))
                else:
                    pb = load_scaled(item.path, w, h)
                    if self.rich and pb:        # hardly any pixels: painted large they are a soft glow
                        glow = pb.scale_simple(5, 4, GdkPixbuf.InterpType.BILINEAR).scale_simple(80, 60, GdkPixbuf.InterpType.HYPER)
            except (GLib.Error, OSError, ValueError, subprocess.SubprocessError) as e:
                debug("preview:", e)

            def done():
                if token == self.token and page == self.page and pb:
                    self.pages, self.glow = n, glow
                    self.paged()
                    self.surface = Gdk.cairo_surface_create_from_pixbuf(pb, sc, None)
                    self.canvas.queue_draw()
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def _resized(self, _w, a):
        if self.item is not None and self.kind in ("image", "pdf") and (a.width, a.height) != self._sz:
            if self._t:
                GLib.source_remove(self._t)

            def later():
                self._t = 0
                if self.item is not None and self.kind in ("image", "pdf"):
                    self._load_picture()
                return False
            self._t = GLib.timeout_add(150 if self.surface is not None else 20, later)

    def turn(self, d):
        """Next or previous page of a PDF"""
        n = max(1, min(self.pages, self.page + d))
        if self.pdf and self.pages and n != self.page:
            self.page = n
            self.paged()
            self._load_picture()

    def _scroll(self, _w, ev):
        if not self.pdf:
            return False
        ok, _dx, dy = ev.get_scroll_deltas()
        if not ok:
            dy = 1 if ev.get_scroll_direction()[1] == Gdk.ScrollDirection.DOWN else -1
        self._acc += dy
        if abs(self._acc) >= 1:
            self.turn(1 if self._acc > 0 else -1)
            self._acc = 0
        return True

    def _ready(self):
        self.canvas.queue_draw()

    def _draw(self, w, cr):
        if self.item is None:
            return False
        a, sc = w.get_allocation(), w.get_scale_factor()
        s, pic = self.surface, True
        if s is None:
            size = max(64, min(256, a.width - 40, a.height - 40))
            s, pic = item_surface(self.item, size, sc, self._ready)
        sw, sh = surface_size(s, sc)
        f = min(1, (a.width - 2 * self.margin) / sw, (a.height - 2 * self.margin - self._low()) / sh)
        r = 10 if self.rich and not self.pdf else 5
        if self.glow is not None:
            cr.save()
            win = w.get_toplevel()
            st = win.get_window().get_state() if win.get_window() else 0
            if not st & (Gdk.WindowState.FULLSCREEN | Gdk.WindowState.MAXIMIZED | Gdk.WindowState.TILED):
                rounded(cr, 0, -20, a.width, a.height + 20, 10)     # the lower corners of the window
                cr.clip()
            cr.push_group()
            cr.scale(a.width / 80, a.height / 60)
            Gdk.cairo_set_source_pixbuf(cr, self.glow, 0, 0)
            cr.paint()
            c = theme_color(w, "theme_base_color", "#202020")
            cr.set_source_rgba(c.red, c.green, c.blue, 0.62)
            cr.paint()
            cr.pop_group_to_source()
            cr.paint()
            cr.restore()
        x, y = (a.width - sw * f) / 2, (a.height - self._low() - sh * f) / 2
        if self.rich and pic:
            for k in range(16):             # soft shadow, fading out to the edge
                n = 22 * (k / 16) ** 1.7
                rounded(cr, round(x) - n, round(y) - n + 5, sw * f + 2 * n, sh * f + 2 * n, r + n)
                cr.set_source_rgba(0, 0, 0, 0.016)
                cr.fill()
        cr.save()
        cr.translate(round(x), round(y))
        cr.scale(f, f)
        if pic:
            rounded(cr, 0, 0, sw, sh, r / f)
            cr.clip()
            if self.pdf:
                cr.set_source_rgb(1, 1, 1)
                cr.paint()
        cr.set_source_surface(s, 0, 0)
        cr.paint()
        cr.restore()
        if self.pdf and s is self.surface:
            rounded(cr, round(x) + .5, round(y) + .5, sw * f - 1, sh * f - 1, 5)
            cr.set_source_rgba(0.5, 0.5, 0.5, 0.45)
            cr.set_line_width(1)
            cr.stroke()
        if self.pdf and self.pages > 1 and not self.rich:
            lay = w.create_pango_layout(_("Page %d of %d") % (self.page, self.pages))
            tw, th = lay.get_pixel_size()
            rounded(cr, (a.width - tw) / 2 - 12, a.height - th - 22, tw + 24, th + 8, 99)
            cr.set_source_rgba(0, 0, 0, 0.6)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.move_to((a.width - tw) / 2, a.height - th - 18)
            PangoCairo.show_layout(cr, lay)
        return False

    # ------------------------------------------------------------ audio and video
    def _load_media(self, item):
        Gst = gst()
        clear(self.media)
        self.play = Gst.ElementFactory.make("playbin", None)
        if self.play is None:
            self.kind = "icon"
            self.root.set_visible_child_name("canvas")
            return
        self.play.set_property("uri", item.target_uri)
        video = item.ctype.startswith("video/")
        sink = Gst.ElementFactory.make("gtksink", None) if video else None
        over = None
        if sink:
            self.play.set_property("video-sink", sink)
            over = Gtk.Overlay()
            over.add(sink.get_property("widget"))
            self.media.pack_start(over, True, True, 0)
        else:
            if video:
                self.play.set_property("video-sink", Gst.ElementFactory.make("fakesink", None))
            pic = Picture(220 if self.rich else 256, 14)
            pic.show_item(item)
            self.media.pack_start(pic, True, True, 0)
            if self.rich:
                pic.set_valign(Gtk.Align.END)
                self._song(item)
        bar = css(Gtk.Box(spacing=10, margin=10), "mf-ql-bar")
        self.playing = False
        btn = css(icon_button("play", _("Play"), lambda: self._toggle(btn)), "mf-ql-play")
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.01)
        scale.set_draw_value(False)
        scale.connect("change-value", self._seek)
        self.time = label("0:00", "mf-dim", width_chars=11)
        bar.pack_start(btn, False, False, 0)
        bar.pack_start(scale, True, True, 0)
        bar.pack_start(self.time, False, False, 0)
        if self.rich:
            bar.set_properties(halign=Gtk.Align.CENTER, margin_bottom=40)
            bar.set_size_request(440, -1)
        if self.rich and over:
            bar.set_valign(Gtk.Align.END)
            css(bar, "mf-ql-dark")
            over.add_overlay(bar)
        else:
            self.media.pack_start(bar, False, False, 0)
            if self.rich:
                bar.set_margin_bottom(70)
        self.media.show_all()
        self.play.set_state(Gst.State.PAUSED)
        token, play = self.token, self.play

        def tick():
            if token != self.token or self.play is not play:
                return False
            ok, d = play.query_duration(Gst.Format.TIME)
            ok2, t = play.query_position(Gst.Format.TIME)
            if ok and d > 0 and ok2:
                scale.set_value(t / d)
                s, e = t // Gst.SECOND, d // Gst.SECOND
                self.time.set_text("%d:%02d / %d:%02d" % (s // 60, s % 60, e // 60, e % 60))
                if t >= d - Gst.MSECOND * 50 and self.playing:
                    self._toggle(btn)
                    play.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH, 0)
            return True
        GLib.timeout_add(250, tick)
        self.root.set_visible_child_name("media")

    def _song(self, item):
        """Title and artist below the cover"""
        title = label(item.display, "mf-ql-title", xalign=0.5, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=40)
        artist = label(item.kind, "mf-dim", xalign=0.5, ellipsize=Pango.EllipsizeMode.END, max_width_chars=50, margin_bottom=8)
        self.media.pack_start(title, False, False, 2)
        self.media.pack_start(artist, False, False, 0)
        token = self.token

        def show(d):
            if token == self.token:
                title.set_text(d.get(_("Title"), item.display))
                artist.set_text(" – ".join(d[k] for k in (_("Artist"), _("Album")) if k in d) or item.kind)
            return False
        threading.Thread(target=lambda: GLib.idle_add(show, dict(media_info(item.target_uri))), daemon=True).start()

    def _toggle(self, btn):
        Gst = gst()
        self.playing = not self.playing
        self.play.set_state(Gst.State.PLAYING if self.playing else Gst.State.PAUSED)
        btn.get_child().set_from_icon_name("monterra-files-%s-symbolic" % ("pause" if self.playing else "play"),
                                           Gtk.IconSize.MENU)

    def _seek(self, _s, _t, v):
        Gst = gst()
        ok, d = self.play.query_duration(Gst.Format.TIME)
        if ok:
            self.play.seek_simple(Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
                                  int(max(0, min(1, v)) * d))
        return False

    def stop(self):
        if self.play is not None:
            self.play.set_state(gst().State.NULL)
            self.play = None


class QuickPreview(Gtk.Window):
    """Preview window for the space bar; arrow keys and buttons go to the next file"""

    def __init__(self, win):
        super().__init__(title=_("Preview"), transient_for=win, destroy_with_parent=True)
        self.win, self.items, self.at = win, [], 0
        self.fs, self._idle = False, 0
        self.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        css(self, "mf-window", "mf-ql")
        self.hb = Gtk.HeaderBar(show_close_button=True)
        self.open = css(Gtk.Button(valign=Gtk.Align.CENTER), "mf-ql-open")
        self.name = label("", ellipsize=Pango.EllipsizeMode.END, max_width_chars=26)
        self.open.add(self.name)
        self.open.connect("clicked", self._open)
        self.hb.pack_end(self.open)
        tools = css(Gtk.Box(valign=Gtk.Align.CENTER), "mf-capsule")
        share = icon_button("share", _("Share"), lambda: win._pop(share, win.share_menu()))
        tools.pack_start(share, False, False, 0)
        tools.pack_start(icon_button("expand", _("Full screen"), self._full), False, False, 0)
        self.hb.pack_end(tools)
        self.set_titlebar(self.hb)

        self.pager = css(Gtk.Box(spacing=4, halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=16, no_show_all=True),
                         "mf-ql-bar", "mf-ql-dark")
        self.number = label("")
        self.pager.pack_start(icon_button("chevron-left", _("Previous page"), lambda: self.big.turn(-1)), False, False, 0)
        self.pager.pack_start(self.number, False, False, 4)
        self.pager.pack_start(icon_button("chevron-right", _("Next page"), lambda: self.big.turn(1)), False, False, 0)
        for w in self.pager.get_children():
            w.show_all()
        self.big = BigPreview(True, self._paged)
        over = Gtk.Overlay()
        over.add(self.big.root)
        over.add_overlay(self.pager)
        self.nav = []
        for d, icon, tip, side in ((-1, "chevron-left", _("Previous"), Gtk.Align.START), (1, "chevron-right", _("Next"), Gtk.Align.END)):
            b = css(icon_button(icon, tip, lambda x=d: self._step(x)), "mf-ql-nav")
            b.set_properties(halign=side, valign=Gtk.Align.CENTER, margin=14, can_focus=False)
            over.add_overlay(b)
            self.nav.append(b)
        self.add(over)
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect("event", self._wake)
        self.connect("key-press-event", self._key)
        self.connect("window-state-event", self._state)
        self.connect("destroy", lambda *_a: self._idle and GLib.source_remove(self._idle))

    def _state(self, _w, ev):
        self.fs = bool(ev.new_window_state & Gdk.WindowState.FULLSCREEN)

    def _full(self):
        self.unfullscreen() if self.fs else self.fullscreen()

    def _wake(self, _w, ev):
        """The arrows at the sides show up while the pointer moves"""
        if ev.type in (Gdk.EventType.MOTION_NOTIFY, Gdk.EventType.ENTER_NOTIFY):
            if self._idle:
                GLib.source_remove(self._idle)
            else:
                for b in self.nav:
                    css(b, "shown")
            self._idle = GLib.timeout_add(1800, self._sleep)
        return False

    def _sleep(self):
        self._idle = 0
        for b in self.nav:
            b.get_style_context().remove_class("shown")
        return False

    def _paged(self):
        self.pager.set_visible(self.big.pdf and self.big.pages > 1)
        self.number.set_text(_("Page %d of %d") % (self.big.page, self.big.pages))

    def _open(self, *_a):
        i = self.items[self.at]
        self.close()
        self.win.tab.activate([i])

    def _step(self, d):
        """Next or previous file: within the selection, if there are several, otherwise in the folder"""
        if len(self.items) > 1:
            self.at = (self.at + d) % len(self.items)
            self._show()
        else:
            self.win.tab.move_selection(SimpleNamespace(keyval=Gdk.KEY_Right if d > 0 else Gdk.KEY_Left, state=Gdk.ModifierType(0)))

    def _fit(self, i):
        """The window opens in the shape of the picture"""
        w, h = 820, 600
        if i.path and pixbuf_can(i.ctype):
            _f, iw, ih = GdkPixbuf.Pixbuf.get_file_info(i.path)
            m = self.win.get_display().get_monitor_at_window(self.win.get_window()).get_workarea()
            if iw > 0 and ih > 0:
                k = min(1, m.width * 0.62 / iw, m.height * 0.68 / ih)
                w, h = iw * k + 56, ih * k + 104
        elif i.ctype == "application/pdf":
            w, h = 700, 820
        self.set_default_size(max(620, int(w)), max(460, int(h)))

    def show_items(self, items):
        if not items:
            return
        if not self.items:
            self._fit(items[0])
        self.items, self.at = items, 0
        self._show()

    def _show(self):
        i = self.items[self.at]
        n = _("%d of %d") % (self.at + 1, len(self.items)) if len(self.items) > 1 else "–"
        known = [x for x in (n, i.kind, i.size_text) if x != "–"]
        self.hb.set_title(i.display)
        self.hb.set_subtitle(" – ".join(known))
        app = Gio.AppInfo.get_default_for_type(i.ctype, False) if not i.is_dir else None
        self.name.set_text(_("Open with %s") % app.get_display_name() if app else _("Open"))
        self.open.set_tooltip_text(self.name.get_text() + " (%s)" % Gtk.accelerator_get_label(Gdk.KEY_Return, 0))
        self.big.show(i)
        self.show_all()
        if i.path and not i.is_dir and pixbuf_can(i.ctype):
            _f, w, h = GdkPixbuf.Pixbuf.get_file_info(i.path)
            if w > 0:
                self.hb.set_subtitle(" – ".join(known + ["%d × %d" % (w, h)]))

    def _key(self, _w, ev):
        k = ev.keyval
        if k in (Gdk.KEY_space, Gdk.KEY_Escape):
            if k == Gdk.KEY_Escape and self.fs:
                self.unfullscreen()
            else:
                self.close()
            return True
        if k in (Gdk.KEY_Page_Down, Gdk.KEY_Page_Up) and self.big.pdf:
            self.big.turn(1 if k == Gdk.KEY_Page_Down else -1)
            return True
        if k in (Gdk.KEY_f, Gdk.KEY_F11):
            self._full()
            return True
        if k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._open()
            return True
        if k in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down):
            if len(self.items) > 1:
                self._step(1 if k in (Gdk.KEY_Right, Gdk.KEY_Down) else -1)
            else:
                self.win.tab.move_selection(ev)
            return True
        return False
