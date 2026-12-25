"""Публикация на YouTube: вход, описание с главами, переводы названий, субтитры, обложка, комментарий.

Работает через официальный YouTube Data API, бесплатно: до 100 загрузок в день, остальное из общей квоты 10 000.
Ключи входа лежат в /data/youtube.json: эта папка наружу не отдаётся. Без нажатия человека ничего не публикуется."""
import base64
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
BACK = "http://127.0.0.1:8765"       # сюда Google вернёт браузер; страница не откроется, человек копирует её адрес
CHUNK = 8 * 1024 * 1024              # кратно 256 КБ: требование YouTube
# код: (язык для переводчика, подпись на экране)
LANGS = {
    "en": ("English", "английский"), "es": ("Español", "испанский"), "pt": ("Português (Brasil)", "португальский"),
    "hi": ("हिन्दी", "хинди"), "ar": ("العربية", "арабский"), "id": ("Bahasa Indonesia", "индонезийский"),
    "fr": ("Français", "французский"), "de": ("Deutsch", "немецкий"), "ja": ("日本語", "японский"),
    "ko": ("한국어", "корейский"), "tr": ("Türkçe", "турецкий"), "ru": ("Русский", "русский"),
    "kk": ("Қазақша", "казахский"), "hu": ("Magyar", "венгерский"),
}
CTA = {"en": ("Subscribe and hit the bell so you don't miss the next story.", "Visuals and narration were created with the help of AI. The facts are checked against the sources below."),
       "ru": ("Подпишитесь и нажмите на колокольчик, чтобы не пропустить следующую историю.", "Изображение и голос созданы с помощью ИИ. Факты сверены с источниками ниже.")}


class Refused(Exception):
    """YouTube не принял запрос; текст уже понятен человеку."""
    def __init__(self, text: str, reason: str = ""):
        super().__init__(text)
        self.reason = reason


# ---------- вход ----------
def _file(root: Path) -> Path:
    return Path(root) / "youtube.json"


def load(root: Path) -> dict:
    try:
        return json.loads(_file(root).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save(root: Path, d: dict):
    tmp = _file(root).with_suffix(".part")
    tmp.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
    tmp.chmod(0o600)
    tmp.replace(_file(root))


def state(root: Path) -> dict:
    """Что видно на экране. Самих ключей здесь нет."""
    d = load(root)
    return {"client": bool(d.get("client_id") and d.get("client_secret")), "channel": d.get("channel") if d.get("refresh") else None}


def start(root: Path) -> str:
    d = load(root)
    if not d.get("client_id"):
        raise Refused("Сначала впишите Client ID и Client secret")
    d["verifier"], d["state"] = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    save(root, d)
    ch = base64.urlsafe_b64encode(hashlib.sha256(d["verifier"].encode()).digest()).rstrip(b"=").decode()
    return AUTH + "?" + urlencode({
        "client_id": d["client_id"], "redirect_uri": BACK, "response_type": "code", "scope": SCOPE, "state": d["state"],
        "access_type": "offline", "prompt": "consent select_account", "code_challenge": ch, "code_challenge_method": "S256"})


def _token(c: httpx.Client, d: dict, **kw) -> dict:
    r = c.post(TOKEN, data={"client_id": d["client_id"], "client_secret": d["client_secret"], **kw})
    if r.status_code != 200:
        why = (r.json() if "json" in r.headers.get("content-type", "") else {}).get("error", r.status_code)
        if why == "invalid_grant":
            raise Refused("Вход в YouTube устарел. Нажмите «Подключить канал» ещё раз. Если это повторяется каждую неделю, "
                          "переведите приложение в Google Cloud из Testing в Production.", "auth")
        raise Refused(f"Google не принял вход: {why}. Проверьте Client ID и Client secret.", "auth")
    return r.json()


def finish(root: Path, address: str) -> dict:
    """Человек вставил адрес страницы, на которую его вернул Google."""
    d, q = load(root), parse_qs(urlparse(address.strip()).query)
    if q.get("error"):
        raise Refused("Доступ не разрешён: " + q["error"][0])
    code, st = (q.get("code") or [""])[0], (q.get("state") or [""])[0]
    if not code or not d.get("state") or not secrets.compare_digest(st.encode(), d["state"].encode()):
        raise Refused("Это не тот адрес. Скопируйте строку целиком, она начинается с " + BACK)
    with httpx.Client(timeout=30) as c:
        t = _token(c, d, code=code, grant_type="authorization_code", redirect_uri=BACK, code_verifier=d["verifier"])
        if not t.get("refresh_token"):
            raise Refused("Google не выдал постоянный доступ. Повторите вход.")
        r = c.get(f"{API}/channels", params={"part": "snippet", "mine": "true"}, headers={"Authorization": "Bearer " + t["access_token"]})
        check(r)
        items = r.json().get("items") or []
        if not items:
            raise Refused("У этого аккаунта нет канала YouTube. Войдите тем аккаунтом, где есть канал.")
    d = {**load(root), "refresh": t["refresh_token"], "channel": {"id": items[0]["id"], "title": items[0]["snippet"]["title"]}}
    d.pop("verifier", None)
    d.pop("state", None)
    save(root, d)
    return d["channel"]


WHY = {
    "quotaExceeded": "закончилась дневная квота YouTube, она обновится в полночь по Калифорнии. Нажмите «Обновить на YouTube» завтра, сделанное не повторится",
    "uploadLimitExceeded": "канал исчерпал дневной лимит загрузок",
    "youtubeSignupRequired": "у этого аккаунта нет канала YouTube",
    "accessNotConfigured": "в проекте Google Cloud не включён YouTube Data API v3",
    "insufficientPermissions": "при входе не поставлена галочка доступа к YouTube, подключите канал ещё раз",
}


def check(r: httpx.Response):
    if r.status_code < 400:
        return
    try:
        e = r.json()["error"]
        reason, msg = (e.get("errors") or [{}])[0].get("reason", ""), re.sub(r"<[^>]+>", "", e.get("message", ""))
    except (ValueError, KeyError, AttributeError, TypeError, IndexError):
        reason, msg = "", ""
    raise Refused(WHY.get(reason) or f"YouTube ответил кодом {r.status_code}. {msg[:200]}".strip(), reason)


# ---------- тексты ----------
def clean(t: str) -> str:
    return re.sub(r"[<>]", "", str(t or "")).strip()       # YouTube не принимает угловые скобки


def short(t: str, n: int) -> str:
    t = re.sub(r"\s+", " ", clean(t))
    return t if len(t) <= n else (t[:n - 1].rsplit(" ", 1)[0] if " " in t[:n - 1] else t[:n - 1]).rstrip(" ,.;:—-") + "…"


def tags(items: list) -> list:
    """Общая длина до 500 знаков; тег с пробелом YouTube считает вместе с кавычками."""
    out, seen, n = [], set(), 0
    for t in items:
        t = re.sub(r"[,<>\"#]", "", str(t)).strip()
        size = len(t) + (2 if " " in t else 0) + 1
        if t and t.lower() not in seen and len(t) <= 100 and n + size <= 480:
            out.append(t)
            seen.add(t.lower())
            n += size
    return out


def hashtags(items: list) -> list:
    out = [re.sub(r"[^\w]", "", str(t)) for t in items]
    return ["#" + t for t in dict.fromkeys(out) if t][:3]


def pieces(seo: dict, chs: list, lang: str) -> dict:
    """Всё, что видит зритель под роликом, на языке ролика. Эти же строки потом переводятся."""
    names = {c["chapter"]: c["title"] for c in seo.get("chapters", [])}
    more, ai = CTA.get(lang, CTA["en"])
    return {"title": short(seo["titles"][0], 100), "text": [clean(x) for x in seo["description"].split("\n") if x.strip()],
            "ask": short(seo.get("pinned_comment", ""), 400), "more": more, "ai": ai,
            "chapters": [clean(names.get(c["chapter"], c["chapter"])) for c in chs]}


def flat(x: dict) -> list:
    return [x["title"], x["ask"], x["more"], x["ai"], *x["text"], *x["chapters"]]


def unflat(ls: list, like: dict) -> dict:
    n = 4 + len(like["text"])
    return {"title": short(ls[0], 100), "ask": ls[1], "more": ls[2], "ai": ls[3], "text": ls[4:n], "chapters": ls[n:]}


def description(x: dict, chs: list, marks: list, sources: str = "") -> str:
    """Главное сверху: первые строки видны без кнопки «ещё». Лимит YouTube — 5000 байт, лишнее режется с источников."""
    head = "\n\n".join([*x["text"], x["more"]])
    if len(chs) >= 3:
        head += "\n\n" + "\n".join(f"{c['time']} {t}" for c, t in zip(chs, x["chapters"]))
    tail = "\n\n" + x["ai"] + ("\n\n" + " ".join(marks) if marks else "")
    room = 4900 - len((head + tail).encode())
    src = ""
    for ln in clean(sources).splitlines():
        if len((src + "\n" + ln).encode()) > room - 4:
            break
        src += "\n" + ln
    out = head + "\n\n" + x["ai"] + ("\n\n" + src.strip() if src.strip() else "") + ("\n\n" + " ".join(marks) if marks else "")
    while len(out.encode()) > 5000:
        out = out[:-20]
    return clean(out)


def body(title: str, text: str, tag_list: list, lang: str, local: dict, privacy: str, at: str = "", ai: bool = True) -> dict:
    st = {"privacyStatus": "private" if privacy == "schedule" else privacy, "selfDeclaredMadeForKids": False,
          "containsSyntheticMedia": ai, "embeddable": True, "license": "youtube"}
    if privacy == "schedule":
        st["publishAt"] = at
    return {"snippet": {"title": title, "description": text, "tags": tag_list, "categoryId": "27",      # 27 — образование
                        "defaultLanguage": lang, "defaultAudioLanguage": lang},
            "status": st, "localizations": {lang: {"title": title, "description": text}, **local}}


# ---------- отправка ----------
class Tube:
    def __init__(self, root: Path):
        self.d = load(root)
        if not self.d.get("refresh"):
            raise Refused("Канал YouTube не подключён")
        self.c, self.until = httpx.Client(timeout=httpx.Timeout(60, read=300, write=300)), 0

    def _head(self) -> dict:
        if time.time() > self.until:
            t = _token(self.c, self.d, refresh_token=self.d["refresh"], grant_type="refresh_token")
            self.key, self.until = t["access_token"], time.time() + t.get("expires_in", 3600) - 120
        return {"Authorization": "Bearer " + self.key}

    def call(self, method: str, url: str, headers: dict | None = None, **kw) -> httpx.Response:
        r = self.c.request(method, url, headers={**self._head(), **(headers or {})}, **kw)
        check(r)
        return r

    def video(self, meta: dict, file: Path, tell=lambda pct: None, pause: float = 3) -> str:
        """Загрузка частями. Оборвалась связь — спрашиваем, сколько дошло, и продолжаем с этого места."""
        size = file.stat().st_size
        r = self.call("POST", f"{UPLOAD}/videos", params={"uploadType": "resumable", "part": "snippet,status,localizations"}, json=meta,
                      headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"})
        url, at, bad = r.headers["location"], 0, 0
        with open(file, "rb") as f:
            while True:
                f.seek(at)
                part = f.read(CHUNK) if not bad else b""
                rng = f"bytes {at}-{at + len(part) - 1}/{size}" if part else f"bytes */{size}"
                try:
                    r = self.c.put(url, content=part, headers={**self._head(), "Content-Range": rng})
                except httpx.HTTPError:
                    r = None
                if r is None or r.status_code >= 500:
                    bad += 1
                    if bad > 8:
                        raise Refused("Связь с YouTube обрывается, ролик не загружен. Попробуйте позже.")
                    time.sleep(pause * bad)
                    continue
                if r.status_code == 308:
                    got = re.search(r"-(\d+)$", r.headers.get("range", ""))
                    at, bad = int(got[1]) + 1 if got else 0, 0
                    tell(round(at / size * 100))
                    continue
                check(r)
                return r.json()["id"]

    def update(self, vid: str, meta: dict):
        self.call("PUT", f"{API}/videos", params={"part": "snippet,status,localizations"}, json={"id": vid, **meta})

    def privacy(self, vid: str) -> dict | None:
        """Как ролик виден сейчас: человек мог поменять это в YouTube Studio."""
        items = self.call("GET", f"{API}/videos", params={"part": "status", "id": vid}).json().get("items") or []
        return items[0]["status"] if items else None

    def cover(self, vid: str, jpg: Path):
        self.call("POST", f"{UPLOAD}/thumbnails/set", params={"videoId": vid, "uploadType": "media"}, content=jpg.read_bytes(),
                  headers={"Content-Type": "image/jpeg"})

    def subs(self, vid: str, lang: str, srt: str):
        mark = secrets.token_hex(12)
        meta = json.dumps({"snippet": {"videoId": vid, "language": lang, "name": "", "isDraft": False}})
        data = (f"--{mark}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
                f"--{mark}\r\nContent-Type: application/octet-stream\r\n\r\n{srt}\r\n--{mark}--\r\n").encode()
        self.call("POST", f"{UPLOAD}/captions", params={"uploadType": "multipart", "part": "snippet"}, content=data,
                  headers={"Content-Type": f"multipart/related; boundary={mark}"})

    def comment(self, vid: str, text: str) -> str:
        r = self.call("POST", f"{API}/commentThreads", params={"part": "snippet"}, json={
            "snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": text}}}})
        return r.json()["id"]
