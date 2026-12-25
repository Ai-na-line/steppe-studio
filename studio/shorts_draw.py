"""Рисует Shorts 1080×1920: вырезанный чёрно-белый герой на круге или живой кадр в рамке, слова встают под голос.
Запуск: python -m studio.shorts_draw задание.json выход.mp4"""
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from . import cover

W, H, FPS, SR = 1080, 1920, 30, 48000
CUTOUT = Path(os.getenv("CUTOUT_MODEL", "/opt/models/cutout.onnx"))    # ormbg, Apache 2.0
CREAM, RED, INK, GOLD = (240, 230, 208), (178, 30, 26), (20, 17, 15), (244, 190, 72)
# фон, обычные слова, главное слово, круг
THEMES = {"red": (RED, CREAM, CREAM, INK), "paper": (CREAM, INK, RED, RED), "night": (INK, CREAM, GOLD, RED)}
ORDER = ("red", "paper", "night", "paper")
X0, WIDE, TOP = 76, 860, 250                      # справа и снизу интерфейс YouTube, туда текст не ставим


def ease(t):
    return 1 - (1 - min(1., max(0., t))) ** 3


def back(t):
    t = min(1., max(0., t)) - 1
    return 1 + 2.4 * t ** 3 + 1.4 * t ** 2


def read(path: str) -> np.ndarray:
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise RuntimeError(f"не читается кадр {Path(path).name}")
    return im


def masks(paths: list[str]) -> dict:
    """Маски героев одной загрузкой модели. Нет модели — все кадры пойдут карточками."""
    if not CUTOUT.exists():
        return {}
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 2
    o.enable_cpu_mem_arena = o.enable_mem_pattern = False
    s = ort.InferenceSession(str(CUTOUT), o, providers=["CPUExecutionProvider"])
    out = {}
    for p in paths:
        x = cv2.resize(read(p), (1024, 1024), interpolation=cv2.INTER_AREA)[..., ::-1].astype(np.float32) / 255
        a = s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
        out[p] = (a - a.min()) / max(1e-6, float(a.max() - a.min()))
    return out


def good(a: np.ndarray) -> np.ndarray | None:
    """Оставляет крупные куски маски. None — вырезано ненадёжно, лучше показать кадр целиком."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx((a > .5).astype(np.uint8), cv2.MORPH_OPEN, np.ones((23, 23), np.uint8)))
    if n < 2:
        return None
    area = st[1:, 4]
    keep = np.isin(lab, 1 + np.flatnonzero(area >= area.max() * .55))
    keep = cv2.dilate(keep.astype(np.uint8), np.ones((33, 33), np.uint8)) > 0
    a = np.where(keep, a, 0)
    seen, soft = a > .12, (a > .12) & (a < .8)
    share = float((a > .5).mean())
    ys, xs = np.nonzero(a > .5)
    box = (ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1) / a.size
    if not .07 <= share <= .7 or soft.sum() > seen.sum() * .22 or (ys.max() - ys.min()) < 380 or share / box < .33:
        return None
    if (xs.max() - xs.min()) * 16 / 9 > (ys.max() - ys.min()) * 1.5 or len(np.unique(xs)) < (xs.max() - xs.min()) * .93:
        return None                                                 # группа слишком широкая или с дырой посередине
    if (a[2:8] > .5).mean() > .16:                                  # макушка срезана краем кадра
        return None
    return np.clip((a - .3) / .5, 0, 1)


def hero(path: str, a: np.ndarray, rim: bool) -> tuple[np.ndarray, int]:
    """Герой RGBA, чёрно-белый и контрастный, и край, к которому его прижать: -1 слева, 1 справа, 0 по центру."""
    im = read(path)
    a = cv2.resize(a.astype(np.float32), im.shape[1::-1], interpolation=cv2.INTER_CUBIC)
    ys, xs = np.nonzero(a > .4)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    left, right = x0 < im.shape[1] * .012, x1 > im.shape[1] * .988
    im, a = im[y0:y1, x0:x1], np.clip(a[y0:y1, x0:x1], 0, 1)
    g = cv2.createCLAHE(2.2, (6, 6)).apply(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)).astype(np.float32)
    lo, hi = np.percentile(g[a > .6], (2, 98))
    g = np.clip((g - lo) / max(1, hi - lo), 0, 1) ** .82 * 226 + 18
    k = min(1090 / g.shape[0], (1200 if left or right else 1040) / g.shape[1])
    if left and right:
        k = max(k, W / g.shape[1])
    size = (round(g.shape[1] * k), round(g.shape[0] * k))
    g, a = (cv2.resize(x, size, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA) for x in (g, a))
    a = np.clip(a, 0, 1)
    pad = 14
    side = 0 if left == right else -1 if left else 1
    box = (pad, 0, 0 if side < 0 else pad, 0 if side > 0 else pad)
    g, a = cv2.copyMakeBorder(g, *box, cv2.BORDER_REPLICATE), cv2.copyMakeBorder(a, *box, cv2.BORDER_CONSTANT, value=0)
    rgb = np.stack([g * .99, g * .965, g * .91], -1)                # чуть тёплая печать
    if rim:                                                         # бумажный край вырезки
        e = cv2.GaussianBlur(cv2.dilate(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (13, 13))), (0, 0), 1)
        rgb = rgb * a[..., None] + np.array(CREAM, np.float32) * (1 - a[..., None])
        a = np.maximum(a, e)
    return np.dstack([np.clip(rgb, 0, 255), a * 255]).astype(np.float32), side


def blend(dst: np.ndarray, src: np.ndarray, x: float, y: float, k: float = 1., alpha: float = 1.):
    """Кладёт RGBA на кадр с масштабом вокруг центра нижнего края."""
    if alpha <= .004:
        return
    if abs(k - 1) > 1e-4:
        h, w = src.shape[:2]
        nh, nw = max(1, round(h * k)), max(1, round(w * k))
        m = np.float32([[nw / w, 0, 0], [0, nh / h, 0]])
        src = cv2.warpAffine(src, m, (nw, nh), flags=cv2.INTER_LINEAR)
        x, y = x - (nw - w) / 2, y - (nh - h)
    x, y = round(x), round(y)
    h, w = src.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x0 >= x1 or y0 >= y1:
        return
    s = src[y0 - y:y1 - y, x0 - x:x1 - x]
    a = s[..., 3:] * (alpha / 255)
    d = dst[y0:y1, x0:x1]
    d += (s[..., :3] - d) * a


def sprite(text: str, font, color) -> tuple[np.ndarray, int]:
    pad = 24
    box = font.getbbox(text, anchor="ls")
    im = Image.new("RGBA", (box[2] - min(0, box[0]) + 2 * pad, box[3] - box[1] + 2 * pad), (*color, 0))
    ImageDraw.Draw(im).text((pad - min(0, box[0]), pad - box[1]), text, font=font, fill=(*color, 255), anchor="ls")
    return np.asarray(im, np.float32), pad - box[1]                 # второе — где базовая линия


def layout(words: list[str], big: list[int], theme: str) -> tuple[list, int]:
    """Слова экрана: [(картинка, x, y, главное ли)], и где кончился текст."""
    _, plain_c, big_c, _ = THEMES[theme]
    up = " ".join(words[big[0]:big[1]]).upper()
    face = next((n for n, _ in cover.STYLES["udar"]["fonts"] if cover._has(n, up)), "Montserrat")
    weight = {"Oswald": 700, "Montserrat": 900}.get(face, 0)
    for k in (1., .9, .8, .7, .6):
        small, rows, y = cover._open("Montserrat", 700, round(74 * k)), [], TOP
        runs = [(words[:big[0]], 0, False), (words[big[0]:big[1]], big[0], True), (words[big[1]:], big[1], False)]
        for run, i0, on in runs:
            if not run:
                continue
            if on:
                show = [w.upper().rstrip(",.:;") for w in run]
                f = cover._open(face, weight, 100)
                size = min(236 * k, 100 * WIDE / f.getlength(" ".join(show)))
                f = cover._open(face, weight, int(size))
                b = f.getbbox("H", anchor="ls")
                y += (b[3] - b[1]) + 30 * k
                x = X0
                for j, w in enumerate(show):
                    rows.append((i0 + j, w, f, big_c, x, y, True))
                    x += f.getlength(w + " ")
                y += 26 * k + (.12 * size if any(c in w for w in show for c in "ÇŞЩЦДҢҚҒ,") else 0)
            else:
                x, y = X0, y + 74 * k
                for j, w in enumerate(run):
                    if x > X0 and x + small.getlength(w) > X0 + WIDE:
                        x, y = X0, y + 88 * k
                    rows.append((i0 + j, w, small, plain_c, x, y, False))
                    x += small.getlength(w + " ")
                y += 22 * k
        if y <= TOP + 600 or k == .6:
            break
    out = [None] * len(words)
    for i, w, f, c, x, y0, on in rows:
        im, base = sprite(w, f, c)
        out[i] = (im, x - 24, y0 - base, on)
    return out, round(y)


class Clip:
    """Кадры карточки: из клипа по времени или один неподвижный."""
    def __init__(self, media: str, size: tuple, close: bool = False):
        self.size, self.cap, self.last, self.n, self.skip = size, None, None, -1, 0.
        self.close, self.spot = close, None                          # close — тот же кадр второй раз: крупная деталь
        if Path(media).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            self.last = self.fit(read(media))
        else:
            self.cap = cv2.VideoCapture(media)
            self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 24
            if close:                                                # и другой момент клипа
                self.skip = self.cap.get(cv2.CAP_PROP_FRAME_COUNT) / self.fps * .45

    def detail(self, im):
        """Самая подробная часть кадра, 55% по каждой стороне. Место выбираем один раз, чтобы план не прыгал."""
        h, w = im.shape[:2]
        ch, cw = round(h * .55), round(w * .55)
        if self.spot is None:
            g = cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
            e = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0)) + np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1))
            self.spot = max(((x, y) for x in (0, .5, 1) for y in (0, .5)),
                            key=lambda p: e[int(p[1] * 40):int(p[1] * 40) + 50, int(p[0] * 72):int(p[0] * 72) + 88].mean())
        x, y = round(self.spot[0] * (w - cw)), round(self.spot[1] * (h - ch))
        return im[y:y + ch, x:x + cw]

    def fit(self, im):
        w, h = self.size
        if self.close:
            im = self.detail(im)
        k = max(w / im.shape[1], h / im.shape[0])
        im = cv2.resize(im, (max(w, round(im.shape[1] * k)), max(h, round(im.shape[0] * k))), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        x, y = (im.shape[1] - w) // 2, (im.shape[0] - h) // 2
        return im[y:y + h, x:x + w, ::-1].astype(np.float32)

    def at(self, t: float) -> np.ndarray:
        if self.cap:
            t += self.skip
            while self.n < int(t * self.fps):
                ok, im = self.cap.read()
                if not ok:
                    if self.last is None:
                        raise RuntimeError("не читается клип")
                    break
                self.n += 1
                if self.n >= int(t * self.fps):
                    self.last = self.fit(im)
        return self.last


class Beat:
    def __init__(self, b: dict, i: int, last: bool, mask, full: str, brand: str):
        self.b, self.theme = b, "red" if last else ORDER[i % len(ORDER)]
        bg, plain, _, ring = THEMES[self.theme]
        self.words, end = layout(b["words"], b["big"], self.theme)
        rng = np.random.default_rng(i)
        grain = cv2.GaussianBlur(rng.normal(0, 1, (H // 2, W // 2)).astype(np.float32), (0, 0), .8)
        base = np.zeros((H, W, 3), np.float32) + np.array(bg, np.float32)
        base += cv2.resize(grain, (W, H))[..., None] * 5
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        base *= (1 - .2 * np.clip(np.hypot((xx - W / 2) / W, (yy - H * .55) / H) - .35, 0, 1))[..., None]
        tag, _ = sprite(brand, cover._open("Montserrat", 700, 27), plain)
        blend(base, tag, X0 - 24, 146, alpha=.75)
        im = Image.new("RGBA", (W, H))
        d, c = ImageDraw.Draw(im), (*plain, 150)
        for x, y in ((W - 116, 176), (X0 + 14, 1500 if self.theme != "paper" else 1640)):
            d.line((x - 13, y, x + 13, y), c, 3)
            d.line((x, y - 13, x, y + 13), c, 3)
        blend(base, np.asarray(im, np.float32), 0, 0)
        self.base, self.pill = base, None
        if last:
            f = cover._open("Montserrat", 700, 40)
            wide = round(f.getlength(full)) + 116
            im = Image.new("RGBA", (wide, 92))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((0, 0, wide - 1, 91), 46, fill=(*CREAM, 255))
            d.polygon([(34, 28), (34, 64), (64, 46)], fill=(*RED, 255))
            d.text((82, 46), full, font=f, fill=(*INK, 255), anchor="lm")
            self.pill, self.pill_y = np.asarray(im, np.float32), end + 24
            end += 120
        again = b.get("again", 0)
        cut = good(mask) if mask is not None and not again else None
        self.hero = self.card = None
        if cut is not None:
            self.hero, side = hero(b["image"], cut, self.theme != "paper")
            h, w = self.hero.shape[:2]
            self.x = 0 if side < 0 else W - w if side > 0 else (W - w) / 2
            self.y = max(H - h, end + 10)
            cx = min(max(self.x + w / 2, 400), W - 400)
            r = 430
            im = Image.new("RGBA", (2 * r + 4, 2 * r + 4))
            ImageDraw.Draw(im).ellipse((2, 2, 2 * r, 2 * r), fill=(*ring, 255))
            self.ring, self.cx, self.cy = np.asarray(im, np.float32), cx, max(end + r * .8, 1330)
        else:
            h = min(860, H - 240 - max(end + 60, 880))
            self.size = (936, max(560, h))
            self.card, self.cy0 = Clip(b["media"], self.size, close=bool(again)), max(end + 70, 890)
            w, h = self.size
            im = Image.new("RGBA", (w, h))
            ImageDraw.Draw(im).rectangle((0, 0, w, h), fill=(*(ring if self.theme != "night" else RED), 255))
            self.block = np.asarray(im, np.float32)

    def frame(self, t: float) -> np.ndarray:
        f, b = self.base.copy(), self.b
        if self.hero is not None:
            k = max(.02, back(t / .42))
            r = self.ring.shape[0]
            blend(f, self.ring, self.cx - r / 2, self.cy - r / 2 - r * (1 - k) / 2, k)
            e = ease((t - .04) / .4)
            blend(f, self.hero, self.x, self.y + 170 * (1 - e), 1 + .05 * t / b["dur"], min(1, e * 2.5))
        else:
            e, (w, h) = ease(t / .4), self.size
            x, y = (W - w) / 2 + 260 * (1 - e), self.cy0
            blend(f, self.block, x + 26, y + 30, alpha=min(1, e * 2))
            z = 1 + .06 * t / b["dur"]
            pic = self.card.at(t)
            m = np.float32([[z, 0, w * (1 - z) / 2], [0, z, h * (1 - z) / 2]])
            pic = cv2.warpAffine(pic, m, (w, h), flags=cv2.INTER_LINEAR)
            pic[:12] = pic[-12:] = CREAM
            pic[:, :12] = pic[:, -12:] = CREAM
            blend(f, np.dstack([pic, np.full((h, w), 255, np.float32)]), x, y, alpha=min(1, e * 2))
        for (im, x, y, on), at in zip(self.words, b["at"]):
            p = (t - at + .05) / (.2 if on else .16)
            if p > 0:
                e = ease(p)
                blend(f, im, x, y + (0 if on else 22 * (1 - e)), 1 + (.32 * (1 - e) if on else 0), min(1, p * 1.6))
        if self.pill is not None:
            e = ease((t - b["at"][-1] - .35) / .3)
            blend(f, self.pill, X0, self.pill_y + 30 * (1 - e), alpha=e)
        return np.clip(f, 0, 255).astype(np.uint8)


def push(old: np.ndarray, new: np.ndarray, p: float) -> np.ndarray:
    """Смена экрана: новый выталкивает старый вверх, на скорости картинка смазана."""
    p = min(1., p)
    y = round(H * ease(p))
    f = np.vstack([old[y:], new[:y]])
    blur = int(90 * (1 - p) ** 1.5)
    return cv2.blur(f, (1, blur)) if blur > 2 else f


def sounds(beats: list, total: float, out: Path):
    """Свист на смене экрана и низкий удар на главном слове: синтез, без чужих записей."""
    a, rng = np.zeros(int(total * SR) + SR, np.float32), np.random.default_rng(3)
    n = int(.34 * SR)
    t = np.arange(n) / SR
    x = rng.normal(0, 1, n).astype(np.float32)
    air = np.convolve(x, np.ones(9) / 9, "same") - np.convolve(x, np.ones(90) / 90, "same")
    whoosh = air * np.sin(np.pi * np.clip(t / .34, 0, 1)) ** 2 * .5
    k = np.arange(int(.5 * SR)) / SR
    hit = np.sin(2 * np.pi * (46 * k + 5.5 * (1 - np.exp(-k * 26)))) * np.exp(-k * 9) * .8
    for i, b in enumerate(beats):
        if i:
            s = max(0, int((b["start"] - .12) * SR))
            a[s:s + n] += whoosh
        s = max(0, int((b["start"] + b["at"][b["big"][0]] - .03) * SR))
        a[s:s + len(hit)] += hit * (1.15 if i == 0 else .8)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.tanh(a[:int(total * SR)]) * 30000).astype("<i2").tobytes())


def main(job: str, out: str):
    j = json.loads(Path(job).read_text("utf-8"))
    beats, total = j["beats"], j["beats"][-1]["start"] + j["beats"][-1]["dur"]
    cv2.setNumThreads(2)
    fx = Path(out).with_suffix(".fx.wav")
    sounds(beats, total, fx)
    cuts = masks(list(dict.fromkeys(b["image"] for b in beats if b.get("image"))))
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    for b in beats:
        cmd += ["-ss", str(b["cut"]), "-t", str(b["voice"]), "-i", b["sound"]]
    n = len(beats)
    cmd += ["-i", str(fx), "-i", j["music"]]
    fc = "".join(f"[{i + 1}:a]aresample=48000,aformat=channel_layouts=mono,afade=t=out:st={max(0, b['voice'] - .05):.3f}:d=0.05,"
                 f"adelay={round(b['start'] * 1000)}[v{i}];" for i, b in enumerate(beats))
    fc += "".join(f"[v{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0,apad,atrim=0:{total:.3f},asplit=2[vo][sc];"
    fc += (f"[{n + 2}:a]aresample=48000,volume=0.5,afade=t=out:st={total - 1.2:.2f}:d=1.2[m];"
           f"[m][sc]sidechaincompress=threshold=0.04:ratio=4:attack=30:release=350[duck];[{n + 1}:a]volume=0.32[fx];"
           "[vo][duck][fx]amix=inputs=3:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    cmd += ["-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-vf", "scale=out_color_matrix=bt709", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{total:.3f}", "-movflags", "+faststart", out]
    err = Path(out).with_suffix(".log")
    with open(err, "wb") as log:
        ff = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log)
        try:
            i, cur, old, f = -1, None, None, None
            for k in range(round(total * FPS)):
                t = k / FPS
                while i + 1 < n and t >= beats[i + 1]["start"] - 1e-6:
                    i, old = i + 1, f
                    cur = Beat(beats[i], i, i == n - 1, cuts.get(beats[i].get("image")), j["full"], j["brand"])
                dt = t - beats[i]["start"]
                f = cur.frame(dt)
                ff.stdin.write((push(old, f, (dt + 1 / FPS) / .2) if old is not None and dt < .17 else f).tobytes())
        except BrokenPipeError:
            pass
        finally:
            ff.stdin.close()
            code = ff.wait()
    text = err.read_text("utf-8", "replace")
    err.unlink()
    fx.unlink()
    if code:
        raise SystemExit(f"ffmpeg: {text[-500:]}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
