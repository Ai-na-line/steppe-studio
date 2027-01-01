# Local clip export • Локальная нарезка

Use Python 3.12 and FFmpeg with FFprobe, libx264, AAC and the ass filter. From the repository root, in a new virtual environment:

```sh
python -m pip install "pydantic>=2,<3"
python tools/clip_local.py
```

The sample uses [an original landscape](steppe.png) and a silent audio track. The tool creates three MP4 files and a technical report in a new `steppe-clips` folder. No keys, Docker or external media downloads are needed after setup.

## Свой ролик / Your own video

```sh
python tools/clip_local.py "film.mp4" --start 10 --seconds 15 --ratio 9:16 --layout fit --out my-short
```

Нужен MP4 с аудиодорожкой длительностью не менее 25 секунд для этого примера. Фрагмент начинается с 10-й секунды и длится 15 секунд. В режиме `fit` горизонтальное видео помещается целиком на размытом фоне вертикального клипа. Для заполнения кадра используйте `--layout crop`. Укажите новую папку для каждого запуска.

| Option | Behavior |
| --- | --- |
| `--start` and `--seconds` | Seconds from the beginning and duration (0.1–180 s) |
| `--ratio` | 9:16, 1:1, 16:9 or all (default) |
| `--layout fit` | Preserve the source frame on vertical or square canvases. Landscape output uses crop. |
| `--focus` | Horizontal crop position from 0 (left) to 100 (right), default 50 |
| `--out` | New output folder. Existing folders are refused. |

Allow free disk space for a temporary copy of your source and the exports. Custom inputs retain the first audio stream and any already visible captions. The command does not transcribe speech or import an external subtitle file. Timing and byte counts can vary by encoder version.

## Reproduce the check

Run `python tools/test_clip_local.py` to test an offset cut with a synthetic tone, bounds checks, input preservation and existing-folder handling. The [sample report](rendered/report.json) records observed metadata, not user statistics.

If you tried the tool, [report your own result](https://github.com/Ai-na-line/steppe-studio/issues/new?title=Local%20export%20result&body=Version%3A%20%0AOS%20and%20FFmpeg%3A%20%0ASample%20or%20own%20video%3A%20%0AResult%3A%20%0APlayback%3A%20). Share only non-sensitive details. A failed run is useful too.
