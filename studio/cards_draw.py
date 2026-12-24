"""Свиток, цитата с портретом и заставка главы. Рисует тем же набором, что и карты (maps_draw)."""
import cv2
import numpy as np
from PIL import Image, ImageDraw

from .maps import H, W
from .maps_draw import arr, font, half, mix, paper, pop, put, ribbon, shadowed, show, small_note, ss

GOLD, CREAM, INK, RED = (222, 178, 92), (247, 236, 212), (52, 32, 20), (128, 26, 18)
ROMAN = ("", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV")


def wipe(img, sp, x, y, u, soft=90, a=1.):
    """Строка проявляется слева направо; x, y — левый верхний угол, u — от 0 до 1."""
    h, w = sp.shape[:2]
    if u <= 0:
        return
    u = float(u)
    m = np.clip((u * (w + soft) - np.arange(w, dtype=np.float32)) / soft, 0, 1) * (a / 255)
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return
    q = sp[y0 - y:y1 - y, x0 - x:x1 - x]
    al = q[..., 3].astype(np.float32) * m[None, x0 - x:x1 - x]
    mix(img[y0:y1, x0:x1], cv2.cvtColor(q, cv2.COLOR_BGRA2BGR), al)


def text(s, kind, size, fill, track=0, dark=True):
    f = font(kind, size)
    w = int(f.getlength(s) + track * len(s)) + 40
    im = Image.new("RGBA", (w, int(size * 1.6)), (12, 9, 6, 0) if dark else (*fill, 0))
    d = ImageDraw.Draw(im)
    st = {"stroke_width": 2, "stroke_fill": (12, 9, 6, 220)} if dark else {}
    if not track:
        d.text((20, size * .8), s, font=f, fill=(*fill, 255), anchor="lm", **st)
    x = 20.
    for c in s if track else "":
        d.text((x, size * .8), c, font=f, fill=(*fill, 255), anchor="lm", **st)
        x += f.getlength(c) + track
    return arr(im)


def wrap(s, f, width):
    out = [""]
    for w in s.split():
        if out[-1] and f.getlength(out[-1] + " " + w) > width:
            out.append(w)
        else:
            out[-1] = (out[-1] + " " + w).strip()
    return out


def picture(imgdir, key):
    p = imgdir / f"{key}.png" if key else None
    return Image.open(p).convert("RGB") if p and p.exists() else None


class Back:
    """Размытый тёмный кадр сцены с медленным наездом."""
    def __init__(self, im, dark):
        bw, bh = 2112, 1188
        if im:
            k = max(bw / im.width, bh / im.height)
            im = im.resize((int(im.width * k) + 1, int(im.height * k) + 1), Image.BICUBIC).crop((0, 0, bw, bh))
            a = cv2.GaussianBlur(np.asarray(im)[..., ::-1], (0, 0), 16).astype(np.float32) * dark
        else:
            a = np.full((bh, bw, 3), (22, 32, 46), np.float32)
        yy, xx = np.mgrid[:bh, :bw].astype(np.float32)
        r = ((xx / bw - .5) ** 2 + (yy / bh - .5) ** 2)[..., None]
        self.a = np.clip(a * (1 - 1.1 * r) + np.random.default_rng(2).normal(0, 1.2, (bh, bw, 1)), 0, 255).astype(np.uint8)

    def at(self, u):
        k = .94 + .06 * u
        M = np.array([[k, 0, W / 2 - 1056 * k], [0, k, H / 2 - 594 * k]])
        return cv2.warpAffine(self.a, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def portrait(im, por, w=520, h=680):
    """Портрет из кадра в золотой раме."""
    r = por[3] * im.width * 1.25
    ch = min(im.height, 2 * r * h / w)
    cw = ch * w / h
    x = min(max(por[1] * im.width - cw / 2, 0), im.width - cw)
    y = min(max(por[2] * im.height - ch * .42, 0), im.height - ch)
    s = im.crop((int(x), int(y), int(x + cw), int(y + ch))).resize((w * 2, h * 2), Image.LANCZOS)
    o = Image.new("RGBA", (w * 2 + 72, h * 2 + 72), (58, 34, 16, 255))
    d = ImageDraw.Draw(o)
    for q, c in ((6, GOLD), (14, (120, 82, 34)), (24, (74, 44, 20)), (30, GOLD)):
        d.rectangle((q, q, o.width - 1 - q, o.height - 1 - q), fill=(*c, 255))
    o.paste(s, (36, 36))
    return half(shadowed(o, 30, 22, .8))


class Quote:
    def __init__(self, sp, dur, lang, imgdir):
        self.dur, por = dur, sp.get("portrait")
        im = picture(imgdir, por[0]) if por else None
        self.back = Back(im or picture(imgdir, sp.get("image")), .34)
        self.por = portrait(im, por) if im else None
        self.x, width = (840, 940) if self.por is not None else (330, 1260)
        s = sp["text"]
        for size in (70, 64, 58, 52, 46, 40):
            lines = wrap(s, font("i", size), width)
            if len(lines) * size * 1.32 <= 500:
                break
        self.step = int(size * 1.32)
        self.lines = [text(x, "i", size, CREAM) for x in lines]
        self.y = int(430 - (len(lines) * self.step + 130) / 2)
        n = np.cumsum([0] + [len(x) for x in lines]) / sum(map(len, lines))
        a, b = min(.9, dur * .15), max(1.6, dur * .62)
        self.t = [(a + (b - a) * n[i], a + (b - a) * n[i + 1]) for i in range(len(lines))]
        self.author, self.src, self.ta = ribbon(sp["author"], 34), small_note(sp["source"]), max(.6, dur * .3)
        self.mark = text("“", "b", 230, GOLD)

    def frame(self, t):
        img = self.back.at(t / self.dur)
        e = float(ss(t, 0, .9))
        if self.por is not None:
            put(img, self.por, 470 - 60 * (1 - e), 455, .97 + .03 * t / self.dur, e)
        put(img, self.mark, self.x - 4, self.y - 26, 1, .75 * e)
        for i, s in enumerate(self.lines):
            a, b = self.t[i]
            wipe(img, s, self.x, self.y + 40 + i * self.step, (t - a) / (b - a))
        y = self.y + 40 + len(self.lines) * self.step + 78
        put(img, self.author, self.x + self.author.shape[1] / 2 - 20, y, pop(t, self.ta))
        put(img, self.src, self.x + self.src.shape[1] / 2 + 4, y + 66, 1, .9 * float(ss(t, self.ta + .3, self.ta + .9)))
        return img

    def sounds(self):
        return [("whoosh", 0, .12), ("boom", .15, .22), ("tick", self.ta, .12)]


class Scroll:
    X, Y, SW, SH = 960, 452, 1240, 720

    def __init__(self, sp, dur, lang, imgdir):
        self.dur, w, h = dur, self.SW, self.SH
        self.back = Back(picture(imgdir, sp.get("image")), .42)
        sheet = paper(w, h, 9, folds=False)
        a = np.asarray(sheet).copy()
        a[..., 3] = 255
        self.sheet = np.ascontiguousarray(a[..., [2, 1, 0]])
        self.items = []
        rows, n = sp["lines"], len(sp["lines"])
        y0 = 60
        if sp["title"]:
            size = next(s for s in (60, 54, 48, 42, 36, 30) if font("b", s).getlength(sp["title"]) < w - 160 or s == 30)
            self.items.append((text(sp["title"], "b", size, RED, dark=False), None, y0))
            y0 += 120
        step = min(104, (h - y0 - 50) // max(1, n))
        two = [r.split("|", 1) for r in rows]
        left = max((font("b", 46).getlength(r[0].strip()) for r in two if len(r) == 2), default=0)
        size = next(s for s in (46, 42, 38, 34, 30, 26, 22) if s == 22 or s <= step * .62 and all(
            font("i", s).getlength(r[-1].strip()) < w - 200 - (left + 50 if len(r) == 2 else 0) for r in two))
        off = y0 + max(0, (h - 50 - y0 - n * step) // 2)
        for i, r in enumerate(two):
            y = off + i * step
            if len(r) == 2:
                self.items.append((text(r[0].strip(), "b", min(46, size + 6), RED, dark=False), 100, y))
                self.items.append((text(r[1].strip(), "i", size, INK, dark=False), int(100 + left + 50), y + 4))
            else:
                self.items.append((text(r[0].strip(), "i", size, INK, dark=False), None, y))
        a, b = 1.1, max(2., dur * .72)
        ys = sorted({it[2] // 12 for it in self.items})
        self.t = [a + (b - a) * ys.index(it[2] // 12) / max(1, len(ys)) for it in self.items]
        self.rod = self._rod(w + 150)

    @staticmethod
    def _rod(w):
        """Деревянный валик с навитым краем свитка."""
        h = 74
        y = np.linspace(-1, 1, h)[:, None]
        o = np.zeros((h, w, 4), np.float32)
        x = np.arange(w)
        for (a, b, r), c in (((0, w, .42), (70, 40, 20)), ((8, 34, .8), (190, 140, 62)), ((w - 34, w - 8, .8), (190, 140, 62)), ((62, w - 62, 1.), (232, 206, 156))):
            m = ((x >= a) & (x < b))[None] & (np.abs(y) < r)
            s = np.sqrt(np.clip(1 - (y / r) ** 2, 0, 1)) * (.62 + .38 * (-y / r * .5 + .5))
            o = np.where(m[..., None], np.concatenate([np.repeat(s[..., None] * c, w, 1).reshape(h, w, 3), np.full((h, w, 1), 255.)], 2), o)
        return half(shadowed(Image.fromarray(np.clip(o, 0, 255).astype(np.uint8)).resize((w * 2, h * 2), Image.BICUBIC), 20, 16, .7))

    def frame(self, t):
        img = self.back.at(t / self.dur)
        a = float(ss(t, 0, .35))
        hh = int(6 + (self.SH / 2 - 6) * float(ss(t, .15, 1.35)))
        sheet = self.sheet.copy()
        for (s, x, y), t0 in zip(self.items, self.t):
            x = (self.SW - s.shape[1]) // 2 if x is None else x
            u = float((t - t0) / .8)
            if u > 0:
                h, w = s.shape[:2]
                w = min(w, self.SW - x)
                m = np.clip((u * (w + 90) - np.arange(w, dtype=np.float32)) / 90, 0, 1) / 255
                mix(sheet[y:y + h, x:x + w], cv2.cvtColor(s[:, :w], cv2.COLOR_BGRA2BGR), s[:, :w, 3].astype(np.float32) * m[None])
        c = self.SH // 2
        x0, y0 = self.X - self.SW // 2, self.Y - hh
        roi = img[y0:y0 + 2 * hh, x0:x0 + self.SW]
        cv2.addWeighted(roi, 1 - a, sheet[c - hh:c + hh], a, 0, roi)
        put(img, self.rod, self.X, self.Y - hh, 1, a)
        put(img, self.rod, self.X, self.Y + hh, 1, a)
        return img

    def sounds(self):
        return [("paper", .15, .2), ("boom", .1, .16)] + [("tick", t, .07) for t in sorted(set(self.t))]


class Chapter:
    def __init__(self, sp, dur, lang, imgdir):
        self.dur = dur
        self.back = Back(picture(imgdir, sp.get("image")), .30)
        n = sp.get("num") or 0
        no = ROMAN[n] if n < len(ROMAN) else str(n)
        self.top = text(f"{'ГЛАВА' if lang == 'ru' else 'CHAPTER'} {no}", "b", 38, GOLD, 12) if n else None
        s = sp["title"].upper()
        size = next(z for z in (104, 92, 80, 68, 56, 44, 34) if z == 34 or font("b", z).getlength(s) + 6 * len(s) < 1560)
        self.name = text(s, "b", size, CREAM, 6)

    def frame(self, t):
        u = t / self.dur
        img = self.back.at(u)
        a = show(t, .25, self.dur - .1, .7)
        put(img, self.name, W / 2, 545, .97 + .05 * u, a)
        if self.top is not None:
            put(img, self.top, W / 2, 415, 1, show(t, .1, self.dur - .1, .6))
        L = int(430 * float(ss(t, .1, 1.3)))
        if L > 12 and a > .01:
            ov = img[640:672].copy()
            for sg in (-1, 1):
                cv2.line(ov, (W // 2 + sg * 26, 16), (W // 2 + sg * (26 + L), 16), GOLD[::-1], 3, cv2.LINE_AA)
            cv2.fillPoly(ov, [np.array([[W // 2 - 13, 16], [W // 2, 3], [W // 2 + 13, 16], [W // 2, 29]], np.int32)], GOLD[::-1], cv2.LINE_AA)
            img[640:672] = cv2.addWeighted(img[640:672], 1 - a, ov, a, 0)
        return img

    def sounds(self):
        return [("boom", .1, .42), ("whoosh", 0, .16)]


KINDS = {"quote": Quote, "scroll": Scroll, "chapter": Chapter}
