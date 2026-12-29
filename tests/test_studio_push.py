"""Уведомления на телефон. Служба Google/Apple подменена, шифрование и подпись настоящие."""
import base64
import json
import os
import time

import pytest
import requests
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import ec

from studio import mobile, push
from tests.test_studio_v4 import studio  # noqa: F401

URL = "https://fcm.googleapis.com/fcm/send/abc"


def b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def claims_of(header, public):
    """Проверяет подпись студии так, как это делает служба уведомлений."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    parts = dict(x.strip().split("=", 1) for x in header.removeprefix("vapid ").split(","))
    assert parts["k"].rstrip("=") == public
    head, body, sign = parts["t"].split(".")
    raw = unb64(sign)
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(public))
    key.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
    return json.loads(unb64(body))


class Phone:
    def __init__(self, endpoint=URL):
        self.key, self.auth, self.endpoint = ec.generate_private_key(ec.SECP256R1()), os.urandom(16), endpoint
        pub = self.key.public_key().public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)
        self.sub = {"endpoint": endpoint, "keys": {"p256dh": b64(pub), "auth": b64(self.auth)}}

    def read(self, body):
        import http_ece
        return json.loads(http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version="aes128gcm"))


@pytest.fixture()
def service(monkeypatch):
    """Служба уведомлений: складывает запросы, код ответа можно поменять."""
    box = type("Box", (), {"code": 201, "got": []})()

    def post(url, data=None, headers=None, **kw):
        if isinstance(box.code, Exception):
            raise box.code
        box.got.append((url, data, dict(headers)))
        r = requests.Response()
        r.status_code, r._content = box.code, b""
        return r
    box.got = []
    monkeypatch.setattr(requests, "post", post)
    return box


def wait(cond):
    for _ in range(100):
        if cond():
            return True
        time.sleep(.05)
    return False


def test_encrypted_and_signed(tmp_path, service):
    p, phone = push.Push(tmp_path, lambda: "m"), Phone()
    assert p.add(phone.sub) and not p.add(phone.sub)
    assert p.send("Калка", "Нужно ваше решение", "/m/#aaaaaaaa/script", "aaaaaaaa") == []
    url, body, h = service.got[0]
    assert url == URL and "Калка".encode() not in body and h["topic" if "topic" in h else "Topic"] == "aaaaaaaa"
    assert phone.read(body) == {"title": "Калка", "body": "Нужно ваше решение", "url": "/m/#aaaaaaaa/script", "tag": "aaaaaaaa"}
    claims = claims_of(next(v for k, v in h.items() if k.lower() == "authorization"), p.public_key())
    assert claims["aud"] == "https://fcm.googleapis.com" and claims["sub"].startswith(("https:", "mailto:"))
    assert time.time() < claims["exp"] <= time.time() + 86400
    assert push.Push(tmp_path, lambda: "m").public_key() == p.public_key()      # ключ переживает перезапуск
    assert (tmp_path / ".push_key").stat().st_mode & 0o077 == 0


def test_dead_devices_and_password(tmp_path, service):
    mark = ["a"]
    p = push.Push(tmp_path, lambda: mark[0])
    p.add(Phone().sub)
    service.code = 500
    assert "500" in p.send("t", "b")[0] and len(p._load()) == 1
    service.code = requests.ConnectionError()
    assert "связи" in p.send("t", "b")[0] and len(p._load()) == 1
    service.code = 410
    assert p.send("t", "b") and not p._load()       # программу удалили с телефона
    service.code = 201
    p.add(Phone().sub)
    mark[0] = "b"                                   # сменили пароль
    n = len(service.got)
    assert p.send("t", "b") == [] and len(service.got) == n
    for i in range(push.DEVICES + 5):
        p.add(Phone(f"{URL}{i}").sub)
    assert len(p._load()) == push.DEVICES
    (tmp_path / ".push_devices.json").write_text("{обрыв")
    assert p.send("t", "b") == []


def test_only_real_services():
    for good in (URL, "https://web.push.apple.com/x", "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-par02p.notify.windows.com/w/?token=x"):
        assert push.good_endpoint(good), good
    for bad in ("http://fcm.googleapis.com/x", "https://192.168.10.241:8642/", "https://evilfcm.googleapis.com.evil.io/", "https://notpush.apple.com/x",
                "https://fcm.googleapis.com:8443/x", "https://fcm.googleapis.com@10.0.0.1/", "https://[bad/", "", "file:///etc/passwd"):
        assert not push.good_endpoint(bad), bad


def test_autopilot_tells_the_phone(studio, service, monkeypatch):
    app, c, tmp = studio
    monkeypatch.setattr(app, "PUSH", push.Push(tmp, lambda: app.MOBILE.mark()))
    phone = Phone()
    assert c.get("/api/mobile/push").json()["key"] == app.PUSH.public_key()
    assert c.post("/api/mobile/push", json={**phone.sub, "endpoint": "https://192.168.10.241/x"}).status_code == 400
    assert c.post("/api/mobile/push", json={**phone.sub, "keys": {"p256dh": "x", "auth": "y"}}).status_code == 422
    service.code = 403
    r = c.post("/api/mobile/push", json={**phone.sub, "test": True})
    assert r.status_code == 502 and "403" in r.json()["detail"] and not app.PUSH._load()
    service.code = 201
    assert c.post("/api/mobile/push", json={**phone.sub, "test": True}).status_code == 200
    assert "включены" in phone.read(service.got[-1][1])["body"]
    assert c.post("/api/mobile/push", json=phone.sub).status_code == 200    # повторная сверка молчит
    n = len(service.got)

    pid = c.post("/api/projects", json={"name": "Калка", "query": "Kalka"}).json()["id"]
    c.post(f"/api/projects/{pid}/autopilot", json={"minutes": 2, "approve": True, "maps": False})
    assert wait(lambda: len(service.got) > n)
    assert phone.read(service.got[-1][1]) == {"title": "Калка", "body": "Нужно ваше решение: прочитайте и утвердите сценарий",
                                              "url": f"/m/#{pid}/script", "tag": pid}
    n = len(service.got)
    c.post(f"/api/projects/{pid}/summary")          # короткий ручной этап: молчим
    time.sleep(.3)
    assert len(service.got) == n
    monkeypatch.setattr(app, "LONG_JOB", 0)         # долгий ручной этап: уведомляем
    c.post(f"/api/projects/{pid}/summary")
    assert wait(lambda: len(service.got) > n) and phone.read(service.got[-1][1])["body"].startswith("Сводка: ")

    n = len(service.got)                            # перезапуск посреди работы
    app.mutate(pid, lambda p: p.update(autopilot={"state": "running", "msg": "x"}))
    app._recover_after_restart()                    # студия продолжит сама: молчим
    time.sleep(.3)
    assert len(service.got) == n and app.load(pid)["autopilot"]["retry_at"]
    app.mutate(pid, lambda p: p.update(autopilot={"state": "running", "msg": "x"}, auto_tries=9))
    app._recover_after_restart()                    # попытки кончились: говорим
    assert wait(lambda: len(service.got) > n) and "прервано перезапуском" in phone.read(service.got[-1][1])["body"]
    assert c.request("DELETE", "/api/mobile/push", json={"endpoint": URL}).status_code == 200 and not app.PUSH._load()


def test_notes():
    p = {"id": "aaaaaaaa", "name": "N", "status": {"montage": {"state": "done", "msg": "готово: en"}, "voice": {"state": "running"}}}
    for a, tab in (({"state": "waiting", "msg": "ждёт вас: x", "need": "money"}, "now"), ({"state": "waiting", "msg": "x", "need": "frames"}, "frames"),
                   ({"state": "done", "msg": "x"}, "video"), ({"state": "error", "msg": "остановлен: x"}, "now")):
        assert push.autopilot_note({**p, "autopilot": a})[2] == "/m/#aaaaaaaa/" + tab
    assert push.autopilot_note(p) is None and push.stage_note(p, "voice") is None and push.stage_note(p, "autopilot") is None
    p["status"]["scenes"] = {"state": "done", "msg": "ролик на YouTube, замечаний: 1"}
    assert push.stage_note(p, "scenes")[1] == "Ролик на YouTube, замечаний: 1"
    assert push.stage_note(p, "montage") == ("N", "Монтаж: готово: en", "/m/#aaaaaaaa/video")


def test_password_mark(tmp_path):
    a, b = mobile.Sessions(tmp_path, "admin", "a"), mobile.Sessions(tmp_path, "admin", "b")
    assert a.mark() == a.mark() != b.mark() and not a.valid("push." + a.mark())
