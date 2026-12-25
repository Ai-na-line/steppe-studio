"""Доступ для программ-помощников (раскладчик клипов на компьютере) без пароля от панели.

Помощник просит доступ и показывает код, человек нажимает «Разрешить» в Studio, помощник получает свой ключ.
На сервере лежит только отпечаток ключа. Ключ открывает одно: список роликов и добавление новых клипов."""
import hashlib
import json
import secrets
import threading
import time
from pathlib import Path

ASK_TTL, MAX_ASKS = 600, 3
_asks: dict[str, dict] = {}          # отпечаток секрета → просьба; живёт в памяти
_lock = threading.RLock()


def _h(x: str) -> str:
    return hashlib.sha256(x.encode()).hexdigest()


def _file(root: Path) -> Path:
    return Path(root) / "helpers.json"


def _load(root: Path) -> dict:
    try:
        return json.loads(_file(root).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _save(root: Path, d: dict):
    tmp = _file(root).with_suffix(".part")
    tmp.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
    tmp.replace(_file(root))


def _fresh():
    for k in [k for k, a in _asks.items() if time.time() - a["t"] > ASK_TTL]:
        del _asks[k]


def ask(name: str) -> dict | None:
    """Просьба о доступе. None — уже ждут другие, пусть попробует позже."""
    with _lock:
        _fresh()
        if sum(a["state"] == "wait" for a in _asks.values()) >= MAX_ASKS:
            return None
        secret, code = secrets.token_urlsafe(32), f"{secrets.randbelow(10000):04d}"
        _asks[_h(secret)] = {"id": secrets.token_hex(4), "name": name, "code": code, "t": time.time(), "state": "wait"}
        return {"secret": secret, "code": code}


def claim(root: Path, secret: str) -> dict:
    """Помощник спрашивает, решил ли человек. Ключ выдаётся один раз."""
    with _lock:
        _fresh()
        a = _asks.get(_h(secret))
        if not a or a["state"] == "wait":
            return {"state": "wait" if a else "gone"}
        del _asks[_h(secret)]
        if a["state"] == "no":
            return {"state": "no"}
        key, d = secrets.token_urlsafe(32), _load(root)
        d[a["id"]] = {"name": a["name"], "hash": _h(key), "at": time.time()}
        _save(root, d)
        return {"state": "ok", "key": key}


def decide(hid: str, yes: bool) -> bool:
    with _lock:
        _fresh()
        a = next((a for a in _asks.values() if a["id"] == hid and a["state"] == "wait"), None)
        if a:
            a["state"] = "yes" if yes else "no"
        return bool(a)


def listing(root: Path) -> dict:
    with _lock:
        _fresh()
        return {"asks": [{k: a[k] for k in ("id", "name", "code")} for a in _asks.values() if a["state"] == "wait"],
                "helpers": [{"id": i, "name": h["name"], "at": h["at"]} for i, h in _load(root).items()]}


def who(root: Path, key: str) -> str | None:
    """Имя помощника по ключу."""
    mine = _h(key)
    return next((h["name"] for h in _load(root).values() if key and secrets.compare_digest(h["hash"], mine)), None)


def drop(root: Path, hid: str) -> bool:
    with _lock:
        d = _load(root)
        gone = d.pop(hid, None)
        if gone:
            _save(root, d)
        return bool(gone)
