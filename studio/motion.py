"""Живой кадр из неподвижной картинки, бесплатно и на своём сервере.
Глубина (Depth Anything V2 Small, Apache 2.0) → ближнее и дальнее сдвигаются по-разному; небо и огонь текут; снег, пыль, искры и туман
проходят за героями. Рисуется отдельным процессом: память возвращается, панель не подвисает."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ENGINE = 1                  # поднять, если рисунок изменился: старые клипы перерисуются
W, H, FPS = 1920, 1080, 30
MODEL = Path(os.getenv("DEPTH_MODEL", "/opt/models/depth.onnx"))
MOVES = ("push", "left", "rise", "right", "pull")
WORDS = {
    "fire": r"fires?|flames?|campfires?|torch\w*|hearth|bonfires?|burning|candles?|embers?",
    "snow": r"snow\w*|blizzard|winter",
    "rain": r"rain\w*|storm rain|downpour",
    "dust": r"dust\w*|sand\w*|gallop\w*|charg\w*|desert|ruins?|siege",
    "mist": r"mist\w*|fog\w*|smoke|smok\w*|haze|hazy|dawn|steam",
    "indoor": r"interior|inside|indoors?|tent|yurt|ger|hall|room|chamber|palace|throne|close-?up of (?:a |the )?hands?",
}


def effects(sh: dict) -> list:
    """Что оживить, видно из описания кадра. indoor выключает небо, снег и дождь."""
    text = " ".join(str(sh.get(k) or "") for k in ("image_prompt", "motion_prompt", "sound", "beat"))
    text = re.sub(r"\b(?:no|without)\s+\w+", " ", text, flags=re.I)
    out = [k for k, w in WORDS.items() if re.search(rf"\b(?:{w})\b", text, re.I)]
    if "indoor" in out:
        out = [k for k in out if k not in ("snow", "rain", "dust")]
    return out


def ready() -> bool:
    return MODEL.exists()


def fingerprint(img: Path, dur: float, move: str, fx: list) -> str:
    return hashlib.sha1(json.dumps([ENGINE, hashlib.sha1(img.read_bytes()).hexdigest(), round(dur, 2), move, fx]).encode()).hexdigest()[:12]


def render(img: Path, dur: float, move: str, fx: list, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    job, tmp = out.with_suffix(".json"), out.with_suffix(".part.mp4")
    job.write_text(json.dumps({"image": str(img), "dur": dur, "move": move, "fx": fx}), "utf-8")
    low = ["nice", "-n", "15"] if shutil.which("nice") and os.name == "posix" else []      # уступаем процессор остальным программам сервера
    r = subprocess.run([*low, sys.executable, "-m", "studio.motion", str(job), str(tmp)], cwd=Path(__file__).parent.parent,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    job.unlink(missing_ok=True)
    if r.returncode or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"движение кадра: {r.stderr.strip()[-300:]}")
    os.replace(tmp, out)
    return out


# ---------- выбор планов для Flow: тратим бонусы там, где без настоящего движения не обойтись
ACT = {
    "скачка и бег": (r"gallop\w*|charg\w*|rid(?:es?|ing)|run(?:s|ning)?|race\w*|leap\w*", 5),
    "бой и действие": (r"fight\w*|battle|strik\w*|swing\w*|shoot\w*|fires? an? arrow|draws? (?:his|her|the|a) (?:bow|sword)|launch\w*|collaps\w*|throw\w*", 5),
    "люди двигаются": (r"walk\w*|march\w*|danc\w*|turns?|rais\w*|kneel\w*|embrac\w*|hands? over|stand(?:s|ing)? up|climb\w*|work\w*|gestur\w*", 3),
    "вода и звери": (r"river|waves?|water|birds?|eagle|flock|herd|flies|flying|soar\w*", 2),
}


CALM = "хватит бесплатного движения"

# сложный кадр: ноутбук путает толпу, строй и мелкие детали, такое отдаём во Flow
HARD = {
    "толпа, много людей": r"thousands|hundreds|dozens?|crowd\w*|army|armies|columns?|formation|cavalry|horsemen|riders|archers|warriors|soldiers|workers|"
                          r"peasants|nobles|princes|merchants|guards|tribes|caravan|gathering|team of",
    "большая постройка": r"siege engines?|trebuchets?|scaffold\w*|palaces?|city walls?|fortress|under construction",
}
CLOSE = r"close[- ]?up|close shot|over-the-shoulder|\bhands?\b|solitary|lone\b|portrait"


def hard(sh: dict) -> str:
    """Почему кадр сложный для ноутбука; пусто — ноутбук справится. Крупный план прощает толпу на фоне."""
    text = sh.get("image_prompt", "")
    text = re.sub(r"\bno [a-z ]+", " ", text, flags=re.I)              # «no people» толпой не считаем
    if re.search(CLOSE, text.split(",")[0], re.I):
        return ""
    return ", ".join(name for name, rx in HARD.items() if re.search(rf"\b(?:{rx})\b", text, re.I))


def flow_score(sh: dict, first: bool, new_chapter: bool) -> tuple[int, str]:
    text, score, why = sh.get("motion_prompt", ""), 0, []
    for name, (rx, w) in ACT.items():
        if re.search(rf"\b(?:{rx})\b", text, re.I):
            score += w
            why.append(name)
    if first:
        score += 6
        why.insert(0, "первые секунды держат зрителя")
    elif new_chapter:
        score += 2
        why.append("начало главы")
    return score, ", ".join(why) or CALM


def pick(cands: list, count: int) -> list:
    """Лучшие планы, но не больше одного на сцену, чтобы живые клипы шли по всему ролику. cands: [{key, n, score}]."""
    out = []
    for c in sorted(cands, key=lambda c: (-c["score"], c["n"])):
        if len(out) < count and c["score"] >= 3 and all(c["n"] != o["n"] for o in out):
            out.append(c)
    return [c["key"] for c in out]


if __name__ == "__main__":
    from .motion_draw import main
    main(sys.argv[1], sys.argv[2])
