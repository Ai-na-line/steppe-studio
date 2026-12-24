"""Сборка одной сцены: несколько планов → наплывы → цвет → титры, под голосом звук самих клипов.
Только составляет команды FFmpeg, запускает их app.run_ff."""
import json
import subprocess
from pathlib import Path

from .shots import XFADE

FPS = 30
IMG = (".png", ".jpg", ".jpeg", ".webp")
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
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


def scene_cmd(medias: list, slots: list, voice: Path, out: Path, *, zoom, first_no: int = 1, ass: str = "",
              look: bool = True, ambience: float = 0.2, fade_in: bool = False, fade_out: bool = False,
              insert: int | None = None) -> tuple[list, float]:
    """zoom(i, frames) → фильтр движения камеры для неподвижного кадра (или None, если выключен).
    insert — место карты, свитка или цитаты: под голосом звучат их звуки, с того момента, когда они появились."""
    dur = sum(slots)
    late = 0.0
    ins, fc, idx, amb = [], [], 0, None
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
            if info["audio"] and (amb is None if insert is None else j == insert % len(medias)):
                amb, late = m, sum(slots[:j]) if insert is not None else 0.0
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
    if amb and ambience > 0:
        ins += ["-stream_loop", "-1", "-i", str(amb)]
        fc.append(f"[{idx + 1}:a]aresample=48000,aformat=channel_layouts=stereo,volume={ambience:.2f},"
                  + (f"adelay={int(late * 1000)}:all=1," if late else "") +
                  f"afade=t=in:st={late:.3f}:d=0.4,afade=t=out:st={max(dur - 0.4, 0):.3f}:d=0.4[am]")
        fc.append("[vo][am]amix=inputs=2:duration=first:normalize=0[a]")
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
