"""Сборка одной сцены: несколько планов → наплывы → цвет → титры, под голосом звук самих клипов.
Только составляет команды FFmpeg, запускает их app.run_ff."""
import json
import re
import subprocess
from pathlib import Path

from .shots import XFADE

FPS = 30
IMG = (".png", ".jpg", ".jpeg", ".webp")
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
LEVEL = -22.0       # к этой средней громкости (дБ) приводим звук клипов, потом умножаем на ambience
OPEN = 2.5          # во сколько раз звуки места громче, когда диктор молчит
LOOK = "eq=contrast=1.04:saturation=1.06,vignette=PI/6,noise=alls=4:allf=t"


def probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        j = json.loads(r.stdout or "{}")
    except ValueError:
        j = {}
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    return {"dur": float(j.get("format", {}).get("duration") or 0), "w": v.get("width") or 0,
            "h": v.get("height") or 0, "audio": any(s.get("codec_type") == "audio" for s in j.get("streams", []))}


def fit(w: int, h: int) -> str:
    """Почти 16:9 обрезаем до полного кадра, остальное (вертикальное, квадратное) ставим с полями."""
    if w and h and abs(w / h - 16 / 9) < 0.3:
        return "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080"
    return "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2"


def loud(path: Path) -> float | None:
    """Средняя громкость звука файла в дБ. Тишина и отсутствие звука — None."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.search(r"mean_volume: (-?[\d.]+) dB", r.stderr)
    return float(m[1]) if m and float(m[1]) > -70 else None


def ambience_chain(idx: int, start: float, end: float, total: float, vol: float, quiet: float | None, out: str) -> str:
    """Звук одного плана на его месте. quiet — с какой секунды сцены диктор молчит: там звуки места громче."""
    n = end - start
    chain = (f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={n:.3f},asetpts=PTS-STARTPTS,"
             f"afade=t=in:d=0.15,afade=t=out:st={max(n - 0.4, 0):.3f}:d=0.4,"
             + (f"adelay={round(start * 1000)}:all=1," if start else ""))
    if quiet is not None and end > quiet:
        vol = f"'{vol:.4f}*(1+{OPEN - 1:.2f}*clip((t-{quiet:.3f})/0.5,0,1))':eval=frame"
    else:
        vol = f"{vol:.4f}"
    return f"{chain}volume={vol},apad=whole_dur={total:.3f}[{out}]"


def scene_cmd(medias: list, slots: list, voice: Path, out: Path, *, zoom, first_no: int = 1, ass: str = "",
              look: bool = True, ambience: float = 0.2, fade_in: bool = False, fade_out: bool = False,
              insert: int | None = None, vols: list | None = None, quiet: float | None = None) -> tuple[list, float]:
    """zoom(i, frames) → фильтр движения камеры для неподвижного кадра (или None, если выключен).
    insert — место карты, свитка или цитаты. Звук каждого клипа и вставки идёт со своего плана до следующего плана со звуком.
    vols — громкость планов (1 — обычная, 0 — без звука), quiet — секунда, после которой диктор молчит."""
    dur = sum(slots)
    ins, fc, idx, amb = [], [], 0, []
    for j, (m, slot) in enumerate(zip(medias, slots)):
        length = slot + (XFADE if j < len(medias) - 1 else 0)
        frames = max(2, round(length * FPS) + (2 if j == len(medias) - 1 else 0))
        info = probe(m)
        if m.suffix.lower() in IMG:
            z = zoom(first_no + j, frames)
            ins += ["-i", str(m)] if z else ["-loop", "1", "-i", str(m)]
            chain = z or f"{fit(info['w'], info['h'])},fps={FPS}"
        else:
            # клип короче плана: немного замедляем, и только если этого мало — повторяем
            slow = min(max(length / info["dur"], 1.0), 1.5) if info["dur"] else 1.0
            ins += ["-stream_loop", "-1", "-i", str(m)]
            chain = f"setpts={slow:.4f}*(PTS-STARTPTS),{fit(info['w'], info['h'])},fps={FPS}"
            if info["audio"]:
                amb.append((j, m))
        fc.append(f"[{idx}:v]{chain},trim=end_frame={frames},setpts=PTS-STARTPTS,setsar=1,"
                  f"format=yuv420p,fps={FPS}[p{j}]")  # fps последним: setpts в FFmpeg 7 сбрасывает частоту, xfade падает
        idx += 1
    cur, t = "p0", 0.0
    for j in range(1, len(medias)):
        t += slots[j - 1]
        fc.append(f"[{cur}][p{j}]xfade=transition=fade:duration={XFADE}:offset={t:.3f}[x{j}]")
        cur = f"x{j}"
    tail = [LOOK] if look else []
    if ass:
        tail.append(f"ass={ass}")
    if fade_in:
        tail.append("fade=t=in:d=0.5")
    if fade_out:
        tail.append(f"fade=t=out:st={max(dur - 0.5, 0):.3f}:d=0.5")
    fc.append(f"[{cur}]{','.join(tail + ['format=yuv420p'])}[v]")
    ins += ["-i", str(voice)]
    fc.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,apad[vo]")
    names = []
    for k, (j, m) in enumerate(amb if ambience > 0 else []):
        # первый звук слышен с начала сцены только у первого плана: до вставки в конце сцены тишина
        start, end = sum(slots[:j]), sum(slots[:amb[k + 1][0]]) if k + 1 < len(amb) else dur
        vol = ambience * (vols[j] if vols else 1.0)
        if j != insert:         # клипы записаны с разной громкостью: приводим к одной, тихий шум сильно не поднимаем
            db = loud(m)
            vol *= 0 if db is None else 10 ** (min(LEVEL - db, 12) / 20)
        if vol <= 0:
            continue
        ins += ["-stream_loop", "-1", "-i", str(m)]
        names.append(f"[am{j}]")
        fc.append(ambience_chain(idx + len(names), start, end, dur, vol, quiet, f"am{j}"))
    if names:
        fc.append(f"[vo]{''.join(names)}amix=inputs={len(names) + 1}:duration=first:normalize=0[a]")
    else:
        fc.append("[vo]anull[a]")
    return (["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]",
             "-t", f"{dur:.3f}", *ENC, str(out)], dur)


def card_cmd(clip: Path, out: Path, seconds: float, look: bool = True) -> list:
    """Заставка главы: из темноты в темноту, со своим звуком."""
    vf = ",".join(([LOOK] if look else []) + ["fade=t=in:d=0.4", f"fade=t=out:st={seconds - .4:.2f}:d=0.4", "setsar=1,format=yuv420p"])
    return ["ffmpeg", "-y", "-v", "error", "-i", str(clip), "-filter_complex",
            f"[0:v]fps={FPS},trim=end_frame={round(seconds * FPS)},{vf}[v];[0:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.5,apad[a]",
            "-map", "[v]", "-map", "[a]", "-t", f"{seconds:.3f}", *ENC, str(out)]


def end_cmd(bg: Path | None, out: Path, ass: str, seconds: float = 6.0) -> list:
    """Финальные титры на размытом последнем кадре."""
    src = ["-i", str(bg)] if bg else ["-f", "lavfi", "-i", "color=c=0x14110d:s=1920x1080"]
    return ["ffmpeg", "-y", "-v", "error", *src, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex",
            f"[0:v]trim=end_frame=1,loop=loop=-1:size=1,setpts=N/{FPS}/TB,"
            "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=18:2,"
            f"eq=brightness=-0.22:saturation=0.8,setsar=1,ass={ass},fade=t=in:d=0.6,"
            f"fade=t=out:st={seconds - 1:.2f}:d=1,format=yuv420p[v]",
            "-map", "[v]", "-map", "1:a", "-t", f"{seconds:.2f}", *ENC, str(out)]
