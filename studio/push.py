"""Уведомления на телефон (Web Push): студия → служба Google, Apple, Mozilla или Microsoft → телефон.
Текст зашифрован ключом телефона, служба его не видит. Аккаунты и платные сервисы не нужны."""
import base64
import json
import os
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

# Кто отправляет: этого поля требует Apple. Почта (mailto:…) или адрес сайта (https://…)
CONTACT = os.getenv("PUSH_CONTACT", "").strip() or "https://example.com"
DEVICES = 20
TTL = 86400         # телефон был выключен: служба хранит уведомление сутки
# Отправляем только настоящим службам уведомлений, а не по любому адресу
SERVICES = ("fcm.googleapis.com", ".google.com", ".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")


def good_endpoint(url: str) -> bool:
    try:
        u = urlparse(url)
        host = (u.hostname or "").lower()
        return u.scheme == "https" and u.port in (None, 443) and not u.username and any(
            host == s or s.startswith(".") and host.endswith(s) for s in SERVICES)
    except ValueError:
        return False


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Push:
    """Ключ студии и список телефонов. mark() — метка пароля: сменили пароль — старые телефоны отключены."""

    def __init__(self, root: Path, mark):
        self.key, self.subs, self.mark = root / ".push_key", root / ".push_devices.json", mark
        self.lock = threading.RLock()

    def _save(self, f: Path, text: str):
        tmp = f.with_name(f"{f.name}.{uuid.uuid4().hex}")
        tmp.touch(0o600)
        tmp.write_text(text, "utf-8")
        os.replace(tmp, f)

    def _vapid(self):
        from cryptography.hazmat.primitives import serialization as ser
        from py_vapid import Vapid02
        with self.lock:
            if not self.key.exists():
                v = Vapid02()
                v.generate_keys()
                raw = v.private_key.private_numbers().private_value.to_bytes(32, "big")
                self._save(self.key, _b64(raw))
            v = Vapid02.from_raw(self.key.read_text("utf-8").strip().encode())
        return v, _b64(v.public_key.public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint))

    def public_key(self) -> str:
        return self._vapid()[1]

    def _load(self) -> list[dict]:
        try:
            rows = json.loads(self.subs.read_text("utf-8"))
        except (OSError, ValueError):
            return []
        mark = self.mark()
        return [r for r in rows if r.get("mark") == mark]

    def add(self, sub: dict) -> bool:
        """Запоминает телефон. True — телефон новый."""
        with self.lock:
            rows = self._load()
            new = all(r["endpoint"] != sub["endpoint"] for r in rows)
            rows = [r for r in rows if r["endpoint"] != sub["endpoint"]] + [{**sub, "mark": self.mark(), "t": int(time.time())}]
            self._save(self.subs, json.dumps(rows[-DEVICES:]))
            return new

    def drop(self, endpoint: str):
        with self.lock:
            rows = self._load()
            left = [r for r in rows if r["endpoint"] != endpoint]
            if len(left) != len(rows):
                self._save(self.subs, json.dumps(left))

    def _send(self, sub: dict, msg: dict) -> str:
        """Пустая строка — отправлено, иначе причина."""
        import requests
        from pywebpush import WebPushException, webpush
        try:
            webpush({"endpoint": sub["endpoint"], "keys": sub["keys"]}, json.dumps(msg, ensure_ascii=False), self._vapid()[0],
                    {"sub": CONTACT}, timeout=15, ttl=TTL, headers={"Urgency": "high", "Topic": msg["tag"]})
            return ""
        except WebPushException as e:
            code = getattr(e.response, "status_code", 0)
            if code in (404, 410):      # программу удалили или уведомления выключили
                self.drop(sub["endpoint"])
            return f"служба уведомлений ответила {code}" if code else "не удалось подготовить уведомление"
        except requests.RequestException:
            return "нет связи со службой уведомлений: проверьте интернет на сервере студии"
        except ValueError:
            self.drop(sub["endpoint"])
            return "телефон прислал неверный ключ"

    def send(self, title: str, body: str, url: str = "/m/", tag: str = "studio", only: str = "") -> list[str]:
        """Рассылает всем телефонам (или одному). Возвращает причины неудач; никогда не падает."""
        msg = {"title": title[:120], "body": body[:300], "url": url, "tag": tag}
        errors = []
        for sub in self._load():
            if only and sub["endpoint"] != only:
                continue
            try:
                why = self._send(sub, msg)
            except Exception as e:
                why = type(e).__name__
            if why:
                errors.append(why)
        return errors


TABS = {"script": "script", "facts": "script", "frames": "frames", "images": "frames"}


def autopilot_note(p: dict) -> tuple[str, str, str] | None:
    """Чем закончил автопилот → (заголовок, текст, адрес) или None, если говорить не о чем."""
    a, base = p.get("autopilot") or {}, f"/m/#{p['id']}"
    msg = a.get("msg", "")
    if a.get("state") == "waiting":
        text = msg.removeprefix("ждёт вас: ")
        return p["name"], "Нужно ваше решение: " + text, f"{base}/{TABS.get(a.get('need'), 'now')}"
    if a.get("state") == "done":
        return p["name"], "Видео готово. Можно смотреть.", base + "/video"
    if a.get("state") == "error" and not a.get("retry_at"):     # назначена новая попытка — телефон не тревожим
        return p["name"], "Работа остановилась: " + msg.removeprefix("остановлен: ").removeprefix("ошибка: "), base + "/now"
    return None


STAGE = {"search": ("Поиск", "now"), "summary": ("Сводка", "now"), "script": ("Сценарий", "script"), "images": ("Кадры", "frames"),
         "scenes": ("Анимация", "now"), "voice": ("Озвучка", "now"), "montage": ("Монтаж", "video")}


def stage_note(p: dict, stage: str) -> tuple[str, str, str] | None:
    s = p["status"].get(stage) or {}
    if stage not in STAGE or s.get("state") not in ("done", "waiting", "error"):
        return None
    name, tab = STAGE[stage]
    bad = s["state"] == "error"
    msg = s.get("msg") or "готово"
    text = "Ролик на YouTube" + msg.removeprefix("ролик на YouTube") if msg.startswith("ролик на YouTube") else f"{name}: {'ошибка. ' if bad else ''}{msg}"
    return p["name"], text, f"/m/#{p['id']}/{'now' if bad else tab}"
