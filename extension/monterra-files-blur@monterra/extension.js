// Monterra Files Blur – blurs what lies behind the transparent areas of Monterra Files.
// License: GPL-3.0-or-later
//
// Wayland does not let a program see its own position or other windows, so only Cinnamon can
// do this. Below the picture of every Monterra Files window lies a blurred copy of everything
// further down: desktop, desklets, other windows. It is live, but only drawn again when
// something down there changes. In X11 sessions the program does this itself.
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const GObject = imports.gi.GObject;
const Meta = imports.gi.Meta;

const APP = "monterra-files";
const RADIUS = 14, MENU_RADIUS = 13;            // rounded corners of windows and menus, as in style.css
const SETTINGS = GLib.build_filenamev([GLib.get_user_config_dir(), APP, "settings.json"]);
const MENUS = [Meta.WindowType.MENU, Meta.WindowType.DROPDOWN_MENU, Meta.WindowType.POPUP_MENU];
// A fine and a coarse round, each across and down. Together as strong as in X11 sessions.
const STEPS = [1.0, 2.8];
const DEFAULTS = { glass_side: 0, glass_main: 10, glass_menu: 25 };

// An effect without effect. Cinnamon leaves out the parts of a window that are covered or have
// not changed – the copies would get holes there. It does not do so for windows with an effect.
const Whole = GObject.registerClass({ GTypeName: "MonterraFilesWhole" + GLib.get_monotonic_time() },
    class extends Clutter.Effect {});

// One direction of a Gaussian blur, 25 samples; the last pass also rounds the corners.
function shader(corners) {
    const sigma = 6.5, taps = 12, w = [];
    let total = 1;
    for (let i = 1; i <= taps; i++) {
        w.push(Math.exp(-(i * i) / (2 * sigma * sigma)));
        total += 2 * w[i - 1];
    }
    const f = v => v.toFixed(7);
    let s = "uniform sampler2D tex;\nuniform float dx;\nuniform float dy;\n" +
            "uniform float aw;\nuniform float ah;\nuniform float r;\nvoid main() {\n" +
            "  vec2 uv = cogl_tex_coord_in[0].xy;\n  vec2 st = vec2(dx, dy);\n" +
            // the outermost pixels of the picture are transparent: stay away from them
            "  vec2 a = 3.0 / vec2(aw, ah);\n  vec2 b = 1.0 - a;\n" +
            `  vec4 sum = texture2D(tex, clamp(uv, a, b)) * ${f(1 / total)};\n`;
    for (let i = 1; i <= taps; i++) {
        const o = (i * 2).toFixed(1);
        s += `  sum += (texture2D(tex, clamp(uv + st * ${o}, a, b)) + ` +
             `texture2D(tex, clamp(uv - st * ${o}, a, b))) * ${f(w[i - 1] / total)};\n`;
    }
    // Copies of Wayland windows bring no usable transparency along, but the desktop below is opaque.
    if (corners)
        s += "  sum = vec4(sum.rgb, 1.0);\n" +
             "  vec2 q = abs(uv - 0.5) * vec2(aw, ah) - vec2(aw, ah) * 0.5 + r;\n" +
             "  sum *= clamp(0.5 + r - length(max(q, 0.0)) - min(max(q.x, q.y), 0.0), 0.0, 1.0);\n";
    return s + "  cogl_color_out = sum * cogl_color_in;\n}\n";
}

function pass(corners) {
    const e = new Clutter.ShaderEffect({ shader_type: Clutter.ShaderType.FRAGMENT_SHADER });
    e.set_shader_source(shader(corners));
    e.set_uniform_value("tex", 0);
    return e;
}

function real(effect, name, v) {                // a whole number would arrive as an integer in the shader
    const g = new GObject.Value();
    g.init(GObject.TYPE_FLOAT);
    g.set_float(v);
    effect.set_uniform_value(name, g);
}

// ---------------------------------------------------------------- the blurred area of one window
class Glass {
    constructor(owner, actor) {
        this.owner = owner;
        this.actor = actor;
        this.win = actor.meta_window;
        this.copies = new Map();                // actor further down -> its copy
        this.sigs = [];
        // nested actors, one effect each; the copies lie in the innermost one
        this.layers = [];
        for (let n = 0; n < STEPS.length * 2; n++) {
            const last = n === STEPS.length * 2 - 1;
            const l = { actor: new Clutter.Actor({ clip_to_allocation: true }), effect: pass(last) };
            l.actor.add_effect(l.effect);
            if (n) l.actor.add_child(this.layers[n - 1].actor);
            this.layers.push(l);
        }
        this.inner = this.layers[0].actor;
        this.area = this.layers[this.layers.length - 1].actor;
        // a change at one spot changes the blur all around it: draw the whole area again
        this.area.connect("queue-redraw", (a, origin) => {
            if (origin !== a) a.queue_redraw();
            return false;
        });
        actor.insert_child_at_index(this.area, 0);
        this.on(this.win, "size-changed", () => this.place());
        this.on(this.win, "position-changed", () => this.place());
        this.on(actor, "notify::allocation", () => this.place());
        this.collect();
    }

    on(obj, sig, fn) { this.sigs.push([obj, obj.connect(sig, fn)]); }

    // everything below this window, from bottom to top
    collect() {
        const below = this.owner.below(this.actor);
        for (const [src, c] of this.copies) {
            if (!below.includes(src)) this.forget(src, c);
        }
        below.forEach(src => {
            let c = this.copies.get(src);
            if (!c) {
                const clone = new Clutter.Clone({ source: src });
                c = { clone, ids: [
                    src.connect("notify::allocation", () => this.placeCopy(src)),
                    src.connect("notify::visible", () => this.placeCopy(src)),
                    src.connect("destroy", () => { this.copies.delete(src); clone.destroy(); })] };
                this.inner.add_child(clone);
                this.copies.set(src, c);
            }
        });
        const order = below.map(src => this.copies.get(src).clone), now = this.inner.get_children();
        if (order.some((c, i) => c !== now[i]))
            order.forEach(c => this.inner.set_child_above_sibling(c, null));
        this.place();
    }

    forget(src, c) {
        c.ids.forEach(id => src.disconnect(id));
        c.clone.destroy();
        this.copies.delete(src);
    }

    place() {
        const f = this.win.get_frame_rect();
        const [ax, ay] = this.actor.get_position();
        if (f.width < 2 || f.height < 2) return;
        this.frame = f;
        this.area.set_position(f.x - ax, f.y - ay);
        if (this.w !== f.width || this.h !== f.height) {
            [this.w, this.h] = [f.width, f.height];
            this.layers.forEach(l => l.actor.set_size(f.width, f.height));
        }
        const s = global.ui_scale || 1;
        const square = this.win.get_maximized() !== 0 || this.win.is_fullscreen() ||
            (this.win.tile_mode !== undefined && this.win.tile_mode !== 0);
        this.layers.forEach((l, n) => {
            const step = STEPS[n >> 1] * s;
            real(l.effect, "dx", n % 2 ? 0 : step / f.width);
            real(l.effect, "dy", n % 2 ? step / f.height : 0);
            real(l.effect, "aw", f.width);
            real(l.effect, "ah", f.height);
        });
        real(this.layers[this.layers.length - 1].effect, "r", square ? 0 : (this.owner.isMenu(this.actor) ? MENU_RADIUS : RADIUS) * s);
        for (const src of this.copies.keys()) this.placeCopy(src);
    }

    placeCopy(src) {
        const c = this.copies.get(src);
        if (!c || !this.frame) return;
        const [x, y] = src.get_position();
        c.clone.visible = src.visible;
        c.clone.set_position(x - this.frame.x, y - this.frame.y);
    }

    close() {
        this.sigs.forEach(([o, id]) => o.disconnect(id));
        for (const [src, c] of this.copies) this.forget(src, c);
        this.area.destroy();
    }
}

// ---------------------------------------------------------------- all windows
class Blur {
    constructor() {
        this.glasses = new Map();               // window actor -> Glass
        this.whole = new Map();                 // actor below a glass -> effect
        this.idle = 0;
        this.sigs = [];
        const on = (o, s, f) => this.sigs.push([o, o.connect(s, f)]);
        on(global.display, "restacked", () => this.later());
        on(global.display, "window-created", (d, w) => {
            // the name of the program arrives after the window itself
            this.watch(w);
            this.later();
        });
        on(global.window_manager, "switch-workspace", () => this.later());
        // the desktop picture can be replaced by another one at any time (Cinnamon 6.8)
        for (const g of this.walls()) {
            on(g, "actor-added", () => this.later());
            on(g, "actor-removed", () => this.later());
        }
        this.named = [];
        try {
            this.monitor = Gio.File.new_for_path(SETTINGS).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, null);
            this.monitor.connect("changed", () => this.later());
        } catch (e) {
            this.monitor = null;
        }
        this.later();
    }

    watch(w) {
        const id = w.connect("notify::wm-class", () => this.later());
        const gone = w.connect("unmanaged", () => {
            w.disconnect(id);
            w.disconnect(gone);
            this.named = this.named.filter(n => n[0] !== w);
        });
        this.named.push([w, id, gone]);
    }

    later() {
        if (!this.idle)
            this.idle = Meta.later_add(Meta.LaterType.BEFORE_REDRAW, () => {
                this.idle = 0;
                this.update();
                return false;
            });
    }

    // transparency switched off in the program: nothing to do
    wanted() {
        const v = Object.assign({}, DEFAULTS);
        try {
            const [ok, data] = GLib.file_get_contents(SETTINGS);
            if (ok) {
                const own = JSON.parse(imports.byteArray.toString(data));
                for (const k in v) if (typeof own[k] === "number") v[k] = own[k];
            }
        } catch (e) { /* no settings yet */ }
        return { windows: v.glass_side > 0 || v.glass_main > 0, menus: v.glass_menu > 0 };
    }

    isGlass(actor) {
        const w = actor.meta_window;
        return !!w && (w.get_wm_class() || "").toLowerCase() === APP && !w.get_transient_for() &&
            w.get_window_type() === Meta.WindowType.NORMAL;
    }

    // menus have no name of their own, but belong to a window or another menu of the program
    isMenu(actor) {
        let w = actor.meta_window;
        if (!w || !MENUS.includes(w.get_window_type())) return false;
        while (w.get_transient_for()) w = w.get_transient_for();
        return (w.get_wm_class() || "").toLowerCase() === APP;
    }

    // since Cinnamon 6.8 the desktop pictures lie in a group of their own inside the window group
    walls() {
        const pics = global.get_background_actors ? global.get_background_actors() : [];
        return [...new Set(pics.map(p => p.get_parent()))].filter(g => g && g !== global.window_group);
    }

    // actors below one window, from bottom to top; the groups below the window group count as well
    below(actor) {
        const out = [], group = global.window_group, walls = this.walls();
        for (const g of [global.bottom_window_group, global.desklet_container])
            if (g && !g.contains(group) && g !== group) out.push(g);
        for (const c of group.get_children()) {
            if (c === actor) break;
            if (walls.includes(c)) out.push(...c.get_children());
            else out.push(c);
        }
        return out;
    }

    update() {
        const want = this.wanted();
        const now = global.window_group.get_children().filter(a =>
            (want.windows && this.isGlass(a)) || (want.menus && this.isMenu(a)));
        for (const [a, g] of this.glasses) {
            if (!now.includes(a)) this.drop(a, g);
        }
        // the copies need whole windows
        const need = new Set();
        now.forEach(a => this.below(a).forEach(b => {
            const p = b.get_parent();
            if (p === global.window_group) need.add(b);
            else if (p && p.get_parent() === global.window_group) need.add(p);
        }));
        for (const [a, e] of this.whole) {
            if (!need.has(a)) this.unwhole(a, e);
        }
        need.forEach(a => {
            if (this.whole.has(a)) return;
            const effect = new Whole();
            a.add_effect(effect);
            this.whole.set(a, { effect, id: a.connect("destroy", () => this.whole.delete(a)) });
        });
        now.forEach(a => {
            const g = this.glasses.get(a);
            if (g) {
                g.collect();
            } else {
                const n = new Glass(this, a);
                n.gone = a.connect("destroy", () => { this.glasses.delete(a); n.sigs = []; n.close(); });
                this.glasses.set(a, n);
            }
        });
    }

    unwhole(a, e) {
        a.disconnect(e.id);
        a.remove_effect(e.effect);
        this.whole.delete(a);
    }

    drop(a, g) {
        a.disconnect(g.gone);
        g.close();
        this.glasses.delete(a);
    }

    close() {
        if (this.idle) Meta.later_remove(this.idle);
        this.sigs.forEach(([o, id]) => o.disconnect(id));
        this.named.forEach(([w, a, b]) => { w.disconnect(a); w.disconnect(b); });
        if (this.monitor) this.monitor.cancel();
        for (const [a, g] of this.glasses) this.drop(a, g);
        for (const [a, e] of this.whole) this.unwhole(a, e);
    }
}

let blur = null;

function init() {}

function enable() {
    if (Meta.is_wayland_compositor()) blur = new Blur();
}

function disable() {
    if (blur) blur.close();
    blur = null;
}
