# Contributing to Steppe Studio

Reports in English or Russian are welcome. Можно писать по-русски.

## Reproduce first

Include the commit (`git rev-parse --short HEAD`), operating system, device or CPU architecture, steps, expected behavior and actual result. For mobile bugs give the browser, screen orientation and whether you used the installed app. For clip issues include source duration, cut range, subtitle mode and output ratio.

Use synthetic media or a sample you have permission to share. Remove private addresses, channel IDs, keys, cookies and project names from logs. Never paste a full environment file or health response into a public issue.

## Test a change

Start with the [offline checks](docs/verification.md). Make one focused change per pull request. Include commands, results, checks you could not run and any impact on existing projects or costs.

Useful first contributions include reproducing the isolated Compose setup on a clean machine, testing portrait playback with captions, or improving a translation with the original label and screen location. Check for an existing report before opening a new one.
