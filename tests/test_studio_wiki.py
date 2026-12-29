"""Обрыв связи с Википедией не губит проверку истории."""
import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import facts  # noqa: E402


def run(fails, monkeypatch):
    n = [0]

    def answer(req):
        n[0] += 1
        if n[0] <= fails:
            raise httpx.ReadTimeout("")
        return httpx.Response(200, text="ok")

    async def quick(s):
        pass
    monkeypatch.setattr(facts.asyncio, "sleep", quick)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as c:
            return (await facts._get(c, "https://en.wikipedia.org/x")).text
    return asyncio.run(go())


def test_retry(monkeypatch):
    assert run(2, monkeypatch) == "ok"
    with pytest.raises(RuntimeError, match="не отвечает .ReadTimeout"):
        run(9, monkeypatch)
