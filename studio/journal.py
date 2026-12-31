"""Журнал ошибок студии: что сломалось, когда, сколько раз и откуда ошибка. Хранится в томе, перезапуск его не стирает.

Одинаковые ошибки подряд не плодят строки: у записи растёт счётчик. Ключи и пароли в журнал не попадают.
Раз в 20 секунд студия оставляет «пульс» (память и текущая работа). Если она упала, при следующем запуске
журнал скажет, когда оборвался пульс, сколько тогда было памяти и что она делала."""
import json
import os
import re
import socket
import sqlite3
import threading
import time
import traceback
from pathlib import Path

KEEP, SAME = 2000, 6 * 3600         # строк в журнале; сколько секунд одинаковая ошибка считается той же
LOW_MB = 300                        # свободной памяти на сервере меньше — предупреждаем
LEVELS = ("error", "warn", "info")
SECRET = re.compile(r"KEY|TOKEN|SECRET|PASS")
STAGE = {"search": "Поиск", "summary": "Сводка", "script": "Сценарий", "images": "Кадры", "scenes": "Анимация",
         "voice": "Озвучка", "montage": "Монтаж", "autopilot": "Автопилот"}

# признак в тексте ошибки → (виновник, что делать); первый подходящий
CAUSES = [
    (r"name resolution|name or service|getaddrinfo|nodename nor servname|no address associated",
     "Сеть сервера: не находит адреса сайтов (DNS)", "Проверьте интернет и Tailscale на Asustor."),
    (r"\bMemoryError\b|cannot allocate memory|std::bad_alloc|failed to allocate|Killed\b|SIGKILL",
     "Память сервера", "Не хватило памяти. Не запускайте несколько тяжёлых этапов сразу."),
    (r"no space left|disk quota", "Диск сервера", "Кончилось место на Asustor."),
    (r"googleapis\.com/youtube|youtube", "YouTube", "Проверьте ключ и дневной лимит YouTube."),
    (r"hermes|:8642", "Hermes", "Проверьте контейнер hermes и лимит подписки ChatGPT."),
    (r"gemini|generativelanguage|nano.?banana|\bveo\b", "Gemini", "Проверьте ключ и дневной лимит Gemini."),
    (r"anthropic|claude", "Claude", "Проверьте ключ и баланс Claude."),
    (r"github", "GitHub", "Проверьте доступ к GitHub и SCRIPT_TOKEN."),
    (r"wikipedia|wikimedia|wikidata", "Википедия", "Обычно проходит само."),
    (r"edge-tts|speech\.platform", "Microsoft, голос", "Сервис голоса не ответил, повторите позже."),
    (r"kokoro|голос", "Голос студии", "Повторите озвучку."),
    (r"ffmpeg|ffprobe|moov atom|invalid data found", "Сборка видео (FFmpeg)", "Проверьте клипы и звук этого ролика."),
    (r"connecterror|connection refused|connection reset|timed? ?out|timeout|unreachable",
     "Сеть: сервис не ответил", "Обычно проходит само. Если повторяется, проверьте интернет."),
    (r"\b429\b|quota|rate limit|resource_exhausted", "Лимит сервиса", "Дождитесь обновления лимита."),
]


def cause(text: str) -> tuple[str, str]:
    for rx, who, tip in CAUSES:
        if re.search(rx, text, re.I):
            return who, tip
    return "Студия", ""


def clean(text) -> str:
    """Убирает ключи и пароли: значения из настроек, ключи в адресах, заголовки входа."""
    s = str(text)
    for k, v in os.environ.items():
        if SECRET.search(k) and len(v) >= 6:
            s = s.replace(v, "[скрыто]")
    s = re.sub(r"(?i)([?&](?:key|token|access_token|api_key|code|sig|signature)=)[^&\s'\"]+", r"\1[скрыто]", s)
    s = re.sub(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}", r"\1 [скрыто]", s)
    return re.sub(r"\b(AIza[\w-]{20,}|sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|ya29\.[\w-]+)", "[скрыто]", s)


def _kb(path: str, name: str) -> int:
    try:
        for ln in Path(path).read_text().splitlines():
            if ln.startswith(name + ":"):
                return int(ln.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0


def _box(*names: str) -> int:
    """Счётчик памяти контейнера в мегабайтах: новое и старое устройство Linux."""
    for n in names:
        try:
            return int(Path("/sys/fs/cgroup", n).read_text()) >> 20
        except (OSError, ValueError):
            continue
    return 0


def _cache() -> int:
    """Дисковый кэш контейнера, МБ. Linux отдаёт его по первой просьбе, поэтому занятой памятью не считаем."""
    for n in ("memory.stat", "memory/memory.stat"):
        try:
            d = dict(ln.split() for ln in Path("/sys/fs/cgroup", n).read_text().splitlines())
        except (OSError, ValueError):
            continue
        return (int(d.get("total_inactive_file", d.get("inactive_file", 0))) + int(d.get("total_active_file", d.get("active_file", 0)))) >> 20
    return 0


def memory() -> dict:
    """Мегабайты: свободно и всего на сервере; занято студией вместе со сборкой видео и её предел (0 — предела нет)."""
    total, limit = _kb("/proc/meminfo", "MemTotal") // 1024, _box("memory.max", "memory/memory.limit_in_bytes")
    return {"free": _kb("/proc/meminfo", "MemAvailable") // 1024, "total": total,
            "studio": max(0, _box("memory.current", "memory/memory.usage_in_bytes") - _cache()) or _kb("/proc/self/status", "VmRSS") // 1024,
            "limit": limit if limit < total else 0}


class Journal:
    def __init__(self, root: Path):
        self.db, self.pulse_file = Path(root) / "journal.db", Path(root) / ".pulse.json"
        self.lock, self.began, self.dns = threading.Lock(), time.time(), None
        with self._open() as c:
            c.execute("CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, first REAL, last REAL, n INTEGER, level TEXT,"
                      " src TEXT, who TEXT, tip TEXT, text TEXT, detail TEXT, pid TEXT, project TEXT)")

    def _open(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def write(self, level: str, src: str, text, detail: str = "", pid: str = "", project: str = "", who: str = "", tip: str = ""):
        """Никогда не падает: журнал не должен ломать работу."""
        try:
            text, detail = clean(text)[:600] or "без описания", clean(detail)[-6000:]
            if not who:
                who, tip = cause(text + "\n" + detail[-600:]) if level != "info" else ("Студия", "")
            now = time.time()
            with self.lock:
                c = self._open()
                try:
                    with c:
                        old = c.execute("SELECT id FROM log WHERE level=? AND src=? AND text=? AND pid=? AND last>? ORDER BY id DESC LIMIT 1",
                                        (level, src, text, pid, now - SAME)).fetchone()
                        if old:
                            c.execute("UPDATE log SET n=n+1, last=?, detail=? WHERE id=?", (now, detail, old["id"]))
                        else:
                            c.execute("INSERT INTO log(first,last,n,level,src,who,tip,text,detail,pid,project) VALUES(?,?,1,?,?,?,?,?,?,?,?)",
                                      (now, now, level, src, who, tip, text, detail, pid, project))
                            c.execute("DELETE FROM log WHERE id <= (SELECT MAX(id) FROM log) - ?", (KEEP,))
                finally:
                    c.close()
            if level != "info":
                print(f"[{src}] {text}", flush=True)
        except Exception as e:
            print(f"журнал не записан: {type(e).__name__}", flush=True)

    def error(self, src: str, e, pid: str = "", project: str = "", level: str = "error"):
        """Ошибка вместе с местом в коде, где она случилась."""
        exc = e if isinstance(e, BaseException) else None
        detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) if exc else ""
        self.write(level, src, (str(exc) or type(exc).__name__) if exc else e, detail, pid, project)

    def rows(self, level: str = "", limit: int = 200) -> list[dict]:
        with self.lock:
            c = self._open()
            try:
                q, a = ("WHERE level=?", [level]) if level in LEVELS else ("", [])
                return [dict(r) for r in c.execute(f"SELECT * FROM log {q} ORDER BY last DESC LIMIT ?", [*a, limit])]
            finally:
                c.close()

    # ---------- пульс ----------
    def _pulse(self, **kw):
        try:
            tmp = self.pulse_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"t": time.time(), "began": self.began, **memory(), **kw}, ensure_ascii=False), "utf-8")
            os.replace(tmp, self.pulse_file)
        except OSError:
            pass

    def start(self, version: str):
        """Запуск студии: если прошлый оборвался, записываем, что было перед этим."""
        try:
            old = json.loads(self.pulse_file.read_text("utf-8"))
        except (OSError, ValueError):
            old = {}
        if old and not old.get("stopped"):
            full = old.get("limit") and old.get("studio", 0) > .85 * old["limit"]
            low = full or old.get("free", 0) < LOW_MB
            self.write("error", "Студия", "Студия внезапно остановилась и запустилась заново",
                       f"Последний пульс: {time.strftime('%d.%m %H:%M:%S', time.gmtime(old.get('t', 0) + 5 * 3600))} по Алматы, "
                       f"проработала {max(0, old.get('t', 0) - old.get('began', 0)) / 60:.0f} мин\n"
                       f"Свободно на сервере: {old.get('free')} из {old.get('total')} МБ, студия занимала {old.get('studio')} МБ"
                       f"{' при пределе ' + str(old['limit']) + ' МБ' if old.get('limit') else ''}\n"
                       f"Чем была занята: {', '.join(old.get('busy') or []) or 'ничем'}",
                       who="Память сервера" if low else "Причина не ясна: смотрите подробности",
                       tip="Перед остановкой почти не было свободной памяти." if low else "Если повторяется, проверьте память и контейнер в Portainer.")
        self.write("info", "Студия", f"Студия запущена, версия {version}")
        self._pulse(busy=[])

    def beat(self, busy: list[str]):
        m = memory()
        self._pulse(busy=busy)
        if m["total"] and m["free"] < LOW_MB:
            self.write("warn", "Сервер", f"На сервере мало памяти: меньше {LOW_MB} МБ",
                       f"Свободно {m['free']} из {m['total']} МБ, студия занимает {m['studio']} МБ\nЧем занята: {', '.join(busy) or 'ничем'}",
                       who="Память сервера", tip="Посмотрите в Portainer, какой контейнер занял память.")

    def stop(self):
        self._pulse(stopped=True)

    def check_dns(self, host: str = "api.github.com") -> bool:
        """Находит ли сервер адреса сайтов. Пишем и поломку, и восстановление."""
        try:
            socket.getaddrinfo(host, 443)
            ok = True
        except OSError as e:
            ok = False
            self.write("error", "Сервер", "Сервер не находит адреса сайтов", f"{host}: {e}", who=CAUSES[0][1], tip=CAUSES[0][2])
        if ok and self.dns is False:
            self.write("info", "Сервер", "Адреса сайтов снова находятся")
        self.dns = ok
        return ok

    def health(self) -> dict:
        return {**memory(), "dns": self.dns, "began": self.began}
