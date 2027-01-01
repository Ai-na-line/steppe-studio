# Contributing to Steppe Studio

English and Russian reports are welcome. Можно писать по-русски.

Start with the [local setup](README.en.md). For a first contribution, reproduce an installation issue, improve a translation or document a rendering problem with a short sample you own.

## Report a problem

Include the commit (`git rev-parse --short HEAD`), OS, CPU architecture, Docker Compose version, steps, expected result and actual result. For rendering bugs, include duration, resolution and whether the scene used a still or a clip. Remove keys, private URLs, project data and credentials from logs and screenshots.

## Propose a change

1. Create a branch from main and keep one change per pull request.
2. Run `python3 -m compileall -q app.py studio races shorts soundlab tools` and rebuild with `docker compose up -d --build` using the local settings above.
3. Run `python3 tools/check_studio.py`. Test the changed behavior separately. For UI changes include a screenshot with sample data.
4. Describe what changed, how to reproduce the original issue, which checks passed and what remains untested. Flag any new paid requests or changes to stored projects.

The dashboard check covers service readiness and the password prompt. It does not exercise external APIs or video generation.
