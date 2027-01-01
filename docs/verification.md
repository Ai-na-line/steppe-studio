# Verification for the 5.23 source tree

## Offline checks

From the repository root, after installing the [test prerequisites](../README.en.md#try-the-clip-editor-logic) and Node.js:

```sh
python tools/test_preview.py
python tools/test_clip_local.py
python tools/test_excerpts.py
node --check mobile/app.js
node --check mobile/excerpts.js
```

The preview tests simulate HTTP responses. The excerpt suite uses generated temporary media. The Node commands check syntax only.

## Before release

- Build the [isolated preview](../README.en.md#local-preview) from a clean checkout. Confirm `python3 tools/check_preview.py` reports the expected version. The check reads the health endpoint, expects authentication for project data and verifies mobile assets.
- Test desktop sign-in and mobile layout. Check a real phone separately on a trusted deployment.
- Render a sample film you own, cut a short passage, verify the first and last spoken words, subtitle sync and playback after reopening.
- Record the commit, platform, outcome and any skipped steps. Do not use real channel credentials for this test.

## Third-party materials

[Font notices](../studio/fonts/LICENSES.txt) apply to the bundled fonts. The [Dockerfile](../Dockerfile) downloads model and voice files during image build. Review each upstream distribution and its terms separately. A code license does not automatically cover model weights, fonts, user uploads or third-party services.

## Recorded local check

The Python 3.12.16, Pydantic 2.13.4 and FFmpeg 7.1.6 run passed 3 local CLI tests, 4 excerpt tests and 5 simulated preview tests. Both JavaScript syntax checks passed. The sample command produced three five-second H.264 exports with silent AAC tracks. See [measured streams](../examples/rendered/report.json). This run did not verify Docker, a physical phone or production publishing.
