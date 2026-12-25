"""Название и надпись на обложке проверяются вместе: зритель видит их рядом и решает за секунду.

Правила по мотивам title.py из https://github.com/Jakeschincariol/youtube-agent-skill
(MIT, Copyright (c) 2026 Jake Schincariol). Это подсказки, а не прогноз просмотров, поэтому баллов нет."""
import re

HARD, DESKTOP, MOBILE = 100, 60, 40
VAGUE = set("""amazing incredible insane crazy huge massive ultimate best powerful secret revolutionary mindblowing epic perfect
невероятный невероятная невероятное невероятные потрясающий потрясающая лучший лучшая эпичный эпичная секрет секреты шок мощный""".split())
STOP = set("""the a an of for to in on and or is are was were with your you my i this that it its how what why who when they their them he his she her
и в на с о об от до из за по к у как что почему кто когда это этот эта их его её они он она был была были не""".split())


def words(t: str) -> list[str]:
    return re.findall(r"[^\W_]+", t.lower().replace("’", "'").replace("'", ""))


def _stem(w: str) -> str:
    return w[:5] if len(w) > 5 else w.rstrip("s") if len(w) > 3 else w


def notes(title: str, thumb: str = "") -> list[str]:
    """Замечания к паре «название + надпись». Пустой список — всё хорошо."""
    t, out = title.strip(), []
    w = words(t)
    if len(t) > HARD:
        out.append(f"{len(t)} знаков: YouTube принимает не больше {HARD}")
    elif len(t) > DESKTOP:
        out.append(f"{len(t)} знаков: в поиске конец после {DESKTOP}-го обычно обрезан")
    if len(t) > MOBILE:
        head = t[:MOBILE + 1].rsplit(" ", 1)[0].rstrip(" ,:;—-")
        if len([x for x in words(head) if x not in STOP]) < 2:
            out.append(f"на телефоне видно только «{head}…», и смысл теряется")
    if len([x for x in t.split() if len(x) > 2 and x.isupper() and x.isalpha()]) > 2:
        out.append("слишком много слов заглавными: похоже на спам")
    vague = [x for x in dict.fromkeys(w) if x in VAGUE]
    if vague:
        out.append(f"пустое слово «{', '.join(vague)}»: лучше имя, год или число")
    if len(w) > 3 and all(x in STOP for x in w[:3]):
        out.append("первые три слова ничего не говорят: начните с главного")
    if thumb:
        mine = {_stem(x) for x in w if x not in STOP}
        same = [x for x in dict.fromkeys(words(thumb)) if x not in STOP and _stem(x) in mine]
        if same:
            out.append(f"обложка повторяет название: «{', '.join(same)}»")
        if len(words(thumb)) > 4:
            out.append("на обложке больше 4 слов: на телефоне не прочитать")
    return out


def pairs(seo: dict, covers: dict | None) -> dict:
    """Все варианты названия рядом с выбранной обложкой."""
    thumb = covers["items"][covers["pick"]].get("text", "") if covers else ""
    return {"cover": thumb, "titles": [{"title": t, "notes": notes(t, thumb)} for t in seo.get("titles", [])]}


def first(titles: list[str], title: str) -> list[str]:
    """Выбранное или своё название становится первым: его берут публикация и обложка."""
    return ([title] + [t for t in titles if t != title])[:8]
