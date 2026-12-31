"""Диктор студии: Kokoro (голос George), тот же, что в ролике «How the Steppe Remade the World». Работает на сервере, бесплатно.
Даты читаются так, как их говорит диктор, а степные и восточные имена — по словарю."""
import ctypes
import gc
import os
import re
import subprocess
import threading
from pathlib import Path

NAME, SPEED, PAUSE = "bm_george", .97, .87      # замерено по степному ролику: темп и пауза между фразами
KOKORO = f"kokoro/{NAME}/{SPEED}"
MODELS = Path(os.getenv("VOICE_MODELS", "/opt/models"))
RATE = 24000
LOCK, ENGINE = threading.Lock(), {}
IDLE = 60               # секунд без работы, после которых модель уходит из памяти: она держит около 700 МБ

# слово → как звучит (запись IPA в наборе Kokoro). В сценарии словарь дополняет поле pronounce: {"Otrar": "ɒtɹˈɑː"} или {"Otrar": "Oh-trar"}
NAMES = {
    "Samarkand": "sˌaməkˈand", "Afrasiab": "ˌafɹɑːsiˈɑːb", "Bukhara": "bʊkˈɑːɹə", "Otrar": "ɒtɹˈɑː", "Zhongdu": "dʒˈɒŋdˌuː", "Karakorum": "kˌaɹəkˈɔːɹəm",
    "Khwarazm": "kwəɹˈazəm", "Iran": "ɪɹˈɑːn", "Khosrow": "kˈɒzɹəʊ", "Wuzurgmihr": "wˌuːzʊɡmˈɪə", "Istemi": "ɪstˈɛmi", "Nikephoros": "nɪkˈɛfəɹəs",
    "Harun": "hɑːɹˈuːn", "Suli": "sˈuːli", "Averbakh": "ˌavəbˈɑːk", "Timur": "tɪmˈʊə", "Tamerlane": "tˈaməlˌeɪn", "Temujin": "tˈɛmuːdʒˌɪn",
    "Tangut": "tˈaŋɡʊt", "Jochi": "dʒˈəʊtʃi", "Ogedei": "ˈɒɡədˌeɪ", "Tolui": "tˈɒluːi", "Subutai": "sˈuːbətˌaɪ", "Jebe": "dʒˈɛbeɪ", "Batu": "bˈɑːtuː",
    "Kipchak": "kˈɪptʃak", "Kurultai": "kˌʊɹʊltˈaɪ", "Tengri": "tˈɛŋɡɹi", "Chaturanga": "tʃˌatʊɹˈʌŋɡə", "Shatranj": "ʃatɹˈandʒ", "Rukh": "ɹˈʊk",
}
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "x x twenty thirty forty fifty sixty seventy eighty ninety".split()


def two(n: int) -> str:
    return ONES[n] if n < 20 else TENS[n // 10] + (f"-{ONES[n % 10]}" if n % 10 else "")


def year(n: int) -> str:
    """1977 → nineteen seventy-seven, 1206 → twelve oh six, 560 → five sixty."""
    a, b = divmod(n, 100)
    if 2000 <= n < 2010:
        return "two thousand" + (f" and {ONES[b]}" if b else "")
    return two(a) + (" hundred" if not b else f" oh {ONES[b]}" if b < 10 else f" {two(b)}")


def decade(n: int) -> str:
    a, b = divmod(n, 100)
    if not b:
        return ("two thousands" if n == 2000 else f"{two(a)} hundreds")
    w = two(b)
    return f"{two(a)} {w[:-1] + 'ies' if w.endswith('y') else w + 's'}"


def spoken(text: str) -> str:
    """Числа-даты словами. Количества с запятой (12,000) не трогаем: их голос читает верно."""
    t = text.replace("’", "'")
    t = re.sub(r"\b(\d{3,4})\s?[–—-]\s?(\d{3,4})\b", r"\1 to \2", t)
    t = re.sub(r"(?<![\d,.])(1\d{3}|20\d{2})s\b", lambda m: decade(int(m[1])), t)
    t = re.sub(r"(?<![\d,.$£€])(1\d{3}|20\d{2})(?![\d%]|[,.]\d)\b", lambda m: m[0] if m[1] in ("1000", "2000") else year(int(m[1])), t)
    # трёхзначный год узнаём по предлогу и по тому, что за ним ничего не считают: «In 712,», «around 560 AD»
    return re.sub(r"\b((?:in|by|around|about|since|until|before|after|from|to|year)\s)([1-9]\d{2})(?=\s?(?:AD|BC|CE|BCE)\b|[,.;:?!]|$)",
                  lambda m: m[1] + (year(int(m[2])) if int(m[2]) % 100 else m[2]), t, flags=re.I)


def extra(script: dict | None, text: str) -> dict[str, str]:
    """Подсказки произношения из сценария, нужные этой реплике."""
    own = (script or {}).get("pronounce")
    return {str(k): str(v) for k, v in own.items() if v and re.search(rf"\b{re.escape(str(k))}\b", text, re.I)} if isinstance(own, dict) else {}


def release():
    """Выгружает модель и возвращает память серверу. Следующая реплика загрузит её снова за несколько секунд."""
    with LOCK:
        if t := ENGINE.pop("timer", None):
            t.cancel()
        if ENGINE.pop("k", None) is None:
            return
        gc.collect()
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)     # без этого Linux держит освобождённое за студией
        except (OSError, AttributeError):
            pass


def _rest():
    """Заводит выгрузку после простоя. Вызывать под LOCK."""
    if t := ENGINE.pop("timer", None):
        t.cancel()
    t = ENGINE["timer"] = threading.Timer(IDLE, release)
    t.daemon = True
    t.start()


def _load():
    if "k" not in ENGINE:
        import onnxruntime as ort
        from kokoro_onnx import Kokoro
        for f in ("kokoro.onnx", "kokoro-voices.bin"):
            if not (MODELS / f).exists():
                raise RuntimeError(f"нет файла голоса {f}: пересоберите контейнер Studio")
        o = ort.SessionOptions()
        o.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))     # сервер общий: одно ядро оставляем другим
        ENGINE["k"] = Kokoro.from_session(ort.InferenceSession(str(MODELS / "kokoro.onnx"), o, providers=["CPUExecutionProvider"]),
                                          str(MODELS / "kokoro-voices.bin"))
    return ENGINE["k"]


def sounds(tok, text: str, own: dict[str, str]) -> str:
    """Реплика → звуки. Имена из словаря заменяются уже в звуках, поэтому соседние слова не страдают."""
    for w, v in own.items():
        if v.isascii():
            text = re.sub(rf"\b{re.escape(w)}\b", lambda m: v, text, flags=re.I)
    p = tok.phonemize(text, "en-gb")
    for w, ipa in {**NAMES, **{k: v for k, v in own.items() if not v.isascii()}}.items():
        if re.search(rf"\b{re.escape(w)}\b", text, re.I):
            p = p.replace(tok.phonemize(w, "en-gb").strip(), ipa)
    return p


def phrases(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?…])[\"”']?\s+(?=[\"“'A-Z0-9])", text.strip()) if re.search(r"\w", x)]


def make(text: str, out: Path, own: dict[str, str] | None = None, speed: float = SPEED, pause: float = PAUSE) -> list:
    """Озвучивает реплику в mp3 или wav. Возвращает примерное время каждого слова: [[начало, конец, слово]]."""
    import numpy as np
    parts, marks, at = [], [], 0.0
    with LOCK:
        try:
            k = _load()
            lines = phrases(text)
            for i, line in enumerate(lines):
                a, sr = k.create(sounds(k.tokenizer, spoken(line), own or {}), voice=NAME, speed=speed, lang="en-gb", is_phonemes=True)
                a = np.asarray(a, dtype=np.float32).reshape(-1)
                loud = np.where(abs(a) > .01)[0]
                if not len(loud):
                    raise RuntimeError(f"голос вернул тишину: {line[:60]}")
                a = a[max(0, loud[0] - 480):loud[-1] + 1200]
                dur, words = len(a) / sr, line.split()
                total, x = sum(len(w) + 1 for w in words), at
                for w in words:
                    y = x + dur * (len(w) + 1) / total
                    marks.append([round(x, 3), round(y, 3), w])
                    x = y
                parts.append(a)
                at += dur
                if i < len(lines) - 1:
                    parts.append(np.zeros(int(sr * pause), dtype=np.float32))
                    at += pause
        finally:
            _rest()
    pcm = (np.clip(np.concatenate(parts), -1, 1) * 32767).astype("<i2").tobytes()
    tmp = out.with_name("." + out.name)
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "-", "-ar", "48000", "-b:a", "192k", str(tmp)],
                       input=pcm, capture_output=True)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("запись голоса: " + r.stderr.decode("utf-8", "replace")[-200:])
    os.replace(tmp, out)
    return marks
