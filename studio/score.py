"""Своя музыка под голос: гул с обертонами, смычок, щипковые струны и барабаны. Всё считается здесь, без чужих записей.
Музыка идёт за сценами: calm — спокойно, tension — тревога, battle — бой, final — развязка. Пишется кусками, память не растёт с длиной ролика."""
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

SR, BLOCK, TAIL = 32000, 24, 18
SCALE = (0, 3, 5, 7, 10)                    # минорная пентатоника, как в степных напевах
ROOTS = (0, -2, 0, 3, -2, 0)                # каждая глава — свой лад, тон в полутонах от ре
WAR = re.compile(r"\b(wars?|army|armies|sieges?|besieg\w*|battles?|defeat\w*|conquer\w*|conquests?|attack\w*|kill\w*|slaughter\w*|destroy\w*|burn\w*|crime|fought|death|died|"
                 r"terror|invasions?|invad\w*|fell|fallen|revolt\w*|rebel\w*)\b", re.I)


def mood(sc: dict, last: bool) -> str:
    if (sc.get("map") or {}).get("kind") == "battle":
        return "battle"
    return "final" if last else "tension" if len(WAR.findall(sc.get("narration", ""))) > 1 else "calm"


def hz(semi):
    return 73.416 * 2 ** (semi / 12)


def deg(d):
    """Ступень пентатоники → полутоны."""
    return SCALE[d % 5] + 12 * (d // 5)


def env(n, a, r):
    e = np.ones(n, np.float32)
    a, r = min(int(a * SR), n // 2), min(int(r * SR), n // 2)
    if a:
        e[:a] = np.sin(np.linspace(0, np.pi / 2, a)) ** 2
    if r:
        e[-r:] *= np.cos(np.linspace(0, np.pi / 2, r)) ** 2
    return e


def stereo(x, pan):
    a = (pan + 1) * np.pi / 4
    return np.stack([x * np.cos(a), x * np.sin(a)], 1).astype(np.float32)


# --- инструменты: каждый возвращает звук (n, 2)
def drone(rng, root, dur, bright):
    """Гул: низкая струна и поющие обертоны, как в горловом пении."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2), np.float32)
    f0, sweep = hz(root), 8 + 2.4 * np.sin(2 * np.pi * t / dur * rng.uniform(.8, 1.6) + rng.uniform(0, 6))
    for k in range(1, 15):
        a = 1 / k ** 1.5 + bright * .16 * np.exp(-((k - sweep) / .75) ** 2)
        a = a * (1 + .18 * np.sin(2 * np.pi * rng.uniform(.05, .22) * t + rng.uniform(0, 6)))
        out += stereo(a * np.sin(2 * np.pi * k * f0 * (1 + rng.uniform(-6e-4, 6e-4)) * t + rng.uniform(0, 6)), rng.uniform(-.6, .6))
    out += stereo(.5 * np.sin(2 * np.pi * f0 * 1.4983 * t), .2)
    return out * env(n, 2.6, 2.6)[:, None] * .14


def bow(rng, notes, pan=-.15):
    """Смычок: фраза одним движением, с подъездами между нотами и вибрато. notes — [(полутон, секунды)]."""
    n = int(sum(d for _, d in notes) * SR)
    pitch, amp, i = np.empty(n), np.ones(n, np.float32), 0
    for j, (s, d) in enumerate(notes):
        m = min(int(d * SR), n - i) if j < len(notes) - 1 else n - i
        pitch[i:i + m] = s
        if j:
            w = int(.05 * SR)
            amp[max(0, i - w):i + w] *= (1 - .45 * np.hanning(len(amp[max(0, i - w):i + w])))
        x = np.arange(m) / SR
        pitch[i:i + m] += .2 * np.clip((x - .25) / .6, 0, 1) * np.sin(2 * np.pi * 5.1 * x + rng.uniform(0, 1))
        i += m
    k = np.hanning(int(.09 * SR))
    pad = len(k)
    pitch = np.convolve(np.pad(pitch, pad, mode="edge"), k / k.sum(), "same")[pad:-pad]
    f = hz(pitch)
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = np.zeros(n)
    for h in range(1, 17):
        q = f * h
        body = .25 + np.exp(-((q - 290) / 130) ** 2) + .9 * np.exp(-((q - 560) / 190) ** 2) + .55 * np.exp(-((q - 1250) / 420) ** 2)
        x += body / h ** 1.05 * np.sin(h * ph + h * h * .3)
    hiss = np.diff(rng.normal(0, 1, n + 1))
    x = (x + .035 * hiss) * amp * (1 + .06 * np.convolve(rng.normal(0, 1, n), np.ones(400) / 20, "same"))
    return stereo(x * env(n, .16, .5), pan) * .12


def pluck(rng, semi, pan=.3):
    """Щипковая струна: верхние обертоны гаснут быстрее нижних."""
    t = np.arange(int(2.2 * SR)) / SR
    f, x = hz(semi), 0
    for h in range(1, 15):
        if f * h < SR * .45:
            x = x + np.sin(np.pi * h * .19) / h ** .8 * np.exp(-t * (1.7 + .75 * h)) * np.sin(2 * np.pi * f * h * (1 + 1.2e-4 * h * h) * t)
    x = x * np.minimum(1, t / .002) * np.minimum(1, (2.2 - t) / .1)
    return stereo(x, pan) * .2


def drum(rng, big):
    t = np.arange(int((1.8 if big else .5) * SR)) / SR
    f = 46 + 50 * np.exp(-t * 26) if big else 88 + 60 * np.exp(-t * 45)
    x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * (3.2 if big else 11))
    skin = np.convolve(rng.normal(0, 1, len(t)), np.hanning(24) / 12, "same") * np.exp(-t * (30 if big else 55))
    x = (x + .28 * skin) * np.minimum(1, t / .003) * np.minimum(1, (t[-1] - t) / .05)
    return stereo(x, rng.uniform(-.12, .12)) * (.62 if big else .4)


# --- сочинение
def phrase(rng, seed_motif, low, beat, slow):
    """Фраза из мотива: повтор с небольшими изменениями, в конце остановка на опоре."""
    notes = []
    for d, b in seed_motif:
        d = d + (int(rng.integers(-1, 2)) if rng.random() < .3 else 0)
        notes.append((low + deg(max(0, min(9, d))), b * beat * slow))
    notes[-1] = (low + deg(int(rng.choice([0, 3, 5]))), 2.5 * beat * slow)
    return notes


def compose(sections, total, seed=7):
    """sections: [{dur, mood, chapter}] → [(время, функция звука)]. Время считается от начала ролика."""
    rng = np.random.default_rng(seed)
    motifs = []
    for _ in range(3):
        d, m = int(rng.integers(3, 6)), []
        for b in rng.choice([1, 1, 1.5, 2], int(rng.integers(4, 6))):
            m.append((d, float(b)))
            d = max(0, min(8, d + int(rng.choice([-2, -1, -1, 1, 1, 2]))))
        motifs.append(m)
    ev, t0, ch, turn = [], 0., -1, 0

    def add(t, make, *a, gain=1.):
        if t < total - .2:
            r = np.random.default_rng(int(rng.integers(1 << 31)))
            ev.append((max(0., t), lambda: make(r, *a) * gain))

    # соседние сцены с одним настроением играются как одна часть
    blocks = []
    for s in sections:
        ch += bool(s.get("chapter"))
        if blocks and not s.get("chapter") and blocks[-1]["mood"] == s["mood"]:
            blocks[-1]["dur"] += s["dur"]
        else:
            blocks.append({"dur": s["dur"], "mood": s["mood"], "chapter": bool(s.get("chapter")), "root": ROOTS[max(0, ch) % len(ROOTS)]})
    for b in blocks:
        end, root, md = t0 + b["dur"], b["root"], b["mood"]
        if b["chapter"] and t0 > 1:
            add(t0 + .1, drum, True, gain=1.1)
        t = t0 - (1.3 if t0 else 0)
        while t < end - .5:                                     # гул без перерыва, куски перекрываются
            d = min(11., max(5.5, end - t + 1.3))
            add(t, drone, root, d, {"calm": .8, "tension": .5, "battle": .4, "final": 1.1}[md])
            t += d - 2.6
        beat = {"calm": .92, "tension": .75, "battle": .56, "final": .86}[md]
        t = t0 + (3.4 if b["chapter"] else 1.2)
        if md in ("calm", "final"):
            while t < end - 4:
                p = phrase(rng, motifs[turn % 3], root + 12, beat, 1.15)
                add(t, bow, p, gain=1.)
                if md == "final":
                    add(t, bow, [(s - 12 + (7 if i % 2 else 0), d) for i, (s, d) in enumerate(p)], .35, gain=.55)
                span = sum(d for _, d in p)
                for i in range(int(span / beat)):               # редкие струны под мелодией
                    if rng.random() < .42:
                        add(t + i * beat, pluck, root + 12 + deg(int(rng.choice([0, 2, 3, 5]))), gain=.6)
                t += span + beat * float(rng.choice([1, 2, 3]))
                turn += 1
        elif md == "tension":
            i = 0
            while t + i * beat < end - .6:
                q = t + i * beat
                if i % 4 == 0:
                    add(q, drum, True, gain=.55)
                if i % 4 in (2, 3):
                    add(q, drum, False, gain=.28)
                add(q, pluck, root + 12 + deg((0, 0, 3, 1)[i % 4] if i % 8 < 6 else 4), gain=.5)
                if i % 12 == 4:
                    p = phrase(rng, motifs[(turn + 1) % 3][:4], root + 12, beat, 1.6)
                    if q + sum(d for _, d in p) < end + 1.5:
                        add(q, bow, p, gain=.8)
                    turn += 1
                i += 1
        else:                                                   # бой: скачка
            i = 0
            while t + i * beat < end - .3:
                q = t + i * beat
                add(q, drum, i % 4 == 0, gain=.75 if i % 4 == 0 else .55)
                add(q + beat * .5, drum, False, gain=.34)
                add(q + beat * .75, drum, False, gain=.42)
                if i % 4 == 0:
                    lo = root + 12 + deg((0, 0, 3, 1)[i // 4 % 4])
                    add(q, bow, [(lo, beat), (lo, beat * .5), (lo + 12, beat * .5), (lo + 10, beat), (lo + 7, beat)], .1, gain=.75)
                i += 1
            add(end - .2, drum, True, gain=1.)
        t0 = end
    if total > t0 + 1:                                          # финальные титры: последний протяжный звук
        add(t0 - 1.3, drone, 0, min(11., total - t0 + 1.3), 1.2)
        add(t0 + .2, drum, True, gain=.8)
        add(t0 + .4, bow, [(19, 1.2), (15, 1.), (12, max(1., total - t0 - 3))], gain=.9)
    return sorted(ev, key=lambda e: e[0])


def room():
    rng = np.random.default_rng(3)
    t = np.arange(int(2.6 * SR)) / SR
    x = rng.normal(0, 1, (len(t), 2)) * (np.exp(-t * 2.5) * np.minimum(1, t / .02))[:, None]
    k = np.hanning(9)[:, None] / 4
    x = np.stack([np.convolve(x[:, c], k[:, 0], "same") for c in (0, 1)], 1)
    return (x / np.sqrt((x ** 2).sum(0))).astype(np.float32)


def render(sections, total, out, seed=7):
    ev, ir = compose(sections, total, seed), room()
    size, i, done = BLOCK * SR, 0, 0
    buf = np.zeros((size + TAIL * SR, 2), np.float32)
    wet = np.zeros((size + TAIL * SR + len(ir), 2), np.float32)
    m = 1 << int(np.ceil(np.log2(size + len(ir))))
    F = np.fft.rfft(ir, m, axis=0)
    need = int(total * SR)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        while done < need:
            while i < len(ev) and ev[i][0] * SR < done + size:
                x, a = ev[i][1](), int(ev[i][0] * SR) - done
                x = x[:len(buf) - a]
                buf[a:a + len(x)] += x
                i += 1
            y = np.fft.irfft(np.fft.rfft(buf[:size], m, axis=0) * F, m, axis=0)[:size + len(ir)].astype(np.float32)
            wet[:len(y)] += y
            z = np.tanh((buf[:size] * .8 + wet[:size] * .42) * 1.15)[:need - done]
            w.writeframes((z * 32000).astype("<i2").tobytes())
            for b in (buf, wet):
                b[:-size] = b[size:].copy() if len(b) - size <= size else b[size:]
                b[-size:] = 0
            done += size


def make(sections: list, total: float, out: Path, seed: int = 7) -> Path:
    """Отдельным процессом, чтобы панель не подвисала."""
    job = out.with_suffix(".json")
    job.write_text(json.dumps({"sections": sections, "total": total, "seed": seed}), "utf-8")
    r = subprocess.run([sys.executable, "-m", "studio.score", str(job), str(out)], cwd=Path(__file__).parent.parent,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env={**os.environ, "OMP_NUM_THREADS": "2"})
    job.unlink(missing_ok=True)
    if r.returncode or not out.exists():
        raise RuntimeError(f"музыка: {r.stderr.strip()[-400:]}")
    return out


if __name__ == "__main__":
    j = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    render(j["sections"], j["total"], sys.argv[2], j.get("seed", 7))
