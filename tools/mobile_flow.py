"""End-to-end phone test with the FastAPI app and FFmpeg.

Run from the repo with Python dependencies, FFmpeg/ffprobe, Playwright and
Chromium (CHROMIUM_PATH optional). No connection to a real studio or account.
Two disposable servers test the default fact gate and an offline test render.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess as sp
import sys
import tempfile
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def isolated(root, gate):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    password = secrets.token_hex(12)
    # Never reuse server credentials, mail configuration or existing data.
    env = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT", "LD_LIBRARY_PATH") if k in os.environ}
    env.update(HOME=str(root), ADMIN_USER="studio", ADMIN_PASS=password,
               DATA_DIR=str(root / "data"), FACT_GATE=str(int(gate)),
               OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    with sp.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
                   "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=env) as proc:
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError("Uvicorn did not start")
                try:
                    with urlopen(origin+"/healthz", timeout=1) as r:
                        if json.load(r)["ok"]:
                            break
                except OSError:
                    time.sleep(.1)
            else:
                raise TimeoutError("Studio startup")
            yield origin, password
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except sp.TimeoutExpired:
                proc.kill()


def run(browser, gate):
    with tempfile.TemporaryDirectory(prefix="steppe-ui-") as tmp:
        root = Path(tmp)
        for media, name in [("testsrc2=size=640x360:rate=1", "card.png"),
                            ("anullsrc=sample_rate=48000:channel_layout=mono", "voice.wav")]:
            sp.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", media,
                    "-threads", "1", "-t", "1.6", *([] if name.endswith("wav") else ["-frames:v", "1"]),
                    str(root / name)], check=True)
        with isolated(root, gate) as (origin, password):
            ctx = browser.new_context(viewport={"width": 360, "height": 780},
                                      has_touch=True, is_mobile=True, reduced_motion="reduce")
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 500 else None)
            page.set_default_timeout(5000)

            def click(name, value=None):
                sel = f'[data-do="{name}"]'
                if value is not None:
                    sel += f'[data-v="{value}"]'
                page.locator(sel).first.click()

            def save(timeout=5000):
                page.locator('#sheet button[type=submit]').click()
                expect(page.locator("#sheet")).to_be_hidden(timeout=timeout)

            try:
                page.goto(origin + "/m/")
                page.fill("#login [name=user]", "studio")
                page.fill("#login [name=password]", password)
                page.click("#login button")
                click("menu")
                click("studioHealth")
                expect(page.locator("#sheet")).to_contain_text("Сервер на связи")
                save()
                click("new")
                page.fill("input[name=name]", "First project")
                click("close")
                click("new")
                expect(page.locator("input[name=name]")).to_have_value("First project")
                click("discardFilm")
                expect(page.locator("input[name=name]")).to_have_value("")
                page.fill("input[name=name]", "Two test scenes")
                save()
                click("importText")
                text = "Two shapes stand on the left. Two more move across the screen."
                page.fill("#sceneText", text)
                page.click("#sentences")
                expect(page.locator("#duration")).to_contain_text("2 сцены")
                page.click("#undoBreak")
                expect(page.locator("#sceneText")).to_have_value(text)
                page.click("#sentences")
                page.locator(".translation summary").click()
                page.select_option('select[name=locale]',value="ru")
                page.fill('[name=trans]', "Слева две фигуры.")
                page.click('#sheet [type=submit]')
                expect(page.locator("#toast")).to_contain_text("Строк в переводе")
                page.fill('[name=trans]', "Слева две фигуры.\nЕщё две движутся по экрану.")
                save()
                expect(page.locator(".scene").first).to_contain_text("Слева две фигуры")
                expect(page.locator(".scene")).to_have_count(2)
                click("tab", "frames")
                for index in (1, 2):
                    click("materials")
                    expect(page.locator("select[name=plan]")).to_have_value(f"{index:03d}")
                    page.set_input_files('input[name=visual]', root/"card.png")
                    page.set_input_files('input[name=speech]', root/"voice.wav")
                    save(15000)
                    expect(page.locator(".shot")).to_have_count(index)
                click("tab", "now")
                click("look")
                click("preset", "report")  # silent fixture, no music generation
                expect(page.locator("#ending")).to_contain_text("14 сек.")
                click("noOutro")
                expect(page.locator("#ending")).to_contain_text("Без заголовков")
                save()
                page.locator("summary").filter(has_text="Управление этапами").click()
                click("single", "montage")
                if gate:
                    page.click('#sheet [type=submit]')
                    expect(page.locator("#toast")).to_contain_text("проверьте факты")
                    assert not list(root.rglob("video_*.mp4"))
                    print("PASS default fact verification blocks incomplete work")
                else:
                    with page.expect_response(lambda r: r.url.endswith("/montage")) as r:
                        save()
                    assert r.value.ok
                    pid = page.url.split("#")[1].split("/")[0]
                    for _ in range(240):
                        data = ctx.request.get(origin+"/api/projects/"+pid).json()
                        if data["status"]["montage"]["state"] in ("error", "done"):
                            break
                        time.sleep(.25)
                    assert data["status"]["montage"]["state"] == "done", data["status"]
                    assert len(data["timings"]["en"]) == 2
                    click("tab", "video")
                    expect(page.locator(".timeline button")).to_have_count(2)
                    page.locator(".timeline summary").click()
                    page.locator(".timeline button").last.click()
                    page.wait_for_function("document.querySelector('video').currentTime > 1")
                    out = root/"data"/"projects"/pid/"output"/"video_en.mp4"
                    info = json.loads(sp.check_output(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,width,height:format=duration", "-of", "json", str(out)]))
                    assert {"audio","video"} <= {x["codec_type"] for x in info["streams"]}
                    assert 2 < float(info["format"]["duration"]) < 6
                    print("PASS isolated render", info)
                    original = out.read_bytes()
                    click("excerpts", "en")
                    expect(page.locator("#cutPicks button")).to_have_count(1)
                    page.click('#cutPlay')
                    page.wait_for_function("document.querySelector('#cutFrame video').currentTime > 0.15")
                    page.click('#cutPlay')
                    page.click('[data-kind=pane][data-key=text]')
                    page.fill('#cutQuery', 'move')
                    expect(page.locator('#cutRows button:visible')).to_have_count(1)
                    page.click('#cutRows button:visible')
                    expect(page.locator('#cutWhich')).to_contain_text('Сцена 2')
                    page.click('[data-kind=pane][data-key=look]')
                    page.click('[data-kind=layout][data-key=crop]')
                    page.click('[data-kind=captions][data-key=gold]')
                    page.fill("#cutName", "Телефон")
                    page.click('#cutSave')
                    expect(page.locator('#cutStyle')).to_contain_text('Телефон')
                    page.click('[data-kind=ratio][data-key="1:1"]')
                    page.select_option('#cutStyle', '0')
                    expect(page.locator('#cutRatio')).to_have_text('9:16')
                    assert page.evaluate("document.querySelector('#sheet').scrollWidth <= document.querySelector('#sheet').clientWidth")
                    with page.expect_response(lambda r: r.url.endswith("/excerpts/en") and r.request.method=="POST") as response:
                        save()
                    assert response.value.ok
                    expect(page.locator(".cutShelf article")).to_have_count(1, timeout=30000)
                    data = ctx.request.get(origin+"/api/projects/"+pid).json()
                    item = data["excerpts"][0]
                    assert item["first"] == item["last"] == 1 and item["captions"] == "gold"
                    mp4 = out.parent/item["file"]
                    srt = out.parent/item["srt"]
                    lines = srt.read_text("utf8")
                    assert "00:00:00,000" in lines and "move" in lines and "left" not in lines
                    info = json.loads(sp.check_output(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,width,height:format=duration", "-of", "json", str(mp4)]))
                    assert {"audio","video"} <= {x["codec_type"] for x in info["streams"]}
                    assert (info["streams"][0]["width"], info["streams"][0]["height"]) == (1080,1920)
                    assert abs(float(info["format"]["duration"])-data["timings"]["en"][1]) < .25
                    assert out.read_bytes() == original
                    click("cutDelete")
                    save()
                    expect(page.locator(".cutShelf article")).to_have_count(0)
                    assert not mp4.exists() and not srt.exists() and out.read_bytes() == original
                    print("PASS clip by transcript, preset, isolated export and delete", info)
                    url = origin + "/api/projects/" + pid + "/excerpts/en"
                    params = {"source":item["source"], "ratio":"1:1", "captions":"off",
                              "spans":[{"first":0, "last":0}, {"first":1, "last":1}, {"first":0, "last":1}]}
                    assert ctx.request.post(url, data={**params, "source":"0"*24}).status == 409
                    assert ctx.request.post(url, data=params).json()["count"] == 3
                    for _ in range(180):
                        latest = ctx.request.get(origin+"/api/projects/"+pid).json()
                        if "excerpts" not in latest["running"]:
                            break
                        time.sleep(.25)
                    assert latest["excerpt_job"] == {"state":"done", "total":3}, latest["excerpt_job"]
                    assert len(latest["excerpts"]) == len(list(out.parent.glob("clip-*.mp4"))) == 3
                    assert out.read_bytes() == original
                    print("PASS three-clip batch and rejection of stale timeline")
                assert not errors,errors
            except Exception:
                print("Page errors", errors)
                print(page.locator("body").inner_text()[-800:])
                raise
            finally:
                ctx.close()


if __name__ == "__main__":
    with sync_playwright() as w:
        browser = w.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        try:
            run(browser, True)
            run(browser, False)
        finally:
            browser.close()

