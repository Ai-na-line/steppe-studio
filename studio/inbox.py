"""Почта сценариев: Claude кладёт файл .json в папку inbox ветки scripts на GitHub, Studio забирает его сама.
Студия только спрашивает наружу, поэтому открывать к ней доступ из интернета не нужно."""
import base64
import json
import os
import re

import httpx

REPO = os.getenv("SCRIPT_REPO", "").strip()             # владелец/репозиторий; пусто — почта выключена
BRANCH = os.getenv("SCRIPT_BRANCH", "scripts").strip()
TOKEN = os.getenv("SCRIPT_TOKEN", "").strip()           # нужен только закрытому репозиторию, право «чтение»
MAX = 2_000_000


def on() -> bool:
    return bool(re.fullmatch(r"[\w.-]+/[\w.-]+", REPO))


async def fresh(seen: dict[str, str]) -> list[tuple[str, str, dict | None, str]]:
    """Новые и изменённые файлы: (имя, отпечаток, сценарий или None, причина отказа)."""
    head = {"Accept": "application/vnd.github+json", **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {})}
    api = f"https://api.github.com/repos/{REPO}"
    out = []
    async with httpx.AsyncClient(timeout=30, headers=head) as c:
        r = await c.get(f"{api}/contents/inbox", params={"ref": BRANCH})
        if r.status_code == 404:        # ветки или папки ещё нет
            return []
        r.raise_for_status()
        for f in r.json():
            name, sha = f.get("name", ""), f.get("sha", "")
            if f.get("type") != "file" or not name.endswith(".json") or seen.get(name) == sha:
                continue
            if f.get("size", 0) > MAX:
                out.append((name, sha, None, "файл слишком большой"))
                continue
            b = await c.get(f"{api}/git/blobs/{sha}")
            b.raise_for_status()
            try:
                s = json.loads(base64.b64decode(b.json()["content"]))
                out.append((name, sha, s, "") if isinstance(s, dict) else (name, sha, None, "это не сценарий"))
            except ValueError:
                out.append((name, sha, None, "файл не читается"))
    return out
