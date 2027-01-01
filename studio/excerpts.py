"""Short excerpts from the *rendered* film. No model, TTS or publication calls."""
from bisect import bisect_right
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from typing import Literal
import uuid

from pydantic import BaseModel, Field

from . import shots, smart

SIZES = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}
LIMIT = 180
# One encoder for all projects on a small NAS.
ENCODER = threading.Lock()


class Span(BaseModel):
    first: int = Field(ge=0, strict=True)
    last: int = Field(ge=0, strict=True)


class Export(BaseModel):
    source: str = Field(pattern=r"^[0-9a-f]{24}$")
    spans: list[Span] = Field(min_length=1, max_length=3)
    ratio: Literal["9:16", "1:1", "16:9"] = "9:16"
    layout: Literal["fit", "crop"] = "fit"
    focus: int = Field(default=50, ge=0, le=100, strict=True)
    captions: Literal["off", "white", "gold"] = "white"


def fingerprint(out: Path, lang: str, durations: list) -> str:
    stats = []
    for name in (f"video_{lang}.mp4", f"subs_{lang}.srt"):
        try:
            info = (out / name).stat()
            stats.append((info.st_size, info.st_mtime_ns))
        except FileNotFoundError:
            stats.append(None)
    return hashlib.sha256(json.dumps([stats, durations]).encode()).hexdigest()[:24]


def timeline(p: dict, out: Path, lang: str) -> dict:
    """Use the exported subtitle track even if the script has since changed."""
    durs = p.get("timings", {}).get(lang, [])
    if not (out / f"video_{lang}.mp4").is_file() or not durs:
        raise ValueError("Нужен фильм с таймкодами. Сначала соберите видео на этом языке.")
    stamp = fingerprint(out, lang, durs)
    info = p.get("film_meta", {}).get(lang)
    if info and stamp != info["source"]:
        raise ValueError("Фильм или дорожка изменились. Проверьте монтаж и соберите фильм заново.")
    rows, starts, cursor = [], [], 0.0
    for dur in durs:
        if not math.isfinite(dur) or dur <= 0:
            raise ValueError("Проверьте длительность сцен. Нужно обновить монтаж.")
        starts.append(round(cursor, 3))
        cursor += dur
        rows.append({"start": starts[-1], "end": round(cursor, 3), "text": "", "cues": []})
    track = out / f"subs_{lang}.srt"
    if track.exists():
        try:
            cues = shots.srt_events(track.read_text("utf-8-sig"))
        except (ValueError, IndexError):
            raise ValueError("Файл субтитров повреждён. Обновите монтаж.") from None
        for a, b, _, text in cues:
            i = bisect_right(starts, round(a, 3)) - 1
            if i < 0 or b <= a or a >= rows[-1]["end"]:
                continue
            row = rows[i]
            b = min(b, row["end"])
            row["text"] = (row["text"] + " " + text).strip()
            # Split long phrases for a narrow phone screen, keeping their original boundaries.
            lines = smart.make_srt([text], [b - a], max_chars=38, pad=0)
            for begin, end, _, phrase in shots.srt_events(lines):
                x, y = round(a + begin, 3), round(min(b, a + end), 3)
                if y > x:
                    row["cues"].append([x, y, phrase])
    return {"source": stamp, "rows": rows, "limit": LIMIT, "legacy": not info,
            "burned": bool(info["burned"] if info else (p.get("look") or {}).get("subs")),
            "has_text": any(r["cues"] for r in rows)}


def validate(req: Export, film: dict):
    if req.source != film["source"]:
        raise ValueError("Фильм обновлён. Откройте нарезку заново.")
    if req.captions != "off" and (film["burned"] or not film["has_text"]):
        raise ValueError("Выберите вариант без дополнительных субтитров.")
    rows = film["rows"]
    seen = set()
    for item in req.spans:
        a, b = item.first, item.last
        if a > b or b >= len(rows):
            raise ValueError("Проверьте начало и конец фрагмента.")
        if not 0 < rows[b]["end"] - rows[a]["start"] <= LIMIT + 1e-6:
            raise ValueError(f"Выберите фрагмент до {LIMIT} секунд.")
        if (a, b) in seen:
            raise ValueError("Один и тот же фрагмент выбран дважды.")
        seen.add((a, b))


def subtitles(rows: list) -> str:
    origin = rows[0]["start"]
    chunks = []
    for row in rows:
        for a, b, text in row["cues"]:
            chunks.append(f"{len(chunks) + 1}\n{smart._ts(a-origin)} --> {smart._ts(b-origin)}\n{text}\n")
    return "\n".join(chunks)


def _ass(srt: str, w: int, h: int, color: str) -> str:
    body = shots.ass(shots.srt_events(srt))
    body = body.replace("PlayResX: 1920", f"PlayResX: {w}").replace("PlayResY: 1080", f"PlayResY: {h}")
    primary = "&H005DCEFF" if color == "gold" else "&H00FFFFFF"
    margin = round(w * .09)
    style = (f"Style: Sub,DejaVu Sans,{66 if w == 1080 else 64},{primary},&H00FFFFFF,"
             f"&H00110C09,&H80000000,1,0,0,0,100,100,0,0,1,4,1,2,{margin},{margin},{round(h * .18)},1")
    return re.sub(r"^Style: Sub,.*$", style, body, flags=re.M)


def filters(req: Export, burn: bool) -> str:
    w, h = SIZES[req.ratio]
    if req.layout == "fit" and w <= h:
        # Blur a low-resolution copy, keep the original frame sharp and complete.
        bg = f"{w//4}:{h//4}"
        graph = (f"[0:v]split=2[back][front];[back]scale={bg}:force_original_aspect_ratio=increase,"
                 f"crop={bg},setsar=1,gblur=sigma=14,eq=brightness=-0.14,scale={w}:{h}[blur];"
                 f"[front]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                 f"setsar=1[fg];[blur][fg]overlay=(W-w)/2:(H-h)/2:shortest=1")
    else:
        graph = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,"
                 f"crop={w}:{h}:(iw-ow)*{req.focus}/100:(ih-oh)/2")
    return graph + ",setsar=1" + (",ass=captions.ass" if burn else "") + ",format=yuv420p[v]"


def _verify(path: Path, req: Export, duration: float):
    result = subprocess.check_output(["ffprobe", "-v", "error", "-of", "json", "-show_entries",
                                      "stream=codec_type,width,height:format=duration", str(path)], timeout=30)
    data = json.loads(result)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"), {})
    if ((video.get("width"), video.get("height")) != SIZES[req.ratio]
            or not any(s["codec_type"] == "audio" for s in data["streams"])
            or abs(float(data["format"]["duration"]) - duration) > .25):
        raise ValueError("Проверьте длительность и звук исходного фильма. Фрагмент не сохранён.")


def render(out: Path, lang: str, film: dict, req: Export, span: Span, durs: list) -> dict:
    rows = film["rows"][span.first:span.last + 1]
    start = rows[0]["start"]
    duration = round(rows[-1]["end"] - start, 3)
    srt = subtitles(rows)
    burn = bool(srt) and req.captions != "off"
    uid = uuid.uuid4().hex
    name = "clip-" + uid
    result = {"id": uid, "file": name + ".mp4", "srt": name + ".srt" if srt else "",
              "lang": lang, "start": start, "seconds": duration, "title": rows[0]["text"][:96],
              **span.model_dump(), **req.model_dump(exclude={"spans"})}
    out = out.resolve()
    with ENCODER, tempfile.TemporaryDirectory(dir=out, prefix=".excerpt-") as temp:
        work = Path(temp)
        if fingerprint(out, lang, durs) != req.source:
            raise ValueError("Фильм изменился. Откройте нарезку заново.")
        if srt:
            (work / "track.srt").write_text(srt, "utf-8")
        if burn:
            (work / "captions.ass").write_text(_ass(srt, *SIZES[req.ratio], req.captions), "utf-8")
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-filter_complex_threads", "1",
               "-ss", str(start), "-threads", "2", "-i", str(out / f"video_{lang}.mp4"),
               "-t", str(duration), "-filter_complex", filters(req, burn), "-map", "[v]", "-map", "0:a:0",
               "-af", f"afade=t=in:d=0.015,afade=t=out:st={max(0, duration-.04):.3f}:d=0.04",
               "-c:v", "libx264", "-preset", "veryfast", "-threads", "2", "-crf", "19",
               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "clip.mp4"]
        subprocess.run(cmd, cwd=work, check=True, timeout=1800)
        _verify(work / "clip.mp4", req, duration)
        if fingerprint(out, lang, durs) != req.source:
            raise ValueError("Фильм изменился во время нарезки. Откройте её заново.")
        try:
            if srt:
                (work / "track.srt").replace(out / result["srt"])
            (work / "clip.mp4").replace(out / result["file"])
        except Exception:
            discard(out, uid)
            raise
    return result


def discard(out: Path, uid: str):
    if not re.fullmatch("[0-9a-f]{32}", uid):
        raise ValueError("Нет такого клипа")
    for ext in ("mp4", "srt"):
        (out / f"clip-{uid}.{ext}").unlink(missing_ok=True)

