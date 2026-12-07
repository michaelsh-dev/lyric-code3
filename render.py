#!/usr/bin/env python3
"""Lyric-as-code kinetic typography renderer (1080x1920, 30fps).

Reads lyrics.txt + timing.json + audio.mp3 and renders output.mp4:
each lyric line is typed as TypeScript inside a dark VS Code-style editor,
synced to the timestamps, with a 3D tilted camera, glow, dust and a terminal
panel at the end. See README.md.
"""
import argparse, json, math, os, re, subprocess, sys
from multiprocessing import Pool

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------- palette ----------
BG = (11, 13, 20)
PANEL = (16, 19, 30)
WHITE = (236, 239, 246)
DIM = (92, 98, 124)
PINK = (255, 92, 160)
PURPLE = (190, 120, 255)
BLUE = (70, 190, 255)
YELLOW = (255, 208, 100)
LIME = (166, 240, 70)
CORAL = (255, 110, 110)
PUNCT = (170, 178, 200)
RED = (255, 85, 85)
GREEN = (60, 220, 110)
ORANGE = (255, 170, 60)

# ---------- layout ----------
CODE_SIZE = 34
LH = 58                 # line height
Y0 = 300                # top of code area
NUM_X = 128             # right edge of line numbers
CODE_X = 170
ANCHOR = (600, int(H * 0.52))   # camera anchor point
CURSOR_SCREEN_Y = 1000

DEFAULT_EMOTIONAL = (
    "die dying dead slow haunted alone own cry crying lost gone hurt pain sad broken "
    "goodbye miss missing regret grief tears empty ghost leave left never nothing "
    "toughest lonely sorrow bleed bleeding hollow numb fade fading").split()

STOP = set("the a an and or but to of in on at for with you your youre i me my we our is are "
           "was were be it its that this just so do dont don't not no yes can cant if as by "
           "from up out all what why how when who".split())

KEYWORDS = ["await", "return", "void", "await", "yield"]
HINTS = ["! unresolved: {w}", "! unhandled: {w}", "! not found: {w}"]


# ======================================================================
#  model
# ======================================================================
class Item:
    __slots__ = ("text", "color", "t0", "t1", "italic", "col", "squig")

    def __init__(self, text, color, t0, t1, italic=False):
        self.text, self.color, self.t0, self.t1 = text, color, t0, t1
        self.italic, self.col, self.squig = italic, 0, []

    def nvis(self, t):
        n = len(self.text)
        if t < self.t0:
            return 0
        if self.t1 <= self.t0:
            return n
        return min(n, int((t - self.t0) / (self.t1 - self.t0) * n + 1e-9))

    def time_of(self, k):
        """time when the k-th char (1-based count) is visible"""
        if self.t1 <= self.t0:
            return self.t0
        return self.t0 + k / len(self.text) * (self.t1 - self.t0)


class VLine:
    def __init__(self, items=None, blank=False, appear=0.0):
        self.items = items or []
        self.blank = blank
        self.appear = appear
        self.hint = None  # (text, t_show)
        col = 0
        for it in self.items:
            it.col = col
            col += len(it.text)
        self.ncols = col


def camel(words):
    ws = [re.sub(r"[^A-Za-z0-9]", "", w) for w in words]
    ws = [w for w in ws if w]
    if not ws:
        return "x"
    return ws[0].lower() + "".join(w.capitalize() for w in ws[1:])


def make_ident(text):
    ws = re.findall(r"[A-Za-z']+", text)
    c = [w for w in ws if w.lower() not in STOP and len(w) > 2]
    if len(c) >= 3:
        return camel(c[:1]) + "." + camel(c[1:3])
    if len(c) == 2:
        return camel(c[:1]) + "." + camel(c[1:2])
    if len(c) == 1:
        return "lyric." + camel(c)
    return "lyric.line"


def wrap_text(s, maxlen):
    if len(s) <= maxlen:
        return [s]
    spaces = [m.start() for m in re.finditer(" ", s)]
    if not spaces:
        return [s]
    mid = len(s) // 2
    best = min(spaces, key=lambda p: abs(p - mid))
    return wrap_text(s[:best + 1], maxlen) + wrap_text(s[best + 1:], maxlen)


def seq(parts, t0, t1):
    tot = sum(len(p[0]) for p in parts)
    out, a = [], t0
    for text, color in parts:
        b = a + (t1 - t0) * len(text) / tot
        out.append(Item(text, color, a, b))
        a = b
    return out


def build_model(lyrics, timing, cfg, maxch):
    lex = set(w.lower() for w in cfg.get("emotional_words", DEFAULT_EMOTIONAL))
    n = len(lyrics)
    tl = timing["lines"]
    vls = []
    emo_words = []

    # --- line 0: comment ---
    s, e = tl[0]["start"], tl[0]["end"]
    chunks = wrap_text(lyrics[0], maxch - 3)
    tot = sum(len(c) for c in chunks)
    a = s
    for c in chunks:
        b = a + (e - s) * len(c) / tot
        vls.append(VLine([Item("// " + c, PINK, a, b, italic=True)]))
        a = b

    # --- code lines ---
    for i in range(1, n):
        if tl[i]["start"] - tl[i - 1]["end"] > 2.0:
            vls.append(VLine(blank=True, appear=tl[i - 1]["end"] + 0.25))
        text = lyrics[i]
        s, e = tl[i]["start"], tl[i]["end"]
        wins = tl[i].get("phrases")
        if wins and len(wins) == 2 and "," in text:
            p1, p2 = text.split(",", 1)
            phrases, windows = [p1.strip(), p2.strip()], [tuple(w) for w in wins]
        else:
            phrases, windows = [text.strip()], [(s, e)]
        last = (i == n - 1)
        scol = LIME if last else YELLOW

        ident = make_ident(" ".join(phrases))
        obj, _, meth = ident.partition(".")
        s0, e0 = windows[0]
        head_end = s0 + min(0.4, 0.14 * (e0 - s0))
        kw = KEYWORDS[(i - 1) % len(KEYWORDS)]
        head = seq([(kw + " ", PURPLE), (obj, CORAL), (".", PUNCT), (meth, BLUE), ("(", PUNCT)], s0, head_end)
        vls.append(VLine(head))
        first_hint = None
        hint_idx = (i - 1) % len(HINTS)

        for k, ph in enumerate(phrases):
            ts, te = (head_end if k == 0 else windows[k][0]), windows[k][1]
            chunks = wrap_text(ph, maxch - 7)
            tot = sum(len(c) for c in chunks)
            a = ts
            for ci, c in enumerate(chunks):
                b = a + (te - ts) * len(c) / tot
                is_last_chunk = ci == len(chunks) - 1
                is_last_phrase = k == len(phrases) - 1
                tail = (");" if is_last_phrase else ",") if is_last_chunk else " +"
                ind = Item("  ", PUNCT, a, a)
                st = Item('"' + c + '"', scol, a, b)
                for m in re.finditer(r"[A-Za-z']+", c):
                    w = m.group(0).lower().strip("'")
                    if w in lex:
                        c0, c1 = m.start() + 1, m.end() + 1
                        st.squig.append((c0, c1, st.time_of(c1)))
                        if first_hint is None:
                            first_hint = (w, st.time_of(c1) + 0.1)
                        emo_words.append(w)
                tl_item = Item(tail, PUNCT, b, b)
                vls.append(VLine([ind, st, tl_item]))
                a = b
        if first_hint:
            vls[-1].hint = (HINTS[hint_idx].format(w=first_hint[0]), first_hint[1])

    for v in vls:
        if not v.blank:
            v.appear = min(it.t0 for it in v.items)
    return vls, emo_words


# ======================================================================
#  globals set per worker
# ======================================================================
G = {}


def init_worker(project_dir, out_dir_unused=None):
    cfg_path = os.path.join(project_dir, "config.json")
    cfg = json.load(open(cfg_path, encoding="utf-8")) if os.path.exists(cfg_path) else {}
    timing = json.load(open(os.path.join(project_dir, "timing.json"), encoding="utf-8"))
    lyrics = read_lyrics(os.path.join(project_dir, "lyrics.txt"))
    if len(lyrics) != len(timing["lines"]):
        sys.exit(f"[error] lyrics.txt punya {len(lyrics)} baris, timing.json punya "
                 f"{len(timing['lines'])} baris. Jumlahnya harus sama.")

    import matplotlib
    fd = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf")
    reg = cfg.get("font_regular") or os.path.join(fd, "DejaVuSansMono.ttf")
    obl = cfg.get("font_italic") or os.path.join(fd, "DejaVuSansMono-Oblique.ttf")
    bold = os.path.join(fd, "DejaVuSansMono-Bold.ttf")
    ui = os.path.join(fd, "DejaVuSans.ttf")
    uib = os.path.join(fd, "DejaVuSans-Bold.ttf")

    G["f_code"] = ImageFont.truetype(reg, CODE_SIZE)
    G["f_ital"] = ImageFont.truetype(obl, CODE_SIZE)
    G["f_num"] = ImageFont.truetype(reg, 28)
    G["f_hint"] = ImageFont.truetype(reg, 22)
    G["f_ui"] = ImageFont.truetype(ui, 28)
    G["f_uib"] = ImageFont.truetype(uib, 20)
    G["f_ui_s"] = ImageFont.truetype(ui, 22)
    G["f_term"] = ImageFont.truetype(reg, 26)
    G["f_termb"] = ImageFont.truetype(bold, 26)
    G["CW"] = G["f_code"].getlength("M")
    maxch = int((W - 30 - CODE_X) / G["CW"])
    G["maxch"] = maxch

    title = cfg.get("song_title") or camel(lyrics[0].split()[:4])
    fname = camel(title.split()) if " " in title else title
    G["fname"] = fname + ".ts"
    G["project"] = title if " " not in title else "".join(w.capitalize() for w in title.split())
    G["tab2"] = cfg.get("tab2", "README.md")
    G["duration"] = float(timing.get("duration", 34.5))

    vls, emo = build_model(lyrics, timing, cfg, maxch)
    G["vls"] = vls
    G["lyrics"] = lyrics
    G["emo"] = emo
    G["last_phrase"] = (lyrics[-1].split(",")[-1]).strip()

    # vignette + dust
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 1.2
    G["vig"] = np.clip(1.0 - 0.55 * r ** 2, 0.25, 1.0)[..., None]
    rng = np.random.RandomState(7)
    N = 70
    G["dust"] = (rng.rand(N) * W, rng.rand(N) * H, rng.randn(N) * 8, -6 - rng.rand(N) * 14,
                 1 + rng.rand(N) * 2.2, rng.rand(N) * 6.28)

    # scroll curve (sequential smoothing) -- deterministic
    G["scroll"] = compute_scroll(vls, G["duration"])


def read_lyrics(path):
    out = []
    for ln in open(path, encoding="utf-8"):
        ln = ln.rstrip("\n").strip()
        if not ln or ln.startswith("#"):
            continue
        out.append(ln)
    return out


def event_time(vl, t):
    """latest typing-event time <= t for this vline, -1 if not appeared"""
    if vl.blank:
        return vl.appear if t >= vl.appear else -1
    ev = -1
    for it in vl.items:
        if t >= it.t0:
            n = it.nvis(t)
            e = it.t0 if it.t1 <= it.t0 else it.t0 + n / len(it.text) * (it.t1 - it.t0)
            ev = max(ev, e)
    return ev


def active_index(vls, t):
    best, best_ev = 0, -1
    for idx, v in enumerate(vls):
        ev = event_time(v, t)
        if ev >= 0 and ev >= best_ev:
            best, best_ev = idx, ev
    return best, best_ev


def compute_scroll(vls, duration):
    n = int(math.ceil(duration * FPS)) + 2
    cur, out = 0.0, []
    for f in range(n):
        t = f / FPS
        idx, _ = active_index(vls, t)
        target = max(0.0, Y0 + idx * LH - CURSOR_SCREEN_Y)
        cur += (target - cur) * (1 - math.exp(-4.0 / FPS * 1.6))
        out.append(cur)
    return out


# ======================================================================
#  drawing
# ======================================================================
def ease(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def typed(text, t0, t1, t):
    if t < t0:
        return ""
    if t1 <= t0:
        return text
    return text[:min(len(text), int((t - t0) / (t1 - t0) * len(text) + 1e-9))]


def draw_flat(t, scroll):
    vls, CW = G["vls"], G["CW"]
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    act, act_ev = active_index(vls, t)

    # active line band
    ay = Y0 + act * LH - scroll
    d.rectangle([150, ay - 8, W, ay + LH - 8], fill=(21, 25, 41))

    for idx, v in enumerate(vls):
        y = Y0 + idx * LH - scroll
        if y < Y0 - LH or y > H + LH:
            continue
        ev = event_time(v, t)
        if ev < 0:
            continue
        # gutter
        is_act = idx == act
        d.text((NUM_X, y + 4), str(idx + 1), font=G["f_num"], fill=(WHITE if is_act else DIM), anchor="ra")
        nv_total, finished = 0, True
        for it in v.items:
            nv = it.nvis(t)
            if nv < len(it.text):
                finished = False
            if nv:
                d.text((CODE_X + it.col * CW, y), it.text[:nv], font=(G["f_ital"] if it.italic else G["f_code"]),
                       fill=it.color)
            nv_total += nv
            for c0, c1, td in it.squig:
                if t >= td:
                    xs, xe = CODE_X + (it.col + c0) * CW, CODE_X + (it.col + c1) * CW
                    pts = []
                    x = xs
                    while x <= xe:
                        pts.append((x, y + 40 + 3 * math.sin(x * 0.55)))
                        x += 3
                    if len(pts) > 1:
                        d.line(pts, fill=RED, width=2)
        # gutter bar
        d.rectangle([146, y - 6, 151, y + LH - 10], fill=(ORANGE if is_act else (GREEN if finished or v.blank else DIM)))
        # hint
        if v.hint and t >= v.hint[1]:
            hx = CODE_X + v.ncols * CW + 22
            txt = v.hint[0]
            tw = G["f_hint"].getlength(txt)
            d.rounded_rectangle([hx - 8, y + 6, hx + tw + 8, y + 42], radius=6, fill=(62, 20, 30))
            d.text((hx, y + 11), txt, font=G["f_hint"], fill=(255, 120, 120))

    # cursor
    v = vls[act]
    col = 0 if v.blank else sum(it.nvis(t) for it in v.items)
    since = t - act_ev if act_ev >= 0 else 9
    on = since < 0.45 or (int((since - 0.45) * 2.2) % 2 == 0)
    if on:
        cx = CODE_X + col * CW
        d.rectangle([cx + 1, ay - 2, cx + 7, ay + LH - 14], fill=WHITE)

    arr = np.asarray(img).astype(np.float32)
    # fade under header
    fh = 110
    rows = np.linspace(0.95, 0.0, fh)[:, None, None]
    arr[215:215 + fh] = arr[215:215 + fh] * (1 - rows) + np.array(BG, np.float32) * rows
    img = Image.fromarray(arr.astype(np.uint8))
    d = ImageDraw.Draw(img)

    draw_header(d)
    draw_terminal(d, t)
    return np.asarray(img)


def draw_header(d):
    d.rectangle([0, 0, W, 215], fill=PANEL)
    # tabs
    d.rectangle([20, 70, 480, 145], fill=BG)
    d.rectangle([20, 70, 480, 74], fill=(70, 150, 255))
    d.rounded_rectangle([40, 93, 78, 123], radius=4, fill=(49, 120, 198))
    d.text((59, 108), "TS", font=G["f_uib"], fill=WHITE, anchor="mm")
    fn = G["fname"]
    fw = G["f_ui"].getlength(fn)
    if fw > 330:
        while G["f_ui"].getlength(fn + "\u2026") > 330:
            fn = fn[:-1]
        fn += "\u2026"
        fw = G["f_ui"].getlength(fn)
    d.text((92, 108), fn, font=G["f_ui"], fill=WHITE, anchor="lm")
    d.ellipse([92 + fw + 14, 102, 92 + fw + 26, 114], fill=ORANGE)
    d.rectangle([480, 74, 880, 145], fill=(20, 23, 36))
    d.text((505, 108), G["tab2"], font=G["f_ui"], fill=DIM, anchor="lm")
    # breadcrumb
    bc = f'{G["project"]}  \u203a  src  \u203a  {G["fname"]}  \u203a  \u0192 {os.path.splitext(G["fname"])[0]}'
    d.text((30, 180), bc, font=G["f_ui_s"], fill=(120, 127, 155), anchor="lm")
    d.line([0, 214, W, 214], fill=(30, 34, 52), width=2)


def draw_terminal(d, t):
    p = ease((t - 31.0) / 1.2)
    h = int(560 * p)
    if h < 4:
        return
    y0 = H - h
    d.rectangle([0, y0, W, H], fill=(12, 14, 22))
    d.line([0, y0, W, y0], fill=(40, 46, 70), width=2)
    x = 30
    for name in ["PROBLEMS", "OUTPUT", "TERMINAL", "DEBUG CONSOLE"]:
        col = WHITE if name == "TERMINAL" else DIM
        d.text((x, y0 + 36), name, font=G["f_ui_s"], fill=col, anchor="lm")
        w = G["f_ui_s"].getlength(name)
        if name == "TERMINAL":
            d.line([x, y0 + 56, x + w, y0 + 56], fill=(70, 150, 255), width=2)
        x += w + 36
    f = G["f_term"]
    cw = f.getlength("M")
    maxc = int((W - 60) / cw)
    prompt = "dev@lyrics (main*) $ "
    cmd = f'bun run {G["fname"]}'
    emo = G["emo"]
    w1 = emo[0] if emo else "feelings"
    w2 = emo[1] if len(emo) > 1 else (emo[0] if emo else "answer")
    lines = [
        ("warn", f'memory reference "{w1}" cannot be freed', ORANGE, 33.1, 33.4),
        ("err ", f'AbsenceError: "{w2}" is undefined', RED, 33.5, 33.8),
        ("info", f'resolved -> "{G["last_phrase"]}"', BLUE, 33.9, 34.2),
    ]
    ty = y0 + 90
    d.text((30, ty), prompt, font=f, fill=GREEN)
    px = 30 + f.getlength(prompt)
    d.text((px, ty), typed(cmd, 32.2, 33.0, t), font=f, fill=WHITE)
    for k, (tag, msg, col, a, b) in enumerate(lines):
        if t < a:
            continue
        yy = ty + 44 * (k + 1)
        d.text((30, yy), tag, font=G["f_termb"], fill=col)
        s = typed(msg, a, b, t)
        s = s if len(s) <= maxc - 6 else s[:maxc - 7] + "\u2026"
        d.text((30 + cw * 6, yy), s, font=f, fill=(210, 214, 226))


# ======================================================================
#  CAMERA V3: zoom fokus ke teks yang sedang diketik, kamera "bernapas",
#  guncangan handheld organik, motion blur, depth of field, parallax
# ======================================================================
def _starts_and_gaps():
    if "starts" in G:
        return G["starts"], G["gaps"]
    vls = G["vls"]
    starts, gaps = [], []
    for i, v in enumerate(vls):
        if v.blank:
            nxt = next((w.appear for w in vls[i + 1:] if not w.blank), None)
            if nxt:
                gaps.append((v.appear - 0.25, nxt))
        elif v.items and v.items[0].color in (PURPLE, PINK):
            starts.append(v.appear)
    G["starts"], G["gaps"] = starts, gaps
    return starts, gaps


def _cursor_now(t):
    vls, CW = G["vls"], G["CW"]
    idx, _ = active_index(vls, t)
    v = vls[idx]
    col = 0 if v.blank else sum(it.nvis(t) for it in v.items)
    f = min(max(int(round(t * FPS)), 0), len(G["scroll"]) - 1)
    return CODE_X + col * CW, Y0 + idx * LH - G["scroll"][f] + LH / 2


def _wide(t):
    return 0.0
    for gs, ge in gaps:
        if gs - 0.2 <= t <= ge + 0.2:
            w = max(w, ease((t - gs) / 0.6) * (1 - ease((t - (ge - 0.6)) / 0.7)))
    return w


def _kick(t):
    starts, _ = _starts_and_gaps()
    k = 0.0
    for ts in starts:
        if 0 <= t - ts < 2.5:
            k += math.exp(-(t - ts) / 0.45)
    return min(k, 1.3)


def _focus_target(t):
    """titik & zoom yang ingin dilihat kamera saat t (belum dihaluskan)"""
    vls, CW = G["vls"], G["CW"]
    idx, _ = active_index(vls, t)

    wcols = 12
    for j in range(max(0, idx - 2), idx + 1):
        if not vls[j].blank:
            wcols = max(wcols, vls[j].ncols)

    width = wcols * CW
    zfit = min(ZOOM_MAX, max(ZOOM_MIN, 0.90 * W / (width + 60)))

    cx, cy = _cursor_now(t)
    ax = 0.7 * (CODE_X + width / 2) + 0.3 * cx

    # Zoom lebih cepat mencapai fokus
    z = 1.08 + (zfit - 1.08) * ease(t / 0.8)

    # Tidak ada zoom-out saat jeda
    # Tidak ada pull-back besar saat ending

    # Sentakan zoom sangat tipis
    z += 0.025 * _kick(t)

    return ax, cy, z


def _smooth_focus(t):
    """Penghalusan gerakan kamera"""
    sx = sy = sz = sw = 0.0
    tau = 0.22

    for s in range(0, 25):
        u = s * 0.05 / tau
        w = u * math.exp(-u) + 1e-3
        x, y, z = _focus_target(max(0.0, t - s * 0.05))
        sx += x * w
        sy += y * w
        sz += z * w
        sw += w

    return sx / sw, sy / sw, sz / sw



def _noise(t, seed):
    def h(i):
        x = math.sin(i * 127.1 + seed * 311.7) * 43758.5453
        return (x - math.floor(x)) * 2 - 1
    i = math.floor(t)
    f = t - i
    u = f * f * f * (f * (f * 6 - 15) + 10)
    return h(i) * (1 - u) + h(i + 1) * u


def _fbm(t, seed):
    return (
        _noise(t * 0.55, seed)
        + 0.5 * _noise(t * 1.25, seed + 1)
        + 0.22 * _noise(t * 2.5, seed + 2)
    )

def cam_state(t):
    ax, ay, z = _smooth_focus(t)
    starts, _ = _starts_and_gaps()
    kl = _kick(t)
    kb = math.exp(-((t - 0.09) % 0.534) / 0.12)                    # denyut per beat (~112 BPM)
    intro = 1 - ease(t / 5.0)
    fade_end = ease((t - 30.0) / 2.0)
    pull = ease((t - 33.6) / 1.0)
    yaw = -40 * intro + SIDE_YAW * math.sin(2 * math.pi * t / 10.5 + 0.6) * (1 - fade_end) + 24 * pull \
        + 0.8 * _fbm(t, 4)
    pitch = 6 * intro + 3 * math.sin(2 * math.pi * t / 8.3 + 1.1) + 0.6 * _fbm(t, 5)
    roll = -5 * intro + 2.0 * math.sin(2 * math.pi * t / 6.1 + 0.3) + SHAKE * 0.45 * _fbm(t, 3)
    shx = SHAKE * 9 * _fbm(t, 1) + 30 * math.sin(2 * math.pi * t / 13.0)
    shy = SHAKE * 8 * _fbm(t, 2)
    # sentakan pegas organik tiap baris baru (arah acak, meredam alami)
    for n, ts in enumerate(starts):
        age = t - ts
        if 0 <= age < 1.6:
            ang = n * 2.7
            amp = SHAKE * 12 * math.exp(-age / 0.42) * math.sin(
    2 * math.pi * 1.7 * age
)
            shx += amp * math.cos(ang)
            shy += amp * math.sin(ang)
            roll += SHAKE * 0.5 * math.exp(-age / 0.45) * math.sin(
    2 * math.pi * 1.5 * age + ang
)
    S = (W * 0.5 + shx, ay + 0.8 * (H * 0.46 - ay) + shy)
    return dict(A=(ax, ay), S=S, yaw=yaw, pitch=pitch, roll=roll, zoom=z + 0.008 * kb, kl=kl, kb=kb)


def make_M(yaw, pitch, roll, zoom, A, S, f=1600.0):
    yaw, pitch, roll = math.radians(yaw), math.radians(pitch), math.radians(roll)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    R = (np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]]) @ np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
         @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]))
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    dst = []
    for x, y in src:
        P = R @ np.array([(x - A[0]) * zoom, (y - A[1]) * zoom, 0.0])
        s = f / (f + P[2])
        dst.append((P[0] * s + S[0], P[1] * s + S[1]))
    return cv2.getPerspectiveTransform(src, np.float32(dst))


def typing_flash(flat, t, scroll):
    """huruf yang baru diketik menyala putih sebentar lalu kembali ke warna aslinya"""
    img = Image.fromarray(flat)
    d = ImageDraw.Draw(img)
    CW = G["CW"]
    for idx, v in enumerate(G["vls"]):
        y = Y0 + idx * LH - scroll
        if y < Y0 or y > H - 60 or v.blank:
            continue
        for it in v.items:
            nv = it.nvis(t)
            if nv == 0 or not it.text.strip():
                continue
            age = t - it.time_of(nv)
            if age < 0.22 and it.text[nv - 1].strip():
                w = 1 - age / 0.22
                col = tuple(int(c + (255 - c) * 0.85 * w) for c in it.color)
                d.text((CODE_X + (it.col + nv - 1) * CW, y), it.text[nv - 1],
                       font=(G["f_ital"] if it.italic else G["f_code"]), fill=col)
    return np.asarray(img)


def _bg_flat():
    if "bgflat" not in G:
        bg = np.zeros((H, W, 3), np.uint8)
        bg[:] = (5, 6, 10)
        for x in range(0, W, 90):
            bg[:, x:x + 1] = (14, 18, 32)
        for y in range(0, H, 90):
            bg[y:y + 1, :] = (14, 18, 32)
        for x in range(0, W, 90):
            for y in range(0, H, 90):
                cv2.circle(bg, (x, y), 3, (40, 60, 110), -1, cv2.LINE_AA)
        G["bgflat"] = bg
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        G["xx"], G["yy"] = xx, yy
    return G["bgflat"]


def _motion_kernel(vx, vy, L):
    k = max(3, int(L) | 1)
    ker = np.zeros((k, k), np.float32)
    c = k // 2
    n = math.hypot(vx, vy) + 1e-6
    dx, dy = vx / n, vy / n
    cv2.line(ker, (int(round(c - dx * c)), int(round(c - dy * c))),
             (int(round(c + dx * c)), int(round(c + dy * c))), 1.0, 1)
    return ker / ker.sum()


# ---- pengaturan gaya kamera (ubah angka di sini) ----
ZOOM_MAX = 1.16     # zoom paling dekat saat mengetik baris pendek
ZOOM_MIN = 1.08     # zoom paling jauh saat mengetik baris panjang
SIDE_YAW = 5       # ayunan sudut samping (derajat)
SHAKE = 0.35         # kekuatan guncangan handheld (0 = diam, 2 = kencang)
MOTION_BLUR = 0.4   # kekuatan motion blur (0 = mati)
DOF = 0.40          # blur tepi layar (0 = mati)
# -----------------------------------------------------


def render_frame(fi):
    t = fi / FPS
    scroll = G["scroll"][min(fi, len(G["scroll"]) - 1)]
    flat = draw_flat(t, scroll)
    flat = typing_flash(flat, t, scroll)
    st, st0 = cam_state(t), cam_state(max(0.0, t - 1 / 30))
    A, S, z = st["A"], st["S"], st["zoom"]

    M = make_M(st["yaw"], st["pitch"], st["roll"], z, A, S)
    ed = cv2.warpPerspective(flat, M, (W, H), flags=cv2.INTER_LINEAR,
                             borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0)).astype(np.float32)
    mask = cv2.warpPerspective(np.full((H, W), 255, np.uint8), M, (W, H), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(np.float32) / 255.0

    # background dengan parallax (bergerak lebih lambat dari editor)
    c = (W / 2, H / 2)
    Sb = (c[0] + 0.4 * (S[0] - c[0]), c[1] + 0.4 * (S[1] - c[1]))
    Mb = make_M(st["yaw"] * 0.5, st["pitch"] * 0.5, st["roll"] * 0.5, 0.85 * (1 + (z - 1) * 0.5), c, Sb)
    bgw = cv2.warpPerspective(_bg_flat(), Mb, (W, H), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REFLECT).astype(np.float32)
    small = cv2.resize(mask, (W // 4, H // 4))
    glow = cv2.resize(cv2.GaussianBlur(small, (0, 0), 10), (W, H))[..., None]
    m3 = mask[..., None]
    o = ed * m3 + (bgw + glow * np.array([22, 50, 115], np.float32) * 0.9) * (1 - m3)

    # motion blur mengikuti arah gerak kamera
    if MOTION_BLUR > 0:
        vx = (S[0] - st0["S"][0]) - z * (A[0] - st0["A"][0])
        vy = (S[1] - st0["S"][1]) - z * (A[1] - st0["A"][1])
        L = min(22.0, MOTION_BLUR * math.hypot(vx, vy))
        if L >= 3:
            o = cv2.filter2D(o, -1, _motion_kernel(vx, vy, L), borderType=cv2.BORDER_REFLECT)

    # depth of field: fokus di sekitar teks, tepi layar sedikit blur
    if DOF > 0:
        xx, yy = G["xx"], G["yy"]
        dist = np.sqrt(((xx - S[0]) / (W * 0.6)) ** 2 + ((yy - S[1]) / (H * 0.55)) ** 2)
        dm = (np.clip((dist - 0.45) / 0.55, 0, 1) ** 1.5 * DOF)[..., None]
        o = o * (1 - dm) + cv2.GaussianBlur(o, (0, 0), 7) * dm

    # bloom
    bloom = cv2.GaussianBlur(np.clip(o - 90, 0, 255), (0, 0), 14)
    o = o + 0.55 * bloom

    # chromatic aberration saat baris baru mulai
    ca = int(round(4 * min(1.0, st["kl"] / 0.9)))
    if ca > 0:
        o[..., 0] = np.roll(o[..., 0], ca, axis=1)
        o[..., 2] = np.roll(o[..., 2], -ca, axis=1)

    # debu
    x0, y0, vx_, vy_, rr, ph = G["dust"]
    layer = np.zeros((H, W), np.uint8)
    for i in range(len(x0)):
        x = int((x0[i] + vx_[i] * t) % W)
        y = int((y0[i] + vy_[i] * t) % H)
        a = 0.28 + 0.22 * math.sin(2 * math.pi * 0.5 * t + ph[i])
        cv2.circle(layer, (x, y), int(round(rr[i])), int(255 * a), -1, cv2.LINE_AA)
    layer = cv2.GaussianBlur(layer, (0, 0), 1.4).astype(np.float32)
    o += layer[..., None] * np.array([0.55, 0.7, 1.0], np.float32)

    o *= G["vig"] * (1.0 + 0.03 * st["kb"])
    return np.clip(o, 0, 255).astype(np.uint8)


# ======================================================================
#  main
# ======================================================================
def audio_duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                            "default=nw=1:nk=1", path], capture_output=True, text=True)
        return float(r.stdout.strip())
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=HERE, help="folder berisi lyrics.txt, timing.json, audio.mp3")
    ap.add_argument("--preview", help="daftar detik dipisah koma, mis. 1,6,12.5,23,34 -> simpan PNG ke preview/")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    pdir = os.path.abspath(a.dir)
    init_worker(pdir)
    cfg_path = os.path.join(pdir, "config.json")
    cfg = json.load(open(cfg_path, encoding="utf-8")) if os.path.exists(cfg_path) else {}
    audio = os.path.join(pdir, cfg.get("audio", "audio.mp3"))
    dur = audio_duration(audio) or G["duration"]
    G["duration"] = dur
    G["scroll"] = compute_scroll(G["vls"], dur)

    if a.preview:
        od = os.path.join(pdir, "preview")
        os.makedirs(od, exist_ok=True)
        for s in a.preview.split(","):
            tt = float(s)
            fr = render_frame(int(round(tt * FPS)))
            Image.fromarray(fr).save(os.path.join(od, f"t_{tt:05.1f}.png"))
            print("saved", f"preview/t_{tt:05.1f}.png")
        return

    end = min(a.end if a.end is not None else dur, dur)
    f0, f1 = int(a.start * FPS), int(math.ceil(end * FPS))
    out = a.out or os.path.join(pdir, cfg.get("output", "output.mp4"))
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-ss", str(a.start), "-i", audio, "-t", str(end - a.start),
           "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    total = f1 - f0
    print(f"rendering {total} frames ({a.start:.1f}s -> {end:.1f}s) with {a.workers} workers ...")
    with Pool(a.workers, initializer=init_worker, initargs=(pdir,)) as pool:
        # workers need updated duration/scroll too
        for n, fr in enumerate(pool.imap(render_frame, range(f0, f1), chunksize=4)):
            proc.stdin.write(fr.tobytes())
            if n % 60 == 0:
                print(f"  {n}/{total}", flush=True)
    proc.stdin.close()
    proc.wait()
    print("done ->", out)


if __name__ == "__main__":
    main()