# Steppe Studio

[Русский](README.md) · [Contribute](CONTRIBUTING.md) · [Verification](docs/verification.md)

Steppe Studio is a self-hosted video production workspace. Review a script, inspect individual shots and cut short clips from a rendered film. The desktop dashboard runs at `/`. The mobile web app at `/m/` lets you review work from the same server.

## One source, three exports

![Steppe Studio · 9:16 / 1:1 / 16:9](examples/formats.jpg)

[9:16 · MP4](examples/rendered/9x16.mp4) · [1:1 · MP4](examples/rendered/1x1.mp4) · [16:9 · MP4](examples/rendered/16x9.mp4) · [FFprobe · JSON](examples/rendered/report.json)

Run `python tools/clip_local.py` after installing the prerequisites below. The local tool uses the same excerpt renderer as the studio. Try the bundled sample or supply your own MP4 with audio. No server or provider account is necessary.

[Usage and limitations](examples/README.md) · [Report a real run](https://github.com/Ai-na-line/steppe-studio/issues/new?title=Local%20export%20result&body=Version%3A%20%0AOS%20and%20FFmpeg%3A%20%0ASample%20or%20own%20video%3A%20%0AResult%3A%20%0APlayback%3A%20)

## Try the clip editor logic

The smallest reproducible example creates temporary media and exercises the actual excerpt renderer. No API key, sample upload or running server is required. Use Python 3.12, FFmpeg with libx264 and FFprobe. From this checkout on Linux or macOS:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'pydantic>=2,<3'
python tools/test_excerpts.py
```

The four tests cover timing after script edits, invalid ranges and stale sources, subtitle handling and FFmpeg output. See [test cases](tools/test_excerpts.py) and [renderer](studio/excerpts.py).

## Local preview

Use Docker with the Compose plugin, Python 3 and OpenSSL. Run from this checkout in a clean terminal. The first image build downloads Python packages, system tools and several model files. Allow time and disk space. This profile uses a separate volume and publishes only to the local computer.

```sh
export PREVIEW_PASSWORD="$(openssl rand -hex 20)"
docker compose -f compose.local.yaml up -d --build
python3 tools/check_preview.py
```

If the service is still starting, inspect `docker compose -f compose.local.yaml logs --tail 30 studio` locally and repeat the check. Open [desktop](http://127.0.0.1:8090/) or [mobile layout](http://127.0.0.1:8090/m/) on **that computer**. Sign in as `admin`. To see your temporary password privately, run `printf '%s\n' "$PREVIEW_PASSWORD"`. Keep the same shell for shutdown.

```sh
docker compose -f compose.local.yaml down
unset PREVIEW_PASSWORD
```

The volume survives shutdown. The preview does not forward provider keys or run the remote-access service. Use the [full deployment guide](README.md) for phone access. Do not expose this preview to the internet.

## What runs where

| Task | Execution |
| --- | --- |
| Review scenes and clips | Desktop or mobile browser connected to the server |
| Cut a rendered film | Local FFmpeg using existing media and timing data |
| Research, script generation and hosted image generation | Configured external services may receive content and incur charges |
| YouTube publishing | Requires separate channel credentials and explicit configuration |

The preview is for evaluation. It does not include a connected publishing account. Check [third-party notices](docs/verification.md#third-party-materials) before redistributing an image.
