"""Рисование живого кадра (только в отдельном процессе, см. motion.py)."""
import json
import subprocess
import wave
from pathlib import Path

import cv2
import numpy as np

from .motion import FPS, H, MODEL, W

SR = 48000


def depth_of(bgr):
    """0 — далеко, 1 — у самой камеры."""
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 2
    o.enable_cpu_mem_arena = o.enable_mem_pattern = False      # на сервере 4 ГБ на всех: память сразу возвращаем
    s = ort.InferenceSession(str(MODEL), o, providers=["CPUExecutionProvider"])
    x = cv2.resize(bgr, (924, 518), interpolation=cv2.INTER_AREA)[..., ::-1] / 255.
    x = ((x - [.485, .456, .406]) / [.229, .224, .225]).transpose(2, 0, 1)[None].astype(np.float32)
    d = s.run(None, {s.get_inputs()[0].name: x})[0][0]
    lo, hi = np.percentile(d, (1, 99.5))
    return np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)


def smooth(x, a, b):
    x = np.clip((x - a) / (b - a), 0, 1)
    return x * x * (3 - 2 * x)


def noise(w, h, cell, rng):
    """Бесшовный по горизонтали мягкий шум 0..1."""
    g = rng.random((h // cell + 3, w // cell + 1), np.float32)
    g = np.hstack([g, g[:, :1]])
    n = cv2.resize(g, (w + cell, h + 2 * cell), interpolation=cv2.INTER_CUBIC)[cell:cell + h, :w]
    return cv2.GaussianBlur(n, (0, 0), cell * .25)


class Scene:
    def __init__(self, bgr, dur, move, fx, depth=None):
        k = max(W / bgr.shape[1], H / bgr.shape[0])
        im = cv2.resize(bgr, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        y0, x0 = (im.shape[0] - H) // 2, (im.shape[1] - W) // 2
        self.im = np.ascontiguousarray(im[y0:y0 + H, x0:x0 + W])
        self.dur, self.move, self.fx = dur, move, fx
        self.rng = rng = np.random.default_rng(int(self.im[::97, ::89].sum()) % 2 ** 31)
        d = depth_of(self.im) if depth is None else depth
        d = cv2.resize(d, (W, H), interpolation=cv2.INTER_LINEAR)
        self.raw = d                                                                    # для заслонения снега и тумана
        near = cv2.dilate(d, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))    # край героя едет вместе с ним, тянется фон
        self.d = cv2.GaussianBlur(near, (0, 0), 5)
        self.mid = float(np.median(self.d[H // 4:]))
        self.X, self.Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
        c = np.s_[:H // 2, :W // 2]                                  # центры пикселей уменьшенного вдвое поля
        self.xq, self.yq = self.X[c] * 2 + .5 - W / 2, self.Y[c] * 2 + .5 - H * .52
        self.dq = cv2.resize(self.d, (W // 2, H // 2), interpolation=cv2.INTER_AREA) - self.mid
        self.xq, self.yq, self.dq = (np.ascontiguousarray(a, np.float32) for a in (self.xq, self.yq, self.dq))
        self.xd, self.yd = self.xq * self.dq, self.yq * self.dq
        self.flows = [f for f in (self._sky(), self._fire()) if f]
        self.parts = self._particles()
        self.fog = None
        if {"mist", "dust"} & set(fx):
            self.fog = noise(W, H, 210, rng)[::4, ::4].copy()
            self.veil = cv2.resize(np.clip(1 - self.raw * 1.9, 0, 1) * smooth(self.Y, H * .25, H * .62) * (.34 if "mist" in fx else .24), (W // 4, H // 4),
                                   interpolation=cv2.INTER_AREA).astype(np.float32)
            self.airy = np.empty_like(self.im)
            self.airy[:] = self._air()

    # --- текущие области: небо и огонь
    def _sky(self):
        if "indoor" in self.fx:
            return None
        far = (self.raw < .02).astype(np.uint8)
        if far[:30].mean() < .4:
            return None
        n, lab = cv2.connectedComponents(cv2.resize(far, (W // 4, H // 4), interpolation=cv2.INTER_NEAREST))
        top = np.bincount(lab[:6].ravel(), minlength=n)
        top[0] = 0
        m = cv2.resize((lab == top.argmax()).astype(np.uint8), (W, H), interpolation=cv2.INTER_NEAREST)
        rows = np.where(m.mean(1) > .12)[0]
        bottom = int(rows.max()) if len(rows) else 0
        if bottom < H * .15:
            return None
        m = cv2.erode(m, np.ones((25, 25), np.uint8)).astype(np.float32)
        m *= smooth(bottom - self.Y, H * .08, H * .24)                    # горы у горизонта стоят на месте
        m = cv2.GaussianBlur(m, (0, 0), 14)
        persp = np.clip(1.25 - self.Y / max(bottom, 1), .25, 1.25)
        return self._flow(m, m * persp * (13 if self.move != "right" else -13), None, 5.)

    def _fire(self):
        if "fire" not in self.fx:
            return None
        hsv = cv2.cvtColor(self.im, cv2.COLOR_BGR2HSV)
        hot = ((hsv[..., 0] >= 4) & (hsv[..., 0] <= 34) & (hsv[..., 2] > 205) & (hsv[..., 1] > 70) & (self.raw > .06)).astype(np.uint8)
        hot = cv2.morphologyEx(hot, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(hot, np.ones((15, 15), np.uint8)))
        core = np.bincount(lab.ravel(), ((hsv[..., 2] > 249) & (hot > 0)).ravel(), n) / np.maximum(np.bincount(lab.ravel(), hot.ravel(), n), 1)
        most = max((st[i, 4] for i in range(1, n) if core[i] > .3), default=0)          # у пламени выбеленная середина, у кожи и ткани её нет
        big = [i for i in range(1, n) if core[i] > .3 and st[i, 4] > max(700, most * .06)]
        if not big or hot.mean() > .25:
            return None
        self.hot = [(int(st[i, 0] + st[i, 2] / 2), int(st[i, 1] + st[i, 3] * .4), int(max(st[i, 2], st[i, 3]))) for i in sorted(big, key=lambda i: -st[i, 4])[:4]]
        m = cv2.GaussianBlur(np.isin(lab, big).astype(np.float32), (0, 0), 7)
        side = (noise(W, H, 40, self.rng) - .5) * 40
        glow = np.zeros((H // 8, W // 8), np.float32)
        for x, y, r in self.hot:
            cv2.circle(glow, (x // 8, y // 8), max(3, r // 9), 1, -1)
        glow = cv2.resize(cv2.GaussianBlur(glow, (0, 0), 16), (W, H), interpolation=cv2.INTER_LINEAR)
        self.lit = (self.im * (glow / max(glow.max(), 1e-6))[..., None]).astype(np.uint8)
        return self._flow(m, m * side, m * 62, .95)

    def _flow(self, m, fx, fy, period):
        ys, xs = np.where(m > .02)
        if not len(ys):
            return None
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        s = np.s_[y0:y1, x0:x1]
        return {"s": s, "m": m[s].astype(np.float32), "n": (1 - m[s]).astype(np.float32), "fx": fx[s].astype(np.float32), "fy": None if fy is None else fy[s].astype(np.float32), "T": period,
                "X": (self.X[s] - x0).astype(np.float32), "Y": (self.Y[s] - y0).astype(np.float32)}

    def _apply_flow(self, img, f, t):
        """Две копии сдвига в противофазе: течёт бесконечно, а скачка не видно."""
        src, acc = self.im[f["s"]], None
        for k in (0, .5):
            u = (t / f["T"] + k) % 1
            w = 1 - abs(2 * u - 1)
            mx = cv2.scaleAdd(f["fx"], float(.5 - u), f["X"])
            my = f["Y"] if f["fy"] is None else cv2.scaleAdd(f["fy"], float(u - .5), f["Y"])
            r = cv2.remap(src, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            acc = (r, w) if acc is None else cv2.addWeighted(acc[0], acc[1], r, w, 0)
        img[f["s"]] = cv2.blendLinear(acc, img[f["s"]], f["m"], f["n"])

    # --- частицы
    def _particles(self):
        r, out = self.rng, []
        def add(n, kind, z, size, vx, vy, col, a):
            out.append({"kind": kind, "x": r.random(n) * (W + 200) - 100, "y": r.random(n) * (H + 100) - 50, "z": r.uniform(*z, n), "s": r.uniform(*size, n),
                        "vx": r.uniform(*vx, n), "vy": r.uniform(*vy, n), "p": r.uniform(0, 6.3, n), "c": col, "a": a})
        if "snow" in self.fx:
            add(520, "dot", (.03, .5), (1.2, 2.6), (30, 110), (70, 150), (250, 246, 242), .75)
            add(60, "dot", (.6, 1.3), (4, 9), (90, 230), (170, 330), (250, 246, 242), .4)
        if "rain" in self.fx:
            add(420, "rain", (.05, 1.2), (14, 34), (-160, -120), (1300, 1900), (215, 210, 205), .3)
        if "dust" in self.fx or not out:                       # лёгкая пыль в воздухе есть почти всегда
            many = "dust" in self.fx
            add(130 if many else 46, "dot", (.1, 1.2), (1.2, 3.4), (10, 60 if many else 26), (-14, 10), (150, 200, 235), .42 if many else .26)
        return out

    def _draw(self, p, t):
        lay = np.zeros((H // 2, W // 2), np.uint8)
        x = (p["x"] + p["vx"] * t + 14 * np.sin(t * 1.1 + p["p"]) * (p["kind"] == "dot") + 100) % (W + 200) - 100
        y = (p["y"] + p["vy"] * t + 50) % (H + 100) - 50
        ix, iy = np.clip(x, 0, W - 1).astype(int), np.clip(y, 0, H - 1).astype(int)
        seen = p["z"] > self.raw[iy, ix] * .92                  # за героем не видно
        for i in np.where(seen)[0]:
            c = int(255 * (.55 + .45 * np.sin(p["p"][i] + t * 1.7)))
            a = (int(x[i] * 8), int(y[i] * 8))
            if p["kind"] == "rain":
                b = (int((x[i] + p["vx"][i] * .016) * 8), int((y[i] + p["s"][i]) * 8))
                cv2.line(lay, a, b, 200, 1, cv2.LINE_AA, 4)
            else:
                cv2.circle(lay, a, max(6, int(p["s"][i] * 8)), c, -1, cv2.LINE_AA, 4)
        self._add(cv2.GaussianBlur(lay, (0, 0), .8), p["c"], p["a"])

    def _add(self, lay, col, a):
        """Копит частицы в одном полупрозрачном слое (половинный размер), чтобы накладывать его на кадр один раз."""
        m = cv2.merge([lay] * 3)
        rest = cv2.subtract((255,) * 4, m) if a >= 1 else cv2.convertScaleAbs(m, alpha=-a, beta=255)
        ink = cv2.multiply(m, tuple(c * a / 255 for c in col) + (0,))
        self.keep = rest if self.keep is None else cv2.multiply(self.keep, rest, scale=1 / 255)
        self.ink = ink if self.ink is None else cv2.add(cv2.multiply(self.ink, rest, scale=1 / 255), ink)

    def _lay(self, img):
        if self.keep is None:
            return img
        keep, ink = (cv2.resize(x, (W, H), interpolation=cv2.INTER_LINEAR) for x in (self.keep, self.ink))
        return cv2.add(cv2.multiply(img, keep, scale=1 / 255), ink)

    def _sparks(self, t):
        lay = np.zeros((H // 2, W // 2), np.uint8)
        r = np.random.default_rng(5)
        for x0, y0, size in self.hot:
            for _ in range(min(46, 10 + size // 14)):
                life, ph, vx, vy = r.uniform(1.2, 2.8), r.random(), r.uniform(-28, 44), r.uniform(120, 300)
                u = (t / life + ph) % 1
                x = x0 + r.uniform(-.35, .35) * size + vx * u * life + 13 * np.sin(u * 9 + ph * 6)
                y = y0 - vy * u * life
                cv2.circle(lay, (int(x * 8), int(y * 8)), int(r.uniform(6, 15)), int(255 * min(1, 6 * u) * (1 - u) ** .8), -1, cv2.LINE_AA, 4)
        self._add(cv2.max(lay, cv2.GaussianBlur(lay, (0, 0), 2)), (70, 165, 255), .95)

    # --- камера
    def _camera(self, img, t):
        u = t / self.dur
        e = u + .12 * np.sin(2 * np.pi * u) / (2 * np.pi) - .5       # от -0.5 до 0.5, ровно и без рывков
        amp = min(1.35, .55 + self.dur * .1)
        px, py, z0, z1 = 0., 0., 1.075, 0.
        if self.move in ("left", "right"):
            px = 46 * amp * e * (1 if self.move == "left" else -1)
            z0 += .015 * (e + .5)
        elif self.move == "rise":
            py, z0 = 30 * amp * e, 1.085
            z1 = .02 * e
        else:
            s = 1 if self.move == "push" else -1
            z0, z1 = 1.085 + .055 * amp * s * e, .06 * amp * s * e    # ближнее растёт быстрее дальнего
            px = 9 * e
        px += 2.2 * np.sin(t * .9)                                    # едва заметное дыхание камеры
        py += 1.6 * np.sin(t * .7 + 1)
        # координата источника = центр + (точка − центр) / масштаб − сдвиг·глубина; считаем на четверти пикселей, поле гладкое
        mx = cv2.addWeighted(self.xq, 1 / z0, self.xd, -z1, W / 2 - px * .25)
        my = cv2.addWeighted(self.yq, 1 / z0, self.yd, -z1, H * .52 - py * .25)
        mx, my = (cv2.resize(cv2.scaleAdd(self.dq, -float(p), m), (W, H), interpolation=cv2.INTER_LINEAR) for p, m in ((px, mx), (py, my)))
        return cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

    def frame(self, t):
        img, self.keep, self.ink = self.im.copy(), None, None
        for f in self.flows:
            self._apply_flow(img, f, t)
        if self.fog is not None:
            sh = t * 8.5 % (W // 4)
            a = int(sh)
            f = np.roll(self.fog, a, 1) * (1 - sh + a) + np.roll(self.fog, a + 1, 1) * (sh - a)
            m = cv2.resize((np.clip((f - .42) * 1.7, 0, 1) * self.veil).astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
            img = cv2.blendLinear(self.airy, img, m, (1 - m).astype(np.float32))
        if hasattr(self, "lit"):
            g = .22 + .10 * np.sin(t * 9.1) + .07 * np.sin(t * 15.7 + 1) + .05 * np.sin(t * 23.3 + 2)
            img = cv2.addWeighted(img, 1, self.lit, float(g), 0)
        for p in self.parts:
            self._draw(p, t)
        if hasattr(self, "lit"):
            self._sparks(t)
        return self._camera(self._lay(img), t)

    def _air(self):
        band = self.im[int(H * .35):int(H * .65)].reshape(-1, 3)
        return np.clip(np.percentile(band, 78, axis=0) * 1.06, 0, 235)

    # --- тихий фон под голос: ветер, огонь, дождь
    def sound(self, path):
        n, rng = int(self.dur * SR), np.random.default_rng(11)
        t = np.arange(n) / SR
        spec = np.fft.rfft(rng.normal(0, 1, n))
        f = np.fft.rfftfreq(n, 1 / SR)
        band = lambda a, b: np.fft.irfft(spec * np.exp(-((np.log(np.maximum(f, 1)) - np.log((a * b) ** .5)) / np.log(b / a) * 2) ** 2), n)  # noqa: E731
        unit = lambda x: x / (np.abs(x).max() + 1e-9)  # noqa: E731
        x = unit(band(120, 900)) * (.6 + .4 * np.sin(t * .8 + 1) * np.sin(t * .31)) * (.08 if "indoor" in self.fx else .34)
        if "rain" in self.fx:
            x += unit(band(1200, 9000)) * .4
        if "fire" in self.fx:
            x += unit(band(60, 400)) * .16
            for s in rng.uniform(0, max(self.dur - .1, .1), int(self.dur * 9)):
                i, m = int(s * SR), int(rng.uniform(.004, .02) * SR)
                k = min(m, n - i)
                x[i:i + k] += (rng.normal(0, 1, m) * np.exp(-np.arange(m) / m * 5) * rng.uniform(.08, .5))[:k]
        x = np.clip(x * np.minimum(1, np.minimum(t, self.dur - t) / .2), -1, 1)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((x * 28000).astype("<i2").tobytes())


def main(job_path, out):
    job = json.loads(Path(job_path).read_text("utf-8"))
    cv2.setNumThreads(2)          # больше потоков почти не ускоряют, а соседям мешают
    im = cv2.imdecode(np.fromfile(job["image"], np.uint8), cv2.IMREAD_COLOR)
    if im is None:
        raise SystemExit("картинка не читается")
    sc, wav = Scene(im, job["dur"], job["move"], job["fx"]), Path(out).with_suffix(".wav")
    sc.sound(wav)
    p = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", str(wav),
                          "-c:v", "libx264", "-preset", "veryfast", "-threads", "2", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest", str(out)], stdin=subprocess.PIPE)
    try:
        for i in range(int(round(job["dur"] * FPS))):
            p.stdin.write(sc.frame(i / FPS).tobytes())
    finally:
        p.stdin.close()
        code = p.wait()
        wav.unlink(missing_ok=True)
    if code:
        raise SystemExit("ffmpeg не записал живой кадр")
