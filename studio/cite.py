"""Дословные цитаты из первоисточников: чьи слова, какой труд, книга и глава, перевод, ссылка.

Программа сама открывает текст книги по ссылке и ищет в нём цитату слово в слово. Не нашла — цитата «не проверена»,
и ролик с ней не собирается. Человек может сверить её по бумажной книге сам и написать, по какой."""
import html
import re
from urllib.parse import urljoin, urlparse

import httpx

from .facts import STOP, flat
from .smart import S, _obj, fp

FIELDS = {"text": 600, "author": 60, "work": 120, "place": 60, "translator": 80, "url": 400}
# Только открытые библиотеки: сервер стоит в домашней сети и не должен ходить по любым адресам
HOSTS = ("gutenberg.org", "wikisource.org", "penelope.uchicago.edu", "depts.washington.edu", "perseus.tufts.edu", "vostlit.info")
LIMIT = 8_000_000
AGENT = f"quote-check/1.0 httpx/{httpx.__version__}"
# Полные тексты со свободными переводами
BOOKS = [
    {"id": "herodotus1", "author": "Herodotus", "work": "The Histories, books I–IV", "translator": "G. C. Macaulay",
     "url": "https://www.gutenberg.org/cache/epub/2707/pg2707.txt", "about": "скифы, саки и массагеты, персы, Египет"},
    {"id": "herodotus2", "author": "Herodotus", "work": "The Histories, books V–IX", "translator": "G. C. Macaulay",
     "url": "https://www.gutenberg.org/cache/epub/2456/pg2456.txt", "about": "греко-персидские войны"},
    {"id": "rubruck", "author": "William of Rubruck", "work": "Journey to the Eastern Parts of the World, 1253–55", "translator": "W. W. Rockhill",
     "url": "https://depts.washington.edu/silkroad/texts/rubruck.html", "about": "монголы при Мункэ, Каракорум, быт степи"},
]
FIND_SCHEMA = _obj({"text": S, "place": S, "why": S})
FIND_PROMPT = """Ты — редактор исторического канала. Ниже сцена и отрывки из первоисточника: {author}, {work}.
Выбери одну цитату, которая прямо относится к сцене и сильно прозвучит вслух: 6-30 слов ПОДРЯД из одного отрывка, законченная мысль.
text — СЛОВО В СЛОВО, как в отрывке: ничего не менять, не сокращать, не исправлять. Не бери вставки в квадратных скобках и места, где внутри фразы стоит номер сноски.
place — книга и глава, ТОЛЬКО если их видно в начале отрывка (например "I, 127"), иначе пусто.
why — по-русски, коротко: чем цитата помогает сцене. Если подходящей цитаты нет, верни пустой text.
Верни JSON: {{"text": "...", "place": "...", "why": "..."}}
{again}
СЦЕНА:
{scene}

ОТРЫВКИ:
{passages}
"""


def clean(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("цитата должна быть объектом")
    out = {k: re.sub(r"\s+", " ", str(raw.get(k) or "")).strip()[:n] for k, n in FIELDS.items()}
    out["text"] = out["text"].strip("\"“”«» ")
    if len(re.sub(r"\s+", " ", str(raw.get("text") or "")).strip()) > FIELDS["text"]:
        raise ValueError(f"цитата длиннее {FIELDS['text']} знаков: возьмите короче")
    if len(flat(out["text"]).split()) < 4:
        raise ValueError("в цитате нужно хотя бы 4 слова")
    if not out["author"] or not out["work"]:
        raise ValueError("укажите автора и труд")
    if out["url"] and not re.match(r"https?://", out["url"]):
        raise ValueError("ссылка должна начинаться с https://")
    ok = raw.get("ok")
    if isinstance(ok, dict) and ok.get("fp") == mark(out):      # поправили слово или источник — сверять заново
        out["ok"] = {"fp": ok["fp"], "how": "text" if ok.get("how") == "text" else "hand", "note": str(ok.get("note") or "")[:300]}
    return out


def mark(c: dict) -> str:
    return fp(*(c.get(k, "") for k in FIELDS))


def verified(c: dict | None) -> bool:
    return bool(c) and (c.get("ok") or {}).get("fp") == mark(c)


def parts(text: str) -> list[str]:
    """Пропуск в цитате отмечают многоточием: части ищутся по отдельности и по порядку."""
    return [x for x in re.split(r"\[?(?:…|\.\.\.)\]?", text) if flat(x)]


def within(text: str, page: str, notes: bool = False) -> bool:
    """Есть ли слова в тексте подряд, без замен. Вставки издателя в [скобках] в книге пропускаем.
    notes=True — не замечать и чисел в книге: только чтобы объяснить человеку, что помешал номер сноски."""
    ps = parts(text)
    if not ps or any(len(flat(x).split()) < 4 for x in ps):
        return False
    src = f" {flat(page)} "
    bare = f" {flat(re.sub(r'[[][^][]*[]]', ' ', page))} " if "[" in page else src
    for hay in (re.sub(r"(?: \d{1,4})+(?= )", "", bare),) if notes else (src, bare):
        at = 0
        for x in ps:
            k = hay.find(f" {flat(x)} ", at)
            if k < 0:
                break
            at = k + len(flat(x))
        else:
            return True
    return False


def where(text: str, page: str) -> str:
    """Книга и глава у Геродота на Gutenberg: заголовок «BOOK I.» и номер в начале абзаца."""
    book = chap = ""
    for par in page.split("\n"):
        if m := re.match(r"BOOK ([IVX]+)\. THE", par):
            book, chap = m[1], ""
        elif m := re.match(r"(\d{1,3})\. ", par):
            chap = m[1]
        if book and chap and within(text, par):
            return f"{book}, {chap}"
    return ""


def sign(c: dict) -> str:
    """Подпись под цитатой: Herodotus, The Histories, I, 127 (tr. G. C. Macaulay)."""
    return ", ".join(x for x in (c["author"], c["work"], c["place"]) if x) + (f" (tr. {c['translator']})" if c["translator"] else "")


def card(c: dict, old: dict | None, image: str) -> dict:
    """Экран с цитатой. Портрет и доля сцены остаются прежними, если экран уже был."""
    if len(c["text"]) > 280:
        raise ValueError("для экрана цитата длинная: оставьте до 280 знаков")
    keep = {k: old[k] for k in ("share", "at", "image", "portrait") if k in old} if (old or {}).get("kind") == "quote" else {"share": .55, "image": image}
    return {**keep, "kind": "quote", "text": c["text"], "author": c["author"].upper()[:40], "source": ", ".join(x for x in (c["work"], c["place"]) if x)[:90]}


SAID = re.compile(r"[“\"«]([^”\"»]{12,})[”\"»]")


def problem(sc: dict) -> str:
    """Что не так с цитатами сцены. Пусто — всё в порядке."""
    c, m, say = sc.get("cite"), sc.get("map") or {}, sc.get("narration", "")
    if c:
        if not verified(c):
            return "цитата не проверена"
        if not within(c["text"], say):
            return "диктор читает не те слова, что в цитате"
    if m.get("kind") == "quote" and not (c and within(m["text"], c["text"])):
        return "у цитаты на экране нет проверенного источника"
    if any(len(flat(q).split()) >= 4 and not (c and within(q, c["text"])) for q in SAID.findall(say)):
        return "в реплике цитата в кавычках без источника"
    return ""


def masked(sc: dict) -> str:
    """Реплика для сверки фактов: слова первоисточника уже сверены, спорить с ними по энциклопедии не надо."""
    c, say = sc.get("cite"), sc["narration"]
    if not verified(c):
        return say
    for x in parts(c["text"]):
        rx = r"\W+".join(map(re.escape, re.findall(r"\w+", x)))
        say = re.sub(rx, f"[verified quotation: {sign(c)}]", say, count=1, flags=re.I)
    return say


def allowed(url: str) -> bool:
    try:
        u = urlparse(url)
        port = u.port
    except ValueError:
        return False
    h = (u.hostname or "").lower()
    return u.scheme == "https" and port in (None, 443) and not u.username and any(h == x or h.endswith("." + x) for x in HOSTS)


def plain(raw: str, is_html: bool) -> str:
    """Абзацы книги: каждый одной строкой."""
    if is_html:
        raw = re.sub(r"(?is)<(script|style|sup|head)\b.*?</\1\s*>", " ", raw)
        raw = re.sub(r"\s+", " ", raw)
        raw = re.sub(r"(?i)</?(p|div|br|li|h\d|tr|td|blockquote|dd|dt)\b[^>]*>", "\n\n", raw)
        raw = html.unescape(re.sub(r"<[^>]+>", "", raw))
    raw = raw.replace("\r\n", "\n")
    return "\n".join(x for x in (re.sub(r"\s+", " ", b).strip() for b in re.split(r"\n\s*\n", raw)) if x)


_books: dict[str, str] = {}


async def page(url: str) -> str:
    """Текст книги из открытой библиотеки. Каждый переход проверяется, чужие адреса не открываются."""
    if url in _books:
        return _books[url]
    now = url
    async with httpx.AsyncClient(headers={"User-Agent": AGENT}, timeout=45, follow_redirects=False) as client:
        for _ in range(5):
            if not allowed(now):
                raise ValueError("программа открывает только библиотеки: " + ", ".join(HOSTS) + ". Для другой книги отметьте «сверено по книге»")
            async with client.stream("GET", now) as r:
                if r.is_redirect:
                    now = urljoin(now, r.headers.get("location", ""))
                    continue
                if r.status_code != 200:
                    raise ValueError(f"библиотека ответила ошибкой {r.status_code}")
                kind = r.headers.get("content-type", "").lower()
                if not kind.startswith("text/"):
                    raise ValueError("по ссылке не текст: нужна страница или .txt, не PDF")
                buf = b""
                async for b in r.aiter_bytes():
                    buf += b
                    if len(buf) > LIMIT:
                        raise ValueError("страница слишком большая")
                enc = re.search(r"charset=[\"']?([\w-]+)", kind) or re.search(r"charset=[\"']?([\w-]+)", buf[:3000].decode("latin-1"), re.I)
                try:
                    raw = buf.decode(enc.group(1) if enc else "utf-8", "replace")
                except LookupError:
                    raw = buf.decode("utf-8", "replace")
                text = plain(raw, "html" in kind)
                if len(text) < 300:
                    raise ValueError("на странице нет текста книги")
                while len(_books) >= 4:
                    _books.pop(next(iter(_books)))
                _books[url] = text
                return text
    raise ValueError("слишком много переходов по ссылке")


async def check(c: dict) -> str:
    """Сверяет цитату с текстом по ссылке и ставит отметку. Возвращает, почему не вышло."""
    c.pop("ok", None)
    if not c["url"]:
        return "нет ссылки на текст: добавьте её или отметьте «сверено по книге»"
    try:
        text = await page(c["url"])
    except (ValueError, httpx.HTTPError) as e:
        return str(e) or "библиотека не ответила, попробуйте позже"
    if within(c["text"], text, notes=True) and not within(c["text"], text):
        return "слова совпали, но в книге между ними стоит число. Если это номер сноски, отметьте «сверено по книге»"
    if not within(c["text"], text):
        return "в тексте по ссылке таких слов подряд нет"
    c["ok"] = {"fp": mark(c), "how": "text", "note": ""}
    return ""


def near(scene: str, text: str, top: int = 12) -> list[str]:
    """Абзацы книги, близкие к сцене. Редкие в книге слова весят больше."""
    paras = [x for x in text.split("\n") if len(x) > 80]
    bags = [set(flat(x).split()) for x in paras]
    want = {w for w in flat(scene).split() if w not in STOP and len(w) > 2}
    heavy = {w: 1 / (1 + sum(w in b for b in bags)) ** .5 for w in want}
    best = sorted(range(len(paras)), key=lambda i: -sum(v for w, v in heavy.items() if w in bags[i]))[:top]
    return [paras[i][:1800] for i in best if want & bags[i]]


async def find(scene: str, book: dict, ask) -> dict:
    """Ищет в книге цитату к сцене. Слова модели принимаются, только если они есть в книге."""
    text = await page(book["url"])
    refs, again = near(scene, text), ""
    if not refs:
        raise ValueError("в этой книге нет ничего близкого к сцене")
    for _ in range(3):
        d = await ask("cite", FIND_PROMPT.format(author=book["author"], work=book["work"], again=again, scene=scene,
                                                 passages="\n\n".join(f"[{i}] {x}" for i, x in enumerate(refs, 1))), FIND_SCHEMA)
        t = d["text"].strip().strip("\"“”«» ")
        if not t:
            break
        if within(t, text) and len(t) <= 280:
            c = clean({**{k: book[k] for k in ("author", "work", "translator", "url")}, "text": t,
                       "place": where(t, text) if book["id"].startswith("herodotus") else d["place"]})
            return {"cite": c, "why": d["why"]}
        again = "\nПрошлый ответ не подошёл: этих слов подряд в книге нет или их больше 280 знаков. Скопируй точно.\n"
    raise ValueError("подходящей дословной цитаты в этой книге не нашлось")
