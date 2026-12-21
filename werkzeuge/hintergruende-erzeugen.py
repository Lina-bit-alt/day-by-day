"""Erzeugt die voreingestellten Hintergrundbilder der Übersicht (eigene Grafiken, keine Fotos)."""
import math, random, sys
from pathlib import Path
import numpy as np, cv2, cairocffi as cairo

W, H = 2560, 1600
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)

def hexrgb(h): h = h.lstrip('#'); return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
def vgrad(stops):
    """Vertikaler Verlauf: Liste (position 0..1, '#hex')."""
    ys = np.linspace(0, 1, H, dtype=np.float32)
    img = np.zeros((H, 1, 3), np.float32)
    pos = [p for p, _ in stops]; cols = [hexrgb(c) for _, c in stops]
    for ch in range(3): img[:, 0, ch] = np.interp(ys, pos, [c[ch] for c in cols])
    return np.repeat(img, W, axis=1)

def to_surface(arr):
    a = np.clip(arr, 0, 255).astype(np.uint8)
    bgra = np.dstack([a[..., 2], a[..., 1], a[..., 0], np.full(a.shape[:2], 255, np.uint8)]).copy()
    s = cairo.ImageSurface.create_for_data(memoryview(bgra.reshape(-1)), cairo.FORMAT_ARGB32, W, H, W * 4)
    return s, bgra
def from_bgra(bgra): return bgra[..., [2, 1, 0]].astype(np.float32)

def ridge(rng, base, amp, freqs=(1.1, 2.3, 4.7, 9.0)):
    ph = [rng.uniform(0, 6.28) for _ in freqs]; am = [amp / (i + 1) ** 1.5 for i in range(len(freqs))]
    xs = np.linspace(0, 1, 260)
    return [(x * W, base - sum(a * math.sin(f * x * 6.28 + p) for f, a, p in zip(freqs, am, ph))) for x in xs]

def hills(arr, layers, seed, haze=None, trees=None, freqs=(1.1, 2.3, 4.7, 9.0)):
    rng = random.Random(seed)
    s, buf = to_surface(arr); c = cairo.Context(s); c.set_antialias(cairo.ANTIALIAS_BEST)
    for i, (base, amp, col) in enumerate(layers):
        pts = ridge(rng, base * H, amp * H, freqs)
        def shape():
            c.move_to(0, H); [c.line_to(x, y) for x, y in pts]; c.line_to(W, H); c.close_path()
        r, g, b = hexrgb(col); shape(); c.set_source_rgb(r / 255, g / 255, b / 255); c.fill()
        if trees and i >= trees[0]:
            for x, y in pts[::2]:
                if rng.random() < trees[1]:
                    h = rng.uniform(.03, .07) * H * (1 + .4 * (i - trees[0])); w = h * .32
                    c.move_to(x, y - h); c.line_to(x - w / 2, y + 4); c.line_to(x + w / 2, y + 4); c.close_path(); c.fill()
        if haze and i < len(layers) - 1:  # Dunst: fernere Schichten heller, oben stärker als unten
            a0 = haze[1] * (1 - i / (len(layers) - 1)); top = min(y for _, y in pts)
            hr, hg, hb = hexrgb(haze[0]); gr = cairo.LinearGradient(0, top, 0, H)
            gr.add_color_stop_rgba(0, hr / 255, hg / 255, hb / 255, a0); gr.add_color_stop_rgba(1, hr / 255, hg / 255, hb / 255, a0 * .25)
            shape(); c.set_source(gr); c.fill()
    s.flush(); return from_bgra(buf)

def blobs(arr, items, blur=260):
    """Weiche Farbflächen (Mesh-Verlauf), unscharf bei Viertelgröße."""
    q = cv2.resize(arr, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    for cx, cy, r, col, a in items:
        layer = q.copy(); cv2.circle(layer, (int(cx * W / 4), int(cy * H / 4)), int(r * W / 4), hexrgb(col), -1, cv2.LINE_AA)
        q = cv2.addWeighted(layer, a, q, 1 - a, 0)
    q = cv2.GaussianBlur(q, (0, 0), blur / 4)
    return cv2.resize(q, (W, H), interpolation=cv2.INTER_CUBIC)

def glow(arr, cx, cy, r, col, strength=1.0, core=True):
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt((xx - cx * W) ** 2 + (yy - cy * H) ** 2)
    g = np.exp(-(d / (r * W * 3.2)) ** 2) * .55 * strength
    if core: g = np.maximum(g, np.clip((r * W - d) / 3 + 1, 0, 1))
    c = np.array(hexrgb(col), np.float32)
    return arr * (1 - g[..., None]) + c * g[..., None]

def grain(arr, amount=5, seed=1):
    rng = np.random.default_rng(seed); n = rng.normal(0, amount, (H, W, 1)).astype(np.float32)
    return arr + n

def stars(arr, n, seed, maxy=.7):
    rng = random.Random(seed); out = np.ascontiguousarray(arr)
    for _ in range(n):
        x, y = rng.randrange(W), int(rng.random() ** 1.6 * maxy * H); b = rng.uniform(.3, 1)
        bg = out[y, x]; col = tuple(float(bg[k] * (1 - b) + (255, 250, 235)[k] * b) for k in range(3))
        cv2.circle(out, (x, y), 2 if rng.random() < .12 else 1, col, -1, cv2.LINE_AA)
    return out

def save(name, arr):
    a = np.clip(arr, 0, 255).astype(np.uint8)
    bgr = cv2.cvtColor(a, cv2.COLOR_RGB2BGR)
    cv2.imwrite(str(OUT / f"{name}.jpg"), bgr, [cv2.IMWRITE_JPEG_QUALITY, 84, cv2.IMWRITE_JPEG_PROGRESSIVE, 1])
    cv2.imwrite(str(OUT / f"{name}-klein.jpg"), cv2.resize(bgr, (480, 300), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 82])
    print(name, (OUT / f"{name}.jpg").stat().st_size // 1024, "KB")

only = set(sys.argv[2:])
def want(n): return not only or n in only

if want("morgennebel"):
    a = vgrad([(0, '#c9d6df'), (.45, '#eef0ec'), (1, '#f4eee6')])
    a = glow(a, .72, .30, .045, '#fff8ea', .9)
    a = hills(a, [(.56, .05, '#b9c6cf'), (.64, .06, '#9fb0bd'), (.73, .05, '#8598a8'), (.83, .05, '#6c8193'), (.93, .04, '#566b7e')], 3, haze=('#eef0ec', .55))
    save("morgennebel", grain(a, 3))
if want("duenen"):
    a = vgrad([(0, '#f3d9c4'), (.5, '#f7e8d8'), (1, '#f1dcc5')])
    a = glow(a, .25, .26, .05, '#fff4e2', .8)
    a = hills(a, [(.62, .07, '#e9c7a6'), (.71, .08, '#dfb48f'), (.80, .07, '#d3a27c'), (.90, .06, '#c48f69')], 11, haze=('#f7e8d8', .5), freqs=(.7, 1.6, 3.1))
    save("duenen", grain(a, 4))
if want("salbei"):
    a = vgrad([(0, '#e6ebe0'), (1, '#dfe6d8')])
    a = blobs(a, [(.15, .2, .28, '#b9c9ad', .9), (.85, .25, .25, '#f1ede1', .9), (.6, .85, .35, '#9fb596', .8), (.1, .95, .25, '#d7dfc9', .8), (.95, .9, .2, '#c7d3bb', .7)])
    save("salbei", grain(a, 4))
if want("rose"):
    a = vgrad([(0, '#f6e4e2'), (1, '#f3e6ee')])
    a = blobs(a, [(.12, .15, .27, '#efc4c0', .9), (.88, .2, .25, '#f7e2cf', .9), (.7, .9, .33, '#dcc2df', .8), (.2, .9, .25, '#f4d3cf', .8), (.5, .45, .18, '#fbf1ec', .6)])
    save("rose", grain(a, 4))
if want("abendrot"):
    a = vgrad([(0, '#3e3a63'), (.38, '#a15f7c'), (.6, '#ee9f7d'), (.75, '#f6c995'), (1, '#f6c995')])
    a = glow(a, .5, .62, .055, '#ffe6b8', 1)
    a = hills(a, [(.66, .06, '#8c5a7a'), (.74, .06, '#6c4568'), (.83, .05, '#4f3357'), (.93, .04, '#362645')], 21, haze=('#ee9f7d', .35))
    save("abendrot", grain(a, 4))
if want("nacht"):
    a = vgrad([(0, '#0e1424'), (.6, '#1b2540'), (1, '#2a3354')])
    a = stars(a, 520, 5)
    a = glow(a, .8, .18, .026, '#f6efd9', .7)
    a = hills(a, [(.74, .05, '#1d2741'), (.84, .05, '#161e33'), (.94, .04, '#0f1526')], 9, haze=('#2a3354', .35))
    save("nacht", grain(a, 3))
if want("meer"):
    a = vgrad([(0, '#cfe0ea'), (.5, '#eef1ee'), (.5001, '#9fbfcf'), (1, '#4f7d97')])
    a = glow(a, .5, .47, .04, '#fffaf0', .8)
    rng = random.Random(4); s, buf = to_surface(a); c = cairo.Context(s)
    for _ in range(260):  # Lichtreflexe auf dem Wasser
        y = H * (.5 + rng.random() ** 1.8 * .5); half = rng.uniform(20, 160) * (1 + (y / H - .5) * 3); x = W * (.5 + rng.gauss(0, .16))
        c.set_source_rgba(1, .98, .93, rng.uniform(.08, .35) * (1.2 - (y / H - .5))); c.set_line_width(rng.uniform(1.5, 4) * (y / H)); c.move_to(x - half, y); c.line_to(x + half, y); c.stroke()
    s.flush(); a = from_bgra(buf)
    save("meer", grain(a, 3))
if want("wald"):
    a = vgrad([(0, '#dfe5dc'), (.5, '#eef0e8'), (1, '#e6eadf')])
    a = hills(a, [(.52, .05, '#bccab9'), (.62, .05, '#9db29b'), (.72, .05, '#7d977e'), (.83, .05, '#5e7a62'), (.94, .04, '#45604a')], 7, haze=('#eef0e8', .6), trees=(1, .22))
    save("wald", grain(a, 3))
if want("papier"):
    a = vgrad([(0, '#f5f0e6'), (1, '#efe8db')])
    rng = np.random.default_rng(2); fib = rng.normal(0, 1, (H // 2, W // 2)).astype(np.float32)
    fib = cv2.GaussianBlur(fib, (0, 0), sigmaX=6, sigmaY=1.2); fib = cv2.resize(fib, (W, H))
    a = a + fib[..., None] * 10
    a = blobs(a, [(.1, .1, .3, '#f9f5ec', .5), (.9, .9, .35, '#e8dfcf', .45)], 300)
    save("papier", grain(a, 5))
if want("polarlicht"):
    a = vgrad([(0, '#071a22'), (.7, '#10303a'), (1, '#153a3f')])
    a = stars(a, 300, 8, .55)
    q = np.zeros((H // 4, W // 4, 3), np.float32); rng = random.Random(3)
    for k, col in enumerate(['#4fe3b0', '#3fb7c9', '#8f7fe0']):
        ph = rng.uniform(0, 6); pts = np.array([(x, (.32 + .08 * k + .09 * math.sin(x / (W / 4) * 5 + ph) + .04 * math.sin(x / (W / 4) * 13 + ph * 2)) * H / 4) for x in range(0, W // 4, 4)], np.int32)
        cv2.polylines(q, [pts], False, hexrgb(col), 18 - 4 * k, cv2.LINE_AA)
    q = cv2.GaussianBlur(q, (0, 0), 22); q = cv2.resize(q, (W, H), interpolation=cv2.INTER_CUBIC)
    a = a + q * .85
    a = hills(a, [(.84, .04, '#0c2128'), (.94, .03, '#06151a')], 13)
    save("polarlicht", grain(a, 3))
if want("schiefer"):
    a = vgrad([(0, '#e4e6e8'), (1, '#d9dcdf')])
    a = blobs(a, [(.2, .25, .3, '#f2f3f4', .8), (.85, .8, .35, '#c8cdd2', .7), (.7, .2, .2, '#dfe2e5', .6)], 300)
    save("schiefer", grain(a, 3))
