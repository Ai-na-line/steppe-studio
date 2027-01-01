"""Make social clips locally with the Steppe Studio renderer."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import excerpts, smart


def inspect(path):
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,width,height:format=duration", "-of", "json", str(path)
    ], timeout=60)
    data = json.loads(raw)
    if not {"video", "audio"}.issubset(s["codec_type"] for s in data["streams"]):
        raise ValueError("Expected a film containing both video and audio.")
    return data


def sample(path):
    image = Path(__file__).resolve().parents[1] / "examples/steppe.png"
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-loop", "1", "-framerate", "24",
        "-i", str(image), "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-t", "6", "-vf", "scale=2700:720,crop=1280:720:x='1300+18*t':y=0,format=yuv420p",
        "-c:v", "libx264", "-threads", "2", "-c:a", "aac", str(path)
    ], check=True, timeout=120)


def export(source, dest, start, seconds, ratios, layout, focus):
    if dest.exists():
        raise ValueError("Choose a new output directory. Existing files are never replaced.")
    if not 0 <= start < float("inf") or not 0 < seconds <= excerpts.LIMIT:
        raise ValueError(f"Start must be nonnegative and duration in (0, {excerpts.LIMIT}] seconds.")
    start, seconds = round(start, 3), round(seconds, 3)
    if seconds < 0.1:
        raise ValueError("Choose at least 0.1 seconds.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        work = Path(folder).resolve()
        film = work / "video_en.mp4"
        if source:
            if not source.is_file():
                raise ValueError("Input file not found.")
            shutil.copyfile(source, film)
        else:
            sample(film)
        duration = float(inspect(film)["format"]["duration"])
        if start + seconds > duration + 0.001:
            raise ValueError(f"Selection exceeds the {duration:g} second source.")
        durations = ([start] if start else []) + [seconds]
        if not source:
            lines = ([""] if start else []) + ["Across the steppe"]
            (work / "subs_en.srt").write_text(smart.make_srt(lines, durations), encoding="utf-8")
        info = excerpts.timeline({"timings": {"en": durations}}, work, "en")
        index = len(durations) - 1
        span = excerpts.Span(first=index, last=index)
        output = work / "results"
        output.mkdir()
        report = {}
        for ratio in ratios:
            req = excerpts.Export(source=info["source"], spans=[span], ratio=ratio,
                                  layout=layout, focus=focus, captions="off" if source else "white")
            excerpts.validate(req, info)
            clip = excerpts.render(work, "en", info, req, span, durations)
            name = ratio.replace(":", "x") + ".mp4"
            final = (work / clip["file"]).rename(output / name)
            report[name] = inspect(final)
        (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        dest.mkdir()
        for item in output.iterdir():
            item.rename(dest / item.name)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path, help="MP4 with audio. Omit for sample.")
    parser.add_argument("--out", type=Path, default=Path("steppe-clips"))
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--ratio", choices=list(excerpts.SIZES) + ["all"], default="all")
    parser.add_argument("--layout", choices=["fit", "crop"], default="crop")
    parser.add_argument("--focus", type=int, default=50, help="Horizontal crop position, 0 to 100")
    args = parser.parse_args()
    ratios = list(excerpts.SIZES) if args.ratio == "all" else [args.ratio]
    try:
        results = export(args.input, args.out, args.start, args.seconds, ratios, args.layout, args.focus)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Export failed: {exc}\n")
    for name in results:
        print(args.out / name)
