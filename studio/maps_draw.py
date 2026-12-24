"""Рисование карт и схем боя. Вызывается из studio.maps отдельным процессом."""
import json
import os
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import atlas
from .maps import DATA, FPS, H, LA0, LA1, LO0, LO1, W

cv2.setNumThreads(max(1, min(4, (os.cpu_count() or 2) - 1)))
_F = {"b": ("/usr/share/fonts/opentype/linux-libertine/LinLibertine_RB.otf", "C:/Windows/Fonts/palab.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"),
      "i": ("/usr/share/fonts/opentype/linux-libertine/LinLibertine_RI.otf", "C:/Windows/Fonts/palai.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")}


def font(kind, size):
    return ImageFont.truetype(next((f for f in _F[kind] if Path(f).exists()), "DejaVuSerif-Bold.ttf"), size)


def merc(lat):
    return np.degrees(np.log(np.tan(np.pi / 4 + np.radians(np.asarray(lat, float)) / 2)))


Y0, Y1 = float(merc(LA0)), float(merc(LA1))


def ss(x, a, b):
    u = np.clip((x - a) / (b - a), 0, 1)
    return u * u * (3 - 2 * u)


def show(t, a, b, f=.5):
    return float(ss(t, a, a + f) * (1 - ss(t, b - f, b)))


def pop(t, a):
    u = min(max((t - a) / .55, 0), 1)
    return 1 + 2.7 * (u - 1) ** 3 + 1.7 * (u - 1) ** 2 if u > 0 else 0.


def spline(P, n=16, closed=False):
    P = np.asarray(P, float)
    m = len(P)
    g = (lambda i: P[i % m]) if closed else (lambda i: P[min(max(i, 0), m - 1)])
    o = [.5 * (2 * g(i) + (g(i + 1) - g(i - 1)) * u + (2 * g(i - 1) - 5 * g(i) + 4 * g(i + 1) - g(i + 2)) * u * u
               + (3 * g(i) - g(i - 1) - 3 * g(i + 1) + g(i + 2)) * u ** 3) for i in range(m if closed else m - 1) for u in np.arange(n) / n]
    return np.array(o if closed else o + [P[-1]])


# ---------- спрайты: BGRA, uint8 ----------
def arr(im):
    a = np.asarray(im.convert("RGBA"))
    return np.ascontiguousarray(a[..., [2, 1, 0, 3]])


def shadowed(im, r=10, dy=8, k=.6):
    p = r * 3
    o = Image.new("RGBA", (im.width + 2 * p, im.height + 2 * p))
    m = Image.new("L", o.size)
    m.paste(im.getchannel("A"), (p, p + dy))
    o.putalpha(m.filter(ImageFilter.GaussianBlur(r)).point(lambda v: int(v * k)))
    o.alpha_composite(im, (p, p))
    return o


def half(im, extra=0):
    return arr(im.resize((im.width // 2 + extra, im.height // 2 + extra), Image.LANCZOS))


def arc_text(s, size, bend, fill, track):
    f = font("b", size)
    ws = [f.getlength(c) + track for c in s]
    T = sum(ws)
    im = Image.new("RGBA", (int(T + size * 2), int(size * 2.6 + abs(bend) * T)), (20, 14, 8, 0))
    x = -T / 2
    for c, w in zip(s, ws):
        u = (x + w / 2) / (T / 2)
        y = bend * T * u * u
        g = Image.new("RGBA", (size * 2, size * 2), fill + (0,))
        ImageDraw.Draw(g).text((size, size), c, font=f, fill=fill + (255,), anchor="mm")
        g = g.rotate(-np.degrees(np.arctan(4 * bend * u)), Image.BICUBIC)
        im.alpha_composite(g, (int(im.width / 2 + x + w / 2 - size), int(size * .3 + (abs(bend) * T if bend < 0 else 0) + y)))
        x += w
    a = im.getchannel("A").filter(ImageFilter.GaussianBlur(size / 11)).point(lambda v: min(255, int(v * 1.3)))
    o = Image.new("RGBA", im.size, (12, 9, 6, 255))
    o.putalpha(a)
    o.alpha_composite(im)
    return arr(o)


def paper(w, h, seed, folds=True):
    r = np.random.default_rng(seed)
    up = lambda k: cv2.resize(r.random((h // k + 2, w // k + 2), np.float32), (w, h), interpolation=cv2.INTER_CUBIC)  # noqa: E731
    g = .7 * up(14) + .3 * r.random((h, w), np.float32)
    a = np.empty((h, w, 4), np.float32)
    a[..., :3] = np.array([.95, .86, .67]) * (.88 + .18 * g[..., None])
    yy, xx = np.mgrid[:h, :w]
    e = np.minimum.reduce([xx, w - 1 - xx, yy * 1.6, (h - 1 - yy) * 1.6]) - 3 - 5 * up(9)
    a[..., 3] = np.clip(e, 0, 1)
    a[..., :3] *= (1 - .45 * np.exp(-np.maximum(e, 0) / 11))[..., None]
    for x0 in (h * .17, w - 1 - h * .17) if folds else ():
        a[..., :3] *= (1 - .42 * np.exp(-((xx - x0) / (h * .055)) ** 2))[..., None]
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def ribbon(s, size=34):
    f = font("b", size * 2)
    w, h = int(f.getlength(s)) + 184, int(size * 3.5)
    im = paper(w, h, len(s))
    ImageDraw.Draw(im).text((w / 2, h / 2), s, font=f, fill=(70, 22, 14, 255), anchor="mm")
    return half(shadowed(im, 14, 10))


def pill(s, size=34):
    f = font("b", size * 2)
    w, h = int(f.getlength(s)) + size * 3, int(size * 2.9)
    im = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((3, 3, w - 4, h - 4), h // 2, fill=(22, 14, 11, 235), outline=(214, 172, 92, 255), width=5)
    d.text((w / 2, h / 2), s, font=f, fill=(255, 246, 224, 255), anchor="mm")
    return half(shadowed(im, 12, 8))


def medal(imgdir, por, col):
    """Портрет из кадра ролика в золотом ободе; без портрета — щит со стягом."""
    D, z = 460, 520
    im = Image.new("RGBA", (z, z))
    d = ImageDraw.Draw(im)
    for q, c in ((0, (60, 36, 14)), (5, (222, 178, 92)), (20, col)):
        d.ellipse((q, q, z - 1 - q, z - 1 - q), fill=c + (255,))
    src = imgdir / f"{por[0]}.png" if por else None
    if src and src.exists():
        s = Image.open(src).convert("RGB")
        r = por[3] * s.width
        cx, cy = min(max(por[1] * s.width, r), s.width - r), min(max(por[2] * s.height, r), s.height - r)
        s = s.crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r))).resize((D, D), Image.LANCZOS)
        m = Image.new("L", (D, D))
        ImageDraw.Draw(m).ellipse((4, 4, D - 5, D - 5), fill=255)
        im.paste(s, (30, 30), m)
    else:
        d.ellipse((60, 60, z - 61, z - 61), outline=(222, 178, 92, 255), width=8)
        d.rectangle((196, 110, 210, 420), fill=(236, 214, 168, 255))
        d.polygon([(210, 122), (386, 150), (330, 196), (392, 250), (210, 262)], fill=(245, 232, 204, 255))
        d.polygon([(203, 74), (222, 112), (184, 112)], fill=(236, 214, 168, 255))
    return half(shadowed(im, 16, 12))


def small_note(s):
    f = font("i", 30)
    n = Image.new("RGBA", (int(f.getlength(s)) + 40, 60), (20, 14, 8, 0))
    ImageDraw.Draw(n).text((20, 30), s, font=f, fill=(240, 232, 212, 255), stroke_width=2, stroke_fill=(20, 14, 8, 255), anchor="lm")
    return arr(n)


def framed(path, w=600):
    s = Image.open(path).convert("RGB")
    s = s.resize((w * 2, int(w * 2 * s.height / s.width)), Image.LANCZOS)
    im = Image.new("RGBA", (s.width + 28, s.height + 28), (244, 238, 222, 255))
    im.paste(s, (14, 14))
    return half(shadowed(im, 26, 18, .75))


# ---------- наложение ----------
def mix(roi, src, a):
    """roi = roi*(1-a) + src*a, маска float32."""
    roi[:] = cv2.blendLinear(roi, src, 1 - a, a)


def put(img, sp, cx, cy, k=1., a=1., ang=0.):
    if a <= .004 or k <= .012:
        return
    h, w = sp.shape[:2]
    if k < .5:
        q = max(k * 1.5, 2 / min(h, w))
        sp = cv2.resize(sp, None, fx=q, fy=q, interpolation=cv2.INTER_AREA)
        k *= w / sp.shape[1]
        h, w = sp.shape[:2]
    c, s = np.cos(ang) * k, np.sin(ang) * k
    hw, hh = (abs(c) * w + abs(s) * h) / 2 + 1, (abs(s) * w + abs(c) * h) / 2 + 1
    x0, y0, x1, y1 = max(0, int(cx - hw)), max(0, int(cy - hh)), min(W, int(cx + hw) + 1), min(H, int(cy + hh) + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    M = np.array([[c, -s, cx - x0 - c * w / 2 + s * h / 2], [s, c, cy - y0 - s * w / 2 - c * h / 2]])
    q = cv2.warpAffine(sp, M, (x1 - x0, y1 - y0), flags=cv2.INTER_LINEAR)
    al = q[..., 3].astype(np.float32) * (a / 255)
    mix(img[y0:y1, x0:x1], cv2.cvtColor(q, cv2.COLOR_BGRA2BGR), al)


_flat = {}


def flat(col):
    if col not in _flat:
        _flat[col] = np.full((H, W, 3), col, np.uint8)
    return _flat[col]


def soft(img, small, col, k):
    """Мягкое пятно: маска 1/8 размера, 0..1."""
    a = cv2.resize(cv2.GaussianBlur(small, (0, 0), 2.2), (W, H), interpolation=cv2.INTER_LINEAR)
    mix(img, flat(col), np.clip(a * k, 0, k))


def ipts(p):
    return np.round(np.clip(p, -3000, 6000) * 16).astype(np.int32)


# ---------- карта ----------
class World:
    def __init__(self):
        big = cv2.imdecode(np.fromfile(DATA / "world.jpg", np.uint8), cv2.IMREAD_COLOR)
        self.lv = [(72., big)]
        for p in (48., 32., 20.):
            self.lv.append((p, cv2.resize(big, (int(big.shape[1] * p / 72), int(big.shape[0] * p / 72)), interpolation=cv2.INTER_AREA)))
        land = cv2.imdecode(np.fromfile(DATA / "land.png", np.uint8), cv2.IMREAD_GRAYSCALE)
        self.land = land.astype(np.float32) / 255   # 18 точек на градус

    def cam(self, lon, y, wdeg):
        self.x0, self.k, self.wd = lon - wdeg / 2, W / wdeg, wdeg
        self.y1 = y + H / self.k / 2

    def xy(self, lon, lat):
        return (lon - self.x0) * self.k, (self.y1 - float(merc(lat))) * self.k

    def base(self):
        p, im = next(((p, im) for p, im in reversed(self.lv) if p >= self.k * .92), self.lv[0])
        q = p / self.k
        ax, ay = max(0, int((self.x0 - LO0) * p) - 2), max(0, int((Y1 - self.y1) * p) - 2)
        c = im[ay:ay + int(H * q) + 6, ax:ax + int(W * q) + 6]
        M = np.array([[1 / q, 0, (LO0 + ax / p - self.x0) * self.k], [0, 1 / q, (self.y1 - Y1 + ay / p) * self.k]])
        return cv2.warpAffine(c, M, (W, H), flags=cv2.INTER_CUBIC if q < .8 else cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

    def sdf(self, poly):
        h, w = self.land.shape
        q = spline(poly, 10, True)
        m = np.zeros((h, w), np.uint8)
        cv2.fillPoly(m, [ipts(np.stack([(q[:, 0] - LO0) * 18, (Y1 - merc(q[:, 1])) * 18], 1))], 1, cv2.LINE_8, 4)
        d = cv2.distanceTransform(m, cv2.DIST_L2, 5) - cv2.distanceTransform(1 - m, cv2.DIST_L2, 5)
        g = cv2.resize(np.random.default_rng(4).random((h // 22, w // 22), np.float32), (w, h), interpolation=cv2.INTER_CUBIC) - .5
        return ((d + g * 24) / 18).astype(np.float32)

    def view(self, d, out=-9.):
        """Участок поля расстояний под камерой, половинный размер кадра."""
        k = self.k / 2
        M = np.array([[k / 18, 0, (LO0 - self.x0) * k], [0, k / 18, (self.y1 - Y1) * k]])
        return cv2.warpAffine(d, M, (W // 2, H // 2), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=out)

    def realm(self, img, d, col, a, land):
        """Закраска земли с горящей границей. d и land — уже участки под камерой (view)."""
        k = self.k / 2
        x, y, w, h = cv2.boundingRect((d > -5 / k).astype(np.uint8))
        if a <= .004 or w < 3 or h < 3:
            return
        img, px, L = img[2 * y:2 * (y + h), 2 * x:2 * (x + w)], d[y:y + h, x:x + w] * k, land[y:y + h, x:x + w] * a
        W, H = 2 * w, 2 * h
        ins = np.clip(px + .5, 0, 1) * L
        al = cv2.resize(.42 * ins + .34 * cv2.exp(np.minimum(-px / 13, 0)) * ins, (W, H), interpolation=cv2.INTER_LINEAR)
        b, g, r = col[2], col[1], col[0]
        T = np.array([[.3 * b, .3 * b, .3 * b, 140 * b], [.3 * g, .3 * g, .3 * g, 140 * g], [.3 * r, .3 * r, .3 * r, 140 * r]])
        mix(img, cv2.transform(img, T), al)
        line = cv2.resize(cv2.exp(-(px / 1.35) ** 2) * L * .92, (W, H), interpolation=cv2.INTER_LINEAR)
        mix(img, flat(tuple(int(255 * (.35 + .65 * c)) for c in (b, g * .9 + .1, r)) if col != RED else (117, 204, 255))[:H, :W].copy(), line)


RED, BLUE = (.92, .17, .10), (.20, .42, .78)
PALETTE = [RED, (.93, .62, .12), (.30, .62, .30), (.55, .32, .72), (.16, .58, .66), (.80, .36, .50)]


def head(route_m, xy, u):
    """Положение головы колонны и пройденная часть пути."""
    g = np.r_[0, np.cumsum(np.hypot(*np.diff(route_m, axis=0).T))]
    at = u * g[-1]
    p = np.array([np.interp(at, g, xy[:, 0]), np.interp(at, g, xy[:, 1])])
    return p, np.vstack([xy[g < at], p])


def draw_route(img, c):
    if len(c) < 2:
        return
    L = np.r_[0, np.cumsum(np.hypot(*np.diff(c, axis=0).T))]
    small = np.zeros((H // 8, W // 8), np.float32)
    cv2.polylines(small, [ipts(c / 8)], False, 1., 2, cv2.LINE_AA, 4)
    soft(img, small, (6, 8, 12), .6)
    dash = [np.stack([np.interp(z, L, c[:, 0]), np.interp(z, L, c[:, 1])], 1) for a in np.arange(0, L[-1], 34)
            for z in [np.r_[np.arange(a, min(a + 21, L[-1]), 4), min(a + 21, L[-1])]]]
    dash = [ipts(z) for z in dash if -40 < z[0, 0] < W + 40 and -40 < z[0, 1] < H + 40]
    cv2.polylines(img, dash, False, (204, 236, 250), 16, cv2.LINE_AA, 4)
    cv2.polylines(img, dash, False, (20, 33, 219), 9, cv2.LINE_AA, 4)


def dot(img, x, y, a):
    if a > 0 and -50 < x < W + 50 and -50 < y < H + 50:
        for r, c in ((15, (8, 12, 18)), (12, (178, 230, 250)), (7, (18, 26, 158))):
            cv2.circle(img, (int(x * 16), int(y * 16)), int(r * a * 16), c, -1, cv2.LINE_AA, 4)


class MapScene:
    def __init__(self, sp, dur, lang, imgdir):
        self.sp, self.dur, ru = sp, dur, lang == "ru"
        self.m = World()
        nm = lambda v: v[2] if ru else v[1]  # noqa: E731
        R = [atlas.REALMS[r] for r in sp["realms"]]
        self.years = [r[0] for r in R]
        self.grow = len(R) > 1 and len({r[1] for r in R}) == 1       # одна держава растёт; иначе несколько соседей сразу
        self.sd = [self.m.sdf(r[4]) for r in R]
        self.nb = []
        for n in sp["neighbors"]:
            v = atlas.REALMS[n]
            self.nb.append((self.m.sdf(v[4]), arc_text(nm(v), 110, .03, (222, 228, 236), 30), v[3]))
        self.lab = [(arc_text(nm(r), 150, .035, (255, 226, 170), 44), r[3]) for r in (R[:1] if self.grow else R)]
        self.anch = [r[3] for r in R]
        self.seas = [(arc_text(s[1] if ru else s[0], 90, 0, (150, 205, 235), 8), *s[2:]) for s in atlas.SEAS]
        at = lambda x: atlas.CITIES[x][:2] if isinstance(x, str) else tuple(x)  # noqa: E731
        route = [at(x) for x in sp["route"]]
        # время: сначала рост державы, потом поход
        self.t_r = (0 if not route else dur * (.40 if self.grow else .14 if R else .04), dur * (.93 if route else 1))
        self.t_g = (min(1.2, dur * .12), dur * (.36 if route else .72))
        self.rt = None
        if route:
            p = spline(route, 18) if len(route) > 2 else np.linspace(route[0], route[1], 40)
            self.rt = p
            self.rm = np.stack([p[:, 0], merc(p[:, 1])], 1)
            self.rg = np.r_[0, np.cumsum(np.hypot(*np.diff(self.rm, axis=0).T))]
            self.rg /= self.rg[-1]
        ids = list(dict.fromkeys([x for x in sp["route"] if isinstance(x, str)] + sp["cities"]))
        self.city = []
        for i, c in enumerate(ids):
            lo, la = at(c)
            if c in sp["route"]:
                j = min(range(len(route)), key=lambda q: abs(route[q][0] - lo) + abs(route[q][1] - la))
                f = self.rg[min(j * 18, len(self.rg) - 1)] if len(route) > 2 else float(j)
                t0 = max(.3, self.when(f) - .15)
            else:
                a, b = (.3, .5) if route else (.12, .7)
                t0 = dur * (a + (b - a) * i / max(1, len(ids) - 1))
            self.city.append([ribbon(nm(atlas.CITIES[c][1:]) .upper(), 28), lo, la, t0, (0, 54)])
        if route:
            self.med = medal(imgdir, sp.get("portrait"), (120, 24, 18))
            self.name = ribbon(sp["army"], 32) if sp["army"] else None
            self.cnt = pill(sp["count"], 34) if sp["count"] else None
        self.title = ribbon(sp["title"], 46) if sp["title"] else None
        self.yr = {y: ribbon(y, 58) for y in self.years if y} if self.grow or self.title is None else {}
        self.note = small_note("Границы приблизительные" if ru else "Borders are approximate") if R else None
        self._camera(R, route)
        self._place()

    def when(self, f):
        """Когда голова колонны проходит долю f пути (разгон и торможение)."""
        u = np.linspace(0, 1, 200)
        return float(self.t_r[0] + (self.t_r[1] - self.t_r[0]) * np.interp(f, .35 * u + .65 * ss(u, 0, 1), u))

    def prog(self, t):
        u = min(max((t - self.t_r[0]) / (self.t_r[1] - self.t_r[0]), 0), 1)
        return .35 * u + .65 * float(ss(u, 0, 1))

    def _camera(self, R, route):
        def fit(pts, pad, mn=18.):
            p = np.asarray(pts, float)
            x, y = p[:, 0], merc(p[:, 1])
            wd = min(max((x.max() - x.min()) * pad, (y.max() - y.min()) * pad * 16 / 9, mn), 121.)
            return (x.max() + x.min()) / 2, (y.max() + y.min()) / 2, wd
        K, d = [], self.dur
        if R and (self.grow or not route):
            if self.grow:
                end = fit([(c[1], c[2]) for c in self.city], 2.6, 46) if self.city and not route else fit(R[-1][4], 1.22)
                K += [(0, *fit(R[0][4], 1.45)), (self.t_g[1] * (.6 if self.city and not route else 1), *end)]
            else:
                a = fit([p for r in R for p in r[4]], 1.22)
                K += [(0, *a), (d, a[0], a[1], a[2] * .94)]
        if route:
            n = len(self.rt)
            a, b = self.t_r
            up = lambda q: (q[0], q[1] + q[2] * .055, q[2])      # noqa: E731  — над головой колонны нужен портрет
            K += [(a + .06 * (b - a), *up(fit(self.rt[:max(3, n // 3)], 1.9, 24))), (a + .5 * (b - a), *up(fit(self.rt[n // 4:3 * n // 4 + 1], 1.7, 24))),
                  (b, *up(fit(self.rt[n * 3 // 5:], 1.8, 22)))]
        elif not R:
            a = fit([(c[1], c[2]) for c in self.city], 1.8, 30)
            K += [(0, a[0], a[1], a[2] * 1.18), (d, *a)]
        K = np.array(K)
        self.tt = np.arange(-3, d + 3, 1 / 30)
        s = min(.9, d * .07) * 30
        z = np.arange(-int(3 * s), int(3 * s) + 1)
        ker = np.exp(-(z / s) ** 2 / 2)
        ker /= ker.sum()
        f = [np.convolve(np.pad(np.interp(self.tt, K[:, 0], v), len(z) // 2, mode="edge"), ker, "valid") for v in (K[:, 1], K[:, 2], np.log(K[:, 3]))]
        wd = np.minimum(np.exp(f[2]), min((LO1 - LO0), (Y1 - Y0) * 16 / 9) * .98)
        self.path = [np.clip(f[0], LO0 + wd / 2, LO1 - wd / 2), np.clip(f[1], Y0 + wd * 9 / 32, Y1 - wd * 9 / 32), wd]

    def look(self, t):
        self.m.cam(*(float(np.interp(t, self.tt, p)) for p in self.path))

    def _place(self):
        """Подписи городов: сторона, где не мешают друг другу и дороге."""
        for i, c in enumerate(self.city):
            best = None
            for tq in (c[3] + 1.2,):
                self.look(min(tq, self.dur))
                x, y = self.m.xy(c[1], c[2])
                h, w = c[0].shape[:2]
                boxes = []
                for o in self.city[:i]:
                    ox, oy = self.m.xy(o[1], o[2])
                    boxes += [(ox + o[4][0], oy + o[4][1], o[0].shape[1] - 60, 58), (ox, oy, 34, 34)]
                rp = np.array([self.m.xy(*p) for p in self.rt[::3]]) if self.rt is not None else np.zeros((0, 2))
                e = w / 2 - 12
                for k, (dx, dy) in enumerate(((0, 54), (e, 40), (-e, 40), (e + 14, 0), (-e - 14, 0), (0, -54), (e, -40), (-e, -40))):
                    X, Y = x + dx, y + dy
                    cost = k * .4 + sum(8 for bx, by, bw, bh in boxes if abs(X - bx) < (w - 60 + bw) / 2 and abs(Y - by) < (58 + bh) / 2)
                    cost += .7 * np.sum((np.abs(rp[:, 0] - X) < w / 2 - 20) & (np.abs(rp[:, 1] - Y) < 34)) if len(rp) else 0
                    cost += 6 * (X - w / 2 < 0 or X + w / 2 > W or Y < 40 or Y > H - 170)
                    if best is None or cost < best[0]:
                        best = (cost, dx, dy)
            c[4] = best[1:]

    def frame(self, t):
        m, dur = self.m, self.dur
        self.look(t)
        img = m.base()
        main, land = None, m.view(m.land, 0.) if self.sd or self.nb else None
        g0, g1 = self.t_g
        stage = 0.
        if self.sd and self.grow:
            n = len(self.sd) - 1
            stage = float(np.clip((t - g0) / (g1 - g0), 0, 1)) * n
            i = min(int(stage), n - 1)
            f = float(ss(stage - i, .08, .92))
            main = cv2.addWeighted(m.view(self.sd[i]), 1 - f, m.view(self.sd[i + 1]), f, 0)
            stage = i + f
        elif len(self.sd) == 1:
            main = m.view(self.sd[0])
        for d, _, _ in self.nb:
            a = .55 * float(ss(t, .1, .8))
            v = m.view(d)
            m.realm(img, v if main is None else np.minimum(v, -main), BLUE, a, land)
        if main is not None:
            m.realm(img, main, RED, float(ss(t, .1, min(1.3, dur * .2))), land)
        else:
            for i, d in enumerate(self.sd):
                m.realm(img, m.view(d), PALETTE[i % 6], float(ss(t, .1 + i * .35, 1.1 + i * .35)), land)
        # подписи земель, морей
        def lab(s, lo, la, deg, al, an=0.):
            k = max(deg * m.k / s.shape[1], .24 if al and s.shape[0] > 200 else 0)
            if s.shape[0] * k > 14:
                put(img, s, *m.xy(lo, la), k, al, an)
        for s, lo, la, deg, an in self.seas:
            if deg * m.k > 110:
                lab(s, lo, la, deg, .85 * float(ss(t, .5, 1.3)), np.radians(an))
        out = 1 - float(ss(t, self.t_r[0] + .8, self.t_r[0] + 2)) if self.rt is not None and self.sd else 1
        for _, s, (lo, la, deg) in self.nb:
            x, y = m.xy(lo, la)
            if main is not None and 0 <= x < W and 0 <= y < H and main[int(y) // 2, int(x) // 2] > -1.5:
                continue        # землю под подписью уже заняли
            lab(s, lo, la, deg, .8 * float(ss(t, .6, 1.4)))
        if self.sd and self.grow:
            q = np.array([np.interp(stage, range(len(self.anch)), [a[j] for a in self.anch]) for j in range(3)])
            s = self.lab[0][0]
            k = min(q[2] * m.k, W * .52) / s.shape[1]
            w, (x, y) = s.shape[1] * k / 2 + 30, m.xy(q[0], q[1])
            x, y = float(np.clip(x, w, W - w)), float(np.clip(y, 240, H - 260))      # подпись не уходит за край кадра
            if main[int(y) // 2, int(x) // 2] > 1:
                put(img, s, x, y, k, .95 * float(ss(t, .6, 1.4)) * out)
        else:
            for i, (s, a) in enumerate(self.lab):
                lab(s, *a, .95 * float(ss(t, .6 + i * .35, 1.4 + i * .35)))
        xy = None
        if self.rt is not None and t > self.t_r[0]:
            xy = np.array([m.xy(*p) for p in self.rt])
            p, c = head(self.rm, xy, self.prog(t))
            draw_route(img, c)
        for s, lo, la, t0, (dx, dy) in self.city:
            if t > t0:
                x, y = m.xy(lo, la)
                dot(img, x, y, min(1, (t - t0) * 4))
                put(img, s, x + dx, y + dy, pop(t, t0))
        if xy is not None:
            q = pop(t, self.t_r[0])
            put(img, self.med, p[0], p[1] - 118 * q, .72 * q)
            if self.cnt is not None:
                put(img, self.cnt, p[0], p[1] - 14 * q, .95 * q)
            if self.name is not None:
                put(img, self.name, p[0], p[1] - 232 * q, .95 * pop(t, self.t_r[0] + .4))
        if self.yr:
            i = min(int(stage + .5), len(self.years) - 1) if self.years else 0
            if self.years and t > .3:
                s = self.yr[self.years[i]]
                put(img, s, s.shape[1] / 2 + 36, 92, pop(t, .3))
        if self.title is not None:
            put(img, self.title, W - self.title.shape[1] / 2 - 30, 78, pop(t, .4 if not self.grow else max(.4, self.t_r[0])))
        if self.note is not None:
            put(img, self.note, W - self.note.shape[1] / 2 - 20, 150 if self.title is not None else 60, 1, .8 * float(ss(t, .8, 1.4)))
        return img

    def sounds(self):
        o = [("boom", .2, .3)]
        if self.rt is not None:
            o += [("whoosh", self.t_r[0], .2), ("boom", self.t_r[0] + .1, .22)] + [("hoof", t, .10) for t in np.arange(self.t_r[0] + .3, self.t_r[1], .11)]
        elif self.grow:
            o += [("whoosh", self.t_g[0], .2), ("boom", self.t_g[1], .25)]
        return o + [("tick", c[3], .12) for c in self.city]


# ---------- схема боя ----------
def ground(river):
    w, h, r = 2300, 1300, np.random.default_rng(12)
    up = lambda c, s: cv2.resize(np.random.default_rng(s).random((int(c * h / w) + 2, c + 2), np.float32), (w, h), interpolation=cv2.INTER_CUBIC)  # noqa: E731
    a = (.5 * up(4, 1) + .3 * up(22, 2) + .2 * up(70, 3))[..., None]
    G = np.array([.19, .38, .40], np.float32) * (1 - a) + np.array([.29, .52, .60], np.float32) * a
    fib = cv2.GaussianBlur(r.normal(0, 1, (h, w)).astype(np.float32), (0, 0), sigmaX=.7, sigmaY=2.4)
    G *= (1 + fib * .42 + (up(500, 5) - .5) * .35 + (up(40, 8) - .5) * .35)[..., None]
    for _ in range(900):
        x, y, q = int(r.integers(0, w)), int(r.integers(0, h)), r.uniform(2, 6)
        cv2.circle(G, (int(x + q * .7), int(y + q * .8)), int(q * 1.1), (.07, .13, .15), -1, cv2.LINE_AA)
        cv2.circle(G, (x, y), int(q), tuple(float(v) for v in np.array([.12, .30, .27]) * r.uniform(.8, 1.25)), -1, cv2.LINE_AA)
    if river:
        riv = spline([(1010, -60), (930, 160), (1060, 380), (960, 600), (900, 800), (1040, 1030), (980, 1370)], 30)
        d = np.full((h, w), 255, np.uint8)
        cv2.polylines(d, [np.round(riv).astype(np.int32)], False, 0, 1)
        d = cv2.distanceTransform(d, cv2.DIST_L2, 5) + (up(60, 6) - .5) * 26
        bank, wat = ss(-d, -78, -38)[..., None] * .75, ss(-d, -37, -31)[..., None]
        G = G * (1 - bank) + np.array([.36, .52, .60], np.float32) * (.85 + .3 * a) * bank
        G = G * (1 - wat) + np.array([.30, .24, .09], np.float32) * (1 + (up(120, 7) - .5) * .35 + .5 * np.exp(-((d - 31) / 3.) ** 2))[..., None] * wat
    return (np.clip(G, 0, 1) * 255).astype(np.uint8)


def riders():
    """Всадник сверху, смотрит вправо. Половинный размер: на экране он ещё меньше."""
    HR = {}
    for side, cloak, helm in (("w", (.86, .10, .06), (.42, .28, .16)), ("l", (.12, .32, .80), (.82, .85, .90))):
        for v, col in enumerate(((.32, .18, .09), (.22, .13, .08), (.45, .29, .15), (.55, .50, .44))):
            z = np.zeros((96, 144, 4), np.float32)
            e = lambda c, ax, cc, al=1.: cv2.ellipse(z, c, ax, 0, 0, 360, (*[float(q) for q in cc], al), -1, cv2.LINE_AA)  # noqa: E731,B023
            e((72, 54), (40, 15), (0, 0, 0), .45)
            z = cv2.GaussianBlur(z, (0, 0), 3)
            col, dk = np.array(col), np.array(col) * .55
            for c, ax, cc in (((30, 48), (12, 4), dk), ((64, 48), (32, 12), dk), ((64, 47), (30, 10), col), ((98, 48), (15, 6), col), ((114, 48), (9, 5), col * .9),
                              ((60, 48), (11, 17), np.array(cloak) * .6), ((60, 47), (9, 15), cloak), ((62, 48), (8, 8), np.array(helm) * .6), ((62, 47), (6, 6), helm), ((60, 45), (2, 2), (1, .97, .9))):
                e(c, ax, cc)
            if side == "l":
                e((66, 64), (8, 5), (.75, .16, .12))
                e((66, 64), (3, 2), (.95, .85, .5))
            cv2.line(z, (56, 31), (112, 27) if side == "l" else (76, 27), (.25, .17, .09, 1), 2, cv2.LINE_AA)
            HR[side, v] = cv2.resize((np.clip(z, 0, 1) * 255).astype(np.uint8)[..., [2, 1, 0, 3]], (108, 72), interpolation=cv2.INTER_AREA)
    return HR


class Battle:
    """Время боя b идёт от b0 до 15 при любой длине сцены."""
    C = (1340., 500.)

    def __init__(self, sp, dur, lang, imgdir):
        self.sp, self.dur, self.plan = sp, dur, sp["plan"]
        self.b0 = {"feint": 0., "encircle": 6.4, "charge": 0.}[self.plan]
        self.G, self.HR = ground(sp["river"]), riders()
        self.U = self._charge() if self.plan == "charge" else self._trap()
        self.side = np.array([u[0] == "l" for u in self.U])
        self.v = [u[2] for u in self.U]
        self.ph = np.array([u[3] for u in self.U])
        self.tb = np.arange(-2, 18, .05)
        P = np.array([[np.interp(self.tb, u[1][:, 0], u[1][:, k]) for u in self.U] for k in (1, 2)])   # 2 × воины × время
        ker = np.exp(-(np.arange(-14, 15) / 7.) ** 2 / 2)
        ker /= ker.sum()
        self.P = np.array([[np.convolve(np.pad(r, 14, mode="edge"), ker, "valid") for r in q] for q in P])
        self.fall = np.where(self.side, 10.6 + (np.arange(len(self.U)) * 7919 % 100) / 100 * 5.2, 99.)
        self.lead = {k: np.arange(len(self.U))[self.side == (k == "l")][:72 if k == "l" else 48] for k in "lw"}
        self.med = {"w": medal(imgdir, sp.get("portrait"), (120, 24, 18)), "l": medal(imgdir, sp.get("portrait2"), (22, 46, 110))}
        self.nam = {"w": ribbon(sp["winner"], 32), "l": ribbon(sp["loser"], 32)}
        self.title = ribbon(sp["title"], 46) if sp["title"] else None
        self.note = small_note(sp["note"] or ("Схема" if lang == "ru" else "Schematic view"))
        self.ins = [framed(imgdir / f"{k}.png", 560) for k in sp["insets"] if (imgdir / f"{k}.png").exists()]

    def _trap(self):
        R, U = np.random.default_rng(21), []
        cx, cy = self.C
        for gx, gy, dl in ((0, 500, 0), (-260, 610, .5), (-250, 385, .7), (-560, 500, 1.0), (-820, 590, 1.4), (-830, 410, 1.5)):
            for i in range(24):
                ox, oy = (i % 6) * 46 - 115 + R.normal(0, 7), (i // 6) * 40 - 60 + R.normal(0, 6)
                an, rr = R.uniform(0, 6.28), 165 * np.sqrt(R.random())
                fx, fy = cx + rr * np.cos(an) * 1.25, cy + rr * np.sin(an)
                U.append(("l", np.array([(dl * .3, 420 + gx + ox, gy + oy), (7.6, 1330 + gx * .42 + ox, gy * .55 + 225 + oy), (10.2, fx, fy), (15, fx * .93 + 94, fy * .93 + 35)]), i % 4, R.uniform(0, 6)))
        for i in range(48):
            ox, oy = (i % 8) * 44 - 154 + R.normal(0, 9), (i // 8) * 42 - 105 + R.normal(0, 8)
            y = 230 + i * 11.5
            f = lambda x: x - abs(y - 500) ** 1.7 * .0075 + ox * .2  # noqa: E731,B023
            U.append(("w", np.array([(0, 905 + ox, 500 + oy), (7.0, 1830 + ox, 500 + oy), (8.4, 1880 - abs(y - 500) * .25, y), (10.6, f(1690), y), (15, f(1655), y)]), i % 4, R.uniform(0, 6)))
        for sg in (-1, 1):
            for i in range(66):
                f, row = (i // 3) / 21, i % 3
                th, rx, ry = np.radians(38 + f * 132), 375 + row * 46, 285 + row * 42
                fx, fy, j = cx + rx * np.cos(th), cy + sg * ry * np.sin(th), R.normal(0, 7, 2)
                U.append(("w", np.array([(5.6 + f * .2, 1500 + f * 460, 500 + sg * (760 + row * 46)), (8.6, 1700 - f * 560, 500 + sg * (470 + row * 44)), (10.8, fx, fy), (15, fx * .95 + 67, fy * .95 + 25)]) + np.array([0, *j]), i % 4, R.uniform(0, 6)))
        return U

    def _charge(self):
        R, U = np.random.default_rng(22), []
        for side, sx, n in (("w", -1, 168), ("l", 1, 144)):
            for i in range(n):
                c, r = i % 6, i // 6
                y = 500 + (r - n / 12) * 25 + R.normal(0, 5)
                j, k = R.normal(0, 8), R.uniform(-1, 1)
                x0, xm = 1050 + sx * (620 + c * 46) + j, 1050 + sx * (26 + c * 40) + j
                end = [(11, xm + 190, y + k * 25), (15, xm + 330 + 25 * k, y + k * 50)] if side == "w" else [(11, xm + 260 + 60 * abs(k), y + k * 60), (15, xm + 560 + 260 * abs(k), y + k * 150)]
                U.append((side, np.array([(1.2 + abs(k) * .4, x0, y), (5.4 + abs(k) * .5, xm, y), (8.2, xm + sx * 5, y)] + end), i % 4, R.uniform(0, 6)))
        self.C = (1050., 500.)
        return U

    def pos(self, b):
        i = min(max((b + 2) / .05, 0), len(self.tb) - 2)
        k, f = int(i), i - int(i)
        p = self.P[:, :, k] * (1 - f) + self.P[:, :, k + 1] * f
        return p[0] + 5 * np.sin(b * 1.7 + self.ph), p[1] + 5 * np.cos(b * 1.3 + self.ph)

    def frame(self, t):
        b = self.b0 + (15 - self.b0) * t / self.dur
        sp = (15 - self.b0) / self.dur
        k = 1.02 + .18 * t / self.dur * (15 - self.b0) / 15
        cx = 1050. + 60 * float(ss(b, 8, 15)) if self.plan == "charge" else float(np.interp(b, [0, 3, 8, 10.5, 15], [860, 1010, 1290, 1215, 1205]))
        cy = 510.
        fx, fy = (lambda x: (x - cx) * k + W / 2), (lambda y: (y - cy) * k + H / 2)
        M = np.array([[k, 0, W / 2 - (cx + 115) * k], [0, k, H / 2 - (cy + 110) * k]])
        img = cv2.warpAffine(self.G, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        x, y = self.pos(b)
        x2, y2 = self.pos(b + .12)
        dx, dy = x2 - x, y2 - y
        v = np.hypot(dx, dy) / .12
        dust = np.zeros((H // 8, W // 8), np.float32)
        for j, lag in enumerate((.25, .6, 1.)):
            px, py = self.pos(b - lag)
            for i in np.nonzero(v > 30)[0]:
                cv2.circle(dust, (int(fx(px[i]) / 8), int(fy(py[i]) / 8)), 3 + 2 * j, float(min(v[i] / 160, 1) * .5 * (1 - j * .25)), -1)
        X, Y = fx(x), fy(y)
        mv = v > 21
        tgt = np.where(self.side, np.arctan2(y - self.C[1], x - self.C[0]), np.arctan2(self.C[1] - y, self.C[0] - x))
        if self.plan == "charge":
            tgt = np.where(self.side, np.pi if b < 9 else 0, 0)
        an = np.where(mv, np.arctan2(dy, dx), tgt) + .05 * np.sin(b * 9 + self.ph)
        dead = self.fall < b
        for i in np.argsort(~dead, kind="stable"):
            if -60 < X[i] < W + 60 and -60 < Y[i] < H + 60:
                put(img, self.HR["l" if self.side[i] else "w", self.v[i]], X[i], Y[i], .69 * k * (.9 if dead[i] else 1), .42 if dead[i] else 1, an[i] + (1.2 if dead[i] else 0))
        if b > (9.2 if self.plan != "charge" else 2.5) and self.plan != "charge" or self.plan == "charge" and 2 < b < 6:
            a1, a2 = [], []
            for i in np.nonzero(~self.side & (~mv | (self.plan == "charge")))[0]:
                c = (b * 1.1 + self.ph[i]) % 1.6
                if c < .5:
                    L = 210 * c / .5
                    cs, sn = np.cos(tgt[i]), np.sin(tgt[i])
                    a1.append((fx(x[i] + cs * L), fy(y[i] + sn * L)))
                    a2.append((fx(x[i] + cs * (L + 20)), fy(y[i] + sn * (L + 20))))
            if a1:
                cv2.polylines(img, list(ipts(np.stack([np.array(a1), np.array(a2)], 1))), False, (214, 237, 245), 2, cv2.LINE_AA, 4)
        soft(img, dust, (112, 160, 188), .6)
        self._arrows(img, b, fx, fy)
        # метки сторон
        for s in "lw":
            i = self.lead[s]
            gx, gy = float(np.mean(X[i])), float(np.mean(Y[i]))
            if s == "l":
                gy += 205 * (1 - float(ss(b, 7, 9))) - 20 * float(ss(b, 7, 9)) if self.plan != "charge" else 0
            else:
                gy -= 200 if self.plan != "charge" else 0
            gx = min(max(gx, 200), W - 200)
            put(img, self.med[s], gx, gy, .62 * pop(t, .5))
            put(img, self.nam[s], gx, gy + 104, .92 * pop(t, .8))
        self._insets(img, t, X, Y)
        if self.title is not None:
            put(img, self.title, W - self.title.shape[1] / 2 - 30, 78, pop(t, .3))
        put(img, self.note, W - self.note.shape[1] / 2 - 20, 152, 1, .85 * float(ss(t, .8, 1.4)))
        return img

    def _arrows(self, img, b, fx, fy):
        if self.plan == "charge":
            al, sets, n = show(b, 1.2, 5.2, .5), [[(560, 300), (760, 290), (960, 300)], [(560, 700), (760, 710), (960, 700)]], (1.2, 3.6)
        else:
            al, n = show(b, 7.4, 11.2, .5), (7.4, 9.4)
            sets = [[(1790, 500 + g * 370), (1480, 500 + g * 425), (1080, 500 + g * 360), (830, 500 + g * 130)] for g in (-1, 1)]
        if al <= 0:
            return
        z = np.zeros((H, W), np.uint8)
        for q in sets:
            q = spline(q, 20)
            q = q[:int(3 + (len(q) - 3) * float(ss(b, *n)))]
            q = np.stack([fx(q[:, 0]), fy(q[:, 1])], 1)
            d = q[-1] - q[-3]
            d /= np.hypot(*d) + 1e-6
            no = np.array([-d[1], d[0]])
            cv2.polylines(z, [ipts(q)], False, 255, 24, cv2.LINE_AA, 4)
            cv2.fillPoly(z, [ipts(np.array([q[-1] + d * 56, q[-1] + no * 36, q[-1] - no * 36]))], 255, cv2.LINE_AA, 4)
        soft(img, cv2.resize(z, (W // 8, H // 8), interpolation=cv2.INTER_AREA).astype(np.float32) / 255, (4, 5, 8), .5 * al)
        mix(img, flat((20, 33, 204)), z.astype(np.float32) * (.86 * al / 255))

    def _insets(self, img, t, X, Y):
        d = self.dur
        span = [(.12, .42), (.72, .97)] if len(self.ins) > 1 else [(.12, .5)] if self.plan == "feint" else [(.6, .97)]
        for j, s in enumerate(self.ins):
            t0, t1 = span[j][0] * d, span[j][1] * d
            a = show(t, t0, t1, .4)
            if a <= 0:
                continue
            i = self.lead["w" if j == 0 and self.plan == "feint" else "l"]
            tx, ty = float(np.mean(X[i])) - 160, float(np.mean(Y[i])) - (0 if j == 0 and self.plan == "feint" else 70)
            e = float(ss(t, t0 + .2, t0 + .8))
            s0 = np.array([584., 296.])
            s1 = s0 + (np.array([tx, ty]) - s0) * e
            L = img.copy()
            q = [ipts(np.array([s0, s1]))]
            cv2.polylines(L, q, False, (8, 10, 12), 12, cv2.LINE_AA, 4)
            cv2.polylines(L, q, False, (220, 240, 248), 6, cv2.LINE_AA, 4)
            cv2.circle(L, tuple(int(v * 16) for v in s1), 13 * 16, (220, 240, 248), -1, cv2.LINE_AA, 4)
            img[:] = cv2.addWeighted(img, 1 - a, L, a, 0)
            put(img, s, 322, 236, .86 + .05 * (t - t0) / (t1 - t0), a)

    def sounds(self):
        T = lambda b: (b - self.b0) / (15 - self.b0) * self.dur  # noqa: E731
        o = [("boom", .2, .34), ("whoosh", max(0, T(7 if self.plan != "charge" else 1.2)), .22), ("boom", max(.4, T(9.2 if self.plan != "charge" else 5.6)), .36)]
        r = np.random.default_rng(3)
        o += [("hoof", t, .16 * r.uniform(.4, 1) * float(np.interp(t / self.dur, [0, .08, .75, 1], [.3, 1, 1, .3]))) for t in r.uniform(0, self.dur - .1, int(34 * self.dur))]
        a, b = (9.4, 14.8) if self.plan != "charge" else (2, 7)
        return o + [("arrow", t, r.uniform(.05, .12)) for t in r.uniform(max(.1, T(a)), T(b), 26)]


# ---------- звук и запись ----------
def sound(events, dur, path):
    SR, r = 48000, np.random.default_rng(5)
    N = int(dur * SR)
    x = np.zeros((N, 2), np.float32)

    def band(n, lo, hi):
        F = np.fft.rfft(r.normal(0, 1, n))
        f = np.fft.rfftfreq(n, 1 / SR)
        return np.fft.irfft(F / (1 + (f / hi) ** 6) * (1 - 1 / (1 + (f / lo) ** 6)), n).astype(np.float32)
    t = lambda d: np.arange(int(d * SR)) / SR  # noqa: E731
    a = t(2.2)
    bank = {"boom": [np.sin(2 * np.pi * (46 * a + 1.6 * (1 - np.exp(-a * 28)))) * np.exp(-a * 3)],
            "whoosh": [band(int(1.9 * SR), 150, 1500) * np.sin(np.pi * t(1.9) / 1.9) ** 2], "tick": [np.sin(2 * np.pi * 170 * t(.18)) * np.exp(-t(.18) * 34)],
            "paper": [band(int(1.4 * SR), 900, 5200) * np.sin(np.pi * t(1.4) / 1.4) * (.45 + .55 * np.abs(np.sin(t(1.4) * 31 + 3 * np.sin(t(1.4) * 7))))],
            "hoof": [band(int(.07 * SR), 90, 900) * np.exp(-t(.07) * 60) * 2.4 for _ in range(6)],
            "arrow": [band(int(.22 * SR), 1800, 6000) * np.sin(np.pi * t(.22) / .22) ** 2 for _ in range(4)]}
    for kind, t0, v in events:
        s = bank[kind][int(r.integers(len(bank[kind])))] * v
        i, p = int(max(0, t0) * SR), 0 if kind in ("boom", "whoosh", "paper") else r.uniform(-.7, .7)
        s = s[:max(0, N - i)]
        x[i:i + len(s), 0] += s * (1 - max(0, p))
        x[i:i + len(s), 1] += s * (1 + min(0, p))
    e = min(N, int(.3 * SR))
    x[N - e:] *= np.linspace(1, 0, e, dtype=np.float32)[:, None]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.tanh(x * 2.2) * 32000).astype("<i2").tobytes())


def scene(job):
    sp = job["spec"]
    if sp["kind"] in ("map", "battle"):
        make = Battle if sp["kind"] == "battle" else MapScene
    else:
        from .cards_draw import KINDS
        make = KINDS[sp["kind"]]
    return make(sp, job["dur"], job["lang"], Path(job["images"]))


def main(job_path, out):
    job = json.loads(Path(job_path).read_text("utf-8"))
    sc, dur = scene(job), job["dur"]
    if job.get("frames"):       # проверочные кадры
        for t in job["frames"]:
            cv2.imencode(".jpg", sc.frame(t))[1].tofile(f"{out}_{t:05.1f}.jpg")
        return
    wav = Path(out).with_suffix(".wav")
    sound(sc.sounds(), dur, wav)
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", str(wav),
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", str(out)], stdin=subprocess.PIPE)
    try:
        for f in range(int(round(dur * FPS))):
            p.stdin.write(sc.frame(f / FPS).tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
        wav.unlink(missing_ok=True)
    if code:
        raise SystemExit("ffmpeg не записал карту")
