# Steppe Studio v4

**Offline preview** · Run `python3 tools/build_demo.py` from the repository root and open `Steppe_Demo.html` locally. Switch between English, Kazakh and Russian and explore the seven stages with sample data. Generation and saving are disabled. Some advanced controls and messages remain in Russian. Run `node tools/test_demo.cjs` after building to check the stage templates with a mock DOM.

[Русский](README.md) · [Contributing](CONTRIBUTING.md)

Steppe Studio is a self-hosted video production dashboard. Review a YouTube search result, turn research into a chapter outline and script, then prepare visuals and narration scene by scene. FFmpeg assembles the final cut locally. A still image can stand in for a missing video clip.

## Try the dashboard without provider keys

Use a fresh checkout with Docker and the Compose plugin. These commands are for a POSIX shell. The host binding keeps the dashboard on this computer. The interface is primarily in Russian.

```sh
git clone https://github.com/Ai-na-line/steppe-studio.git
cd steppe-studio
export HOST_PORT=127.0.0.1:8080
export ADMIN_PASS="$(openssl rand -hex 20)"
printf 'Local admin password: %s\n' "$ADMIN_PASS"
docker compose up -d --build
docker compose ps
python3 tools/check_studio.py
```

Keep the password private. Open [the dashboard](http://127.0.0.1:8080/) and sign in as **admin**. If the first check fails during startup, retry once the service is ready. For persistent failures inspect `docker compose logs --tail 60 steppe-studio` locally.

Keep the environment variables set when recreating the container. For repeat use, store HOST_PORT and ADMIN_PASS in a private local `.env` file. Without these settings Compose publishes the port on all interfaces and the dashboard password defaults to empty. Keep the service off the public internet.

Run `docker compose down` to stop. The named volume retains projects under `/data`. Avoid the `-v` option if you need your work.

## Make a first video

| Task | What to configure |
| --- | --- |
| Search YouTube | YOUTUBE_API_KEY for YouTube Data API v3 |
| Summarize and draft | GEMINI_API_KEY for Gemini, optionally ANTHROPIC_API_KEY for Claude writing and review |
| Prepare visuals | Review one image before generating a batch. Video generation is optional. |
| Narrate and export | Check one spoken scene before rendering the full timeline. Edge TTS needs network access. |

Put keys in the private environment file and rerun `docker compose up -d`. Provider requests can send content outside the machine and incur charges. Check provider limits before batch generation. The local check makes no generation requests.
