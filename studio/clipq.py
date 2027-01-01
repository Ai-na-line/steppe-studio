"""Очередь клипов: одна на все ролики. Какую сцену оживлять следующей, кто её взял, что вышло и когда вернётся лимит.

Сама очередь никуда не ходит и ничего не генерирует: клипы делает помощник в чате Gemini, здесь только порядок и счёт.
Список сцен каждый раз собирается из проектов, поэтому новый ролик с утверждённым сценарием встаёт в очередь сам,
а сцена с готовым клипом сама из неё уходит. Хранятся только пометки: data/clip-queue.json."""
import copy
import json
import os
import re
import threading
import time
from pathlib import Path

LEASE = 40 * 60                     # взял сцену и пропал: через столько секунд она снова свободна
REFUSALS, ERRORS = 2, 4             # после стольких отказов или ошибок сцену больше не предлагаем
DAY = 5 * 3600                      # дни считаем по Алматы
WHY = {"refused": "Gemini отказал", "error": "ошибка Gemini", "skip": "пропущена"}


def day(t: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime((time.time() if t is None else t) + DAY))


def _text(v, size: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:size]


class ClipQueue:
    def __init__(self, root: Path):
        self.file, self.lock = Path(root) / "clip-queue.json", threading.RLock()

    def _load(self) -> dict:
        try:
            d = json.loads(self.file.read_text("utf-8"))
        except FileNotFoundError:
            d = {}
        except ValueError:          # файл испорчен: откладываем его в сторону, очередь начинается с чистых пометок
            os.replace(self.file, self.file.with_suffix(".bad"))
            d = {}
        return {k: d.get(k) or {} for k in ("marks", "accounts", "projects")}

    def _save(self, d: dict):
        tmp = self.file.with_suffix(".part")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, self.file)

    # ---------- чтение ----------
    def view(self, films: list[dict], now: float | None = None) -> dict:
        """films: [{id, name, ready, total, have: [ключи с клипом], scenes: [{key, n, score, ...}]}], в порядке важности."""
        now = now or time.time()
        with self.lock:
            d = self._load()
            before = copy.deepcopy(d)
            self._settle(d, films, now)
            if d != before:
                self._save(d)
        out, line = [], []
        for rank, f in enumerate(films):
            marks = {k.split("/")[1]: m for k, m in d["marks"].items() if k.startswith(f["id"] + "/")}
            on = d["projects"].get(f["id"], f["ready"])
            bad = [{"key": c["key"], "n": c["n"], "why": self._why(m)} for c in f["scenes"] if (m := marks.get(c["key"])) and self._out(m)]
            gone = {b["key"] for b in bad}
            left = [c for c in f["scenes"] if c["key"] not in gone]
            out.append({"id": f["id"], "name": f["name"], "on": on, "ready": f["ready"], "total": f["total"], "have": len(f["have"]),
                        "left": len(left), "bad": bad})
            for c in left if on else []:
                m = marks.get(c["key"]) or {}
                tries = m.get("refused", 0) + m.get("error", 0)
                line.append({**c, "project": f["id"], "film": f["name"], "tries": tries, "note": m.get("note", ""),
                             "by": m["by"] if m.get("until", 0) > now else "", "_o": (tries > 0, c["score"] < 2, rank, -c["score"], c["key"])})
        line.sort(key=lambda c: c.pop("_o"))
        today = day(now)
        accounts = [{"name": n, "back": a["back"] if a.get("back", 0) > now else 0, "stop": a.get("stop", ""), "today": (a.get("made") or {}).get(today, 0)}
                    for n, a in sorted(d["accounts"].items())]
        return {"now": now, "films": out, "line": line, "left": len(line), "accounts": accounts, "today": sum(a["today"] for a in accounts),
                "pace": self._pace(d, today)}

    @staticmethod
    def _pace(d: dict, today: str) -> int:
        """Клипов в день: среднее по последним семи дням, когда клипы делались. Сегодняшний день ещё не кончился, его берём, только если других нет."""
        days: dict[str, int] = {}
        for a in d["accounts"].values():
            for k, n in (a.get("made") or {}).items():
                days[k] = days.get(k, 0) + n
        last = [days[k] for k in sorted(k for k in days if k != today)[-7:]] or [days[today]] if days else []
        return round(sum(last) / len(last)) if last else 0

    @staticmethod
    def _out(m: dict) -> bool:
        return bool(m.get("skip")) or m.get("refused", 0) >= REFUSALS or m.get("error", 0) >= ERRORS

    @staticmethod
    def _why(m: dict) -> str:
        kind = "skip" if m.get("skip") else "refused" if m.get("refused", 0) >= REFUSALS else "error"
        return WHY[kind] + (f": {m['note']}" if m.get("note") else "")

    @staticmethod
    def _settle(d: dict, films: list[dict], now: float):
        """Клип появился — засчитать его тому, кто брал сцену, и убрать пометку. Ролик удалён — забыть его пометки."""
        have = {f["id"]: set(f["have"]) for f in films}
        for k in list(d["marks"]):
            pid, key = k.split("/")
            if pid in have and key not in have[pid]:
                continue
            m = d["marks"].pop(k)
            if pid in have and m.get("by"):
                made = d["accounts"].setdefault(m["by"], {}).setdefault("made", {})
                made[day(now)] = made.get(day(now), 0) + 1
                for old in sorted(made)[:-30]:
                    del made[old]
        d["projects"] = {k: v for k, v in d["projects"].items() if k in have}

    # ---------- изменения ----------
    def take(self, films: list[dict], account: str) -> dict:
        """Следующая свободная сцена для этого аккаунта. Одну сцену двоим не отдаёт; невзятую вовремя возвращает в очередь."""
        account, now = _text(account, 60), time.time()
        with self.lock:
            v = self.view(films, now)
            a = next((a for a in v["accounts"] if a["name"] == account), None)
            if a and a["stop"]:
                return {"scene": None, "why": "stop", "text": a["stop"]}
            if a and a["back"]:
                return {"scene": None, "why": "limit", "back": a["back"]}
            mine = next((c for c in v["line"] if c["by"] == account), None)      # уже взял и не закончил: отдаём ту же
            c = mine or next((c for c in v["line"] if not c["by"]), None)
            if not c:
                return {"scene": None, "why": "empty"}
            d = self._load()
            d["marks"].setdefault(f"{c['project']}/{c['key']}", {}).update(by=account, until=now + LEASE)
            d["accounts"].setdefault(account, {})
            self._save(d)
            return {"scene": {**c, "by": account}}

    def mark(self, pid: str, key: str, what: str, note: str = ""):
        """refused, error — попытка не удалась; skip — не делать; free — отпустить; back — начать сцену заново."""
        with self.lock:
            d = self._load()
            m = d["marks"].setdefault(f"{pid}/{key}", {})
            m.pop("until", None)
            m.pop("by", None)
            if what == "back":
                m.clear()
            elif what == "skip":
                m["skip"] = True
            elif what in ("refused", "error"):
                m[what] = m.get(what, 0) + 1
            if note and what not in ("back", "free"):
                m["note"] = _text(note, 200)
            if not m:
                del d["marks"][f"{pid}/{key}"]
            self._save(d)

    def account(self, name: str, back: float = 0, stop: str = ""):
        """Когда вернётся бесплатный лимит; stop — аккаунт ждёт человека (вход, условия, предупреждение Google)."""
        with self.lock:
            d = self._load()
            d["accounts"].setdefault(_text(name, 60), {}).update(back=back, stop=_text(stop, 200))
            self._save(d)

    def film(self, pid: str, on: bool):
        with self.lock:
            d = self._load()
            d["projects"][pid] = on
            self._save(d)
