"""Vorschläge für weitere Hintergrundbilder (nutzt die Bausteine aus gen.py)."""
import sys, math, random
src = open(__import__('pathlib').Path(__file__).with_name('hintergruende-erzeugen.py')).read().split("only = set")[0]
exec(src)  # W, H, vgrad, hills, blobs, glow, grain, stars, save, ...
import numpy as np, cv2

def want(n): return len(sys.argv) < 3 or n in sys.argv[2:]

if want("wolkenmeer"):
    a = vgrad([(0, '#9fb7d6'), (.45, '#f2d7c6'), (.62, '#fbe8d6'), (1, '#f6f1ec')])
    a = glow(a, .3, .5, .04, '#fff3df', .9)
    rng = random.Random(2)
    for band, (y0, col, alpha) in enumerate([(.6, '#f3e3dc', .9), (.7, '#ead9d6', .95), (.82, '#ddcdd2', .95), (.93, '#cfc0ca', 1)]):
        q = np.zeros((H // 4, W // 4, 3), np.float32); m = np.zeros((H // 4, W // 4), np.float32)
        for _ in range(70):
            x = rng.uniform(-.05, 1.05) * W / 4; y = (y0 + rng.gauss(0, .025)) * H / 4; r = rng.uniform(.03, .07) * W / 4
            cv2.circle(m, (int(x), int(y)), int(r), 1.0, -1, cv2.LINE_AA)
        cv2.rectangle(m, (0, int((y0 + .03) * H / 4)), (W // 4, H // 4), 1.0, -1)
        m = cv2.GaussianBlur(m, (0, 0), 3); m = cv2.resize(m, (W, H), interpolation=cv2.INTER_CUBIC)[..., None] * alpha
        a = a * (1 - m) + np.array(hexrgb(col), np.float32) * m
    save("wolkenmeer", grain(a, 3))
if want("bergsee"):
    a = vgrad([(0, '#b8cad6'), (.5, '#eef0ea'), (1, '#eef0ea')])
    a = glow(a, .7, .2, .035, '#fffaf0', .8)
    top = hills(a, [(.36, .07, '#b6c3c9'), (.43, .07, '#93a6ad'), (.5, .05, '#6f878f')], 31, haze=('#eef0ea', .55))
    mirror = top[: H // 2][::-1]
    mirror = cv2.GaussianBlur(mirror, (0, 0), sigmaX=2, sigmaY=9)
    water = mirror * .78 + np.array(hexrgb('#5f7f8c'), np.float32) * .22
    a = np.vstack([top[: H // 2], water])
    rng = random.Random(9)
    for _ in range(140):
        y = rng.randrange(H // 2 + 6, H); x = rng.randrange(W); l = rng.randrange(40, 260)
        cv2.line(a, (x, y), (x + l, y), (235, 240, 238), 1, cv2.LINE_AA)
    save("bergsee", grain(a, 3))
if want("winterwald"):
    a = vgrad([(0, '#c9d8e6'), (.6, '#eef2f6'), (1, '#f6f8fa')])
    a = hills(a, [(.58, .04, '#dfe6ee'), (.68, .05, '#a9b9c9'), (.78, .05, '#eaf0f5'), (.86, .04, '#7d93a8'), (.95, .03, '#f4f7fa')], 17, haze=('#eef2f6', .45), trees=(1, .2))
    a = stars(a, 380, 4, 1.0)
    save("winterwald", grain(a, 3))
if want("herbst"):
    a = vgrad([(0, '#f0d2b0'), (.5, '#f8e7d2'), (1, '#f3dcc0')])
    a = glow(a, .78, .3, .045, '#fff0d8', .9)
    a = hills(a, [(.58, .05, '#e0b58e'), (.67, .06, '#cf946a'), (.77, .05, '#b8724f'), (.87, .05, '#94553f'), (.96, .03, '#6f3f33')], 23, haze=('#f8e7d2', .5), trees=(2, .14))
    save("herbst", grain(a, 4))
if want("hoehenlinien"):
    a = vgrad([(0, '#f4efe5'), (1, '#ede6d8')])
    rng = np.random.default_rng(5); f = rng.normal(0, 1, (40, 64)).astype(np.float32)
    f = cv2.resize(cv2.GaussianBlur(f, (0, 0), 4), (W // 2, H // 2), interpolation=cv2.INTER_CUBIC)
    f = (f - f.min()) / (f.max() - f.min())
    lines = np.zeros((H // 2, W // 2), np.uint8)
    for k in range(1, 22):
        m = (f > k / 22).astype(np.uint8)
        cnts, _ = cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(lines, cnts, -1, 255, 1, cv2.LINE_AA)
    lines = cv2.resize(lines, (W, H), interpolation=cv2.INTER_LINEAR).astype(np.float32)[..., None] / 255 * .45
    a = a * (1 - lines) + np.array(hexrgb('#b9a68a'), np.float32) * lines
    save("hoehenlinien", grain(a, 4))
if want("lavendel"):
    a = vgrad([(0, '#cfc6e6'), (.42, '#f1e6ef'), (.5, '#f6ece6'), (1, '#f6ece6')])
    a = glow(a, .5, .44, .05, '#fff4e6', .9)
    a = hills(a, [(.5, .025, '#c9bfd9')], 3, haze=('#f1e6ef', .4))
    s_, buf = to_surface(a); c = cairo.Context(s_)
    hz = .5 * H
    for i in range(-40, 41):
        x0 = W / 2 + i * 18; x1 = W / 2 + i * 260
        g = cairo.LinearGradient(0, hz, 0, H); g.add_color_stop_rgb(0, .72, .62, .82); g.add_color_stop_rgb(1, .45, .33, .62)
        c.move_to(x0 - 4, hz + 6); c.line_to(x1 - 70, H); c.line_to(x1 + 70, H); c.line_to(x0 + 4, hz + 6); c.close_path(); c.set_source(g); c.fill()
    s_.flush(); a = from_bgra(buf)
    m = np.zeros((H, W), np.float32); m[int(hz):] = np.linspace(.55, 0, H - int(hz))[:, None]
    a = a * (1 - m[..., None]) + np.array(hexrgb('#efe4ee'), np.float32) * m[..., None]
    save("lavendel", grain(a, 4))
if want("kirschbluete"):
    a = vgrad([(0, '#f8e9ec'), (1, '#f6eef0')])
    a = blobs(a, [(.1, .1, .3, '#f3cdd6', .8), (.9, .15, .22, '#fbe4e6', .8), (.75, .95, .3, '#ecc4d0', .7), (.2, .85, .2, '#f8dde3', .7)])
    rng = random.Random(6); out = a.copy()
    for _ in range(70):
        x, y = rng.randrange(W), rng.randrange(H); r = rng.uniform(16, 38); ang = rng.uniform(0, 180)
        col = hexrgb(rng.choice(['#f2b9c6', '#f7d0d8', '#eaa3b5'])); al = rng.uniform(.35, .75)
        layer = out.copy(); cv2.ellipse(layer, (x, y), (int(r), int(r * .62)), ang, 0, 360, col, -1, cv2.LINE_AA)
        out = cv2.addWeighted(layer, al, out, 1 - al, 0)
    save("kirschbluete", grain(cv2.GaussianBlur(out, (0, 0), .8), 3))
if want("wellen"):
    a = vgrad([(0, '#e3eef0'), (1, '#d7e7ea')])
    s_, buf = to_surface(a); c = cairo.Context(s_); rng = random.Random(12)
    cols = ['#cfe3e6', '#b6d4d9', '#9cc3ca', '#7fb0b9', '#6399a5', '#4e8493']
    for k, col in enumerate(cols):
        base = H * (.35 + k * .12); ph = rng.uniform(0, 6)
        c.move_to(0, H)
        for x in range(0, W + 20, 20):
            c.line_to(x, base + 50 * math.sin(x / W * 6.28 * 1.3 + ph) + 22 * math.sin(x / W * 6.28 * 3.1 + ph * 2))
        c.line_to(W, H); c.close_path(); r, g, b = hexrgb(col); c.set_source_rgb(r / 255, g / 255, b / 255); c.fill()
    s_.flush(); a = from_bgra(buf)
    save("wellen", grain(a, 3))
