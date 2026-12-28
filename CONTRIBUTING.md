# Contributing

Bug reports and pull requests are welcome. Read [Architecture](docs/architecture.md) before
changing how instances start, stop or are detected.

## Tests

```bash
python3 tests/test_intoxicated.py   # unit tests, under a second
python3 tests/test_gui.py           # the real app off-screen, about 15 seconds; needs sway and pasta
python3 tests/screenshots.py --screenshots /tmp   # pictures with made-up accounts; also needs grim
```

None of these start Nightcap or Sober. Set `INTOXICATED_DIR` to a temporary folder for anything you run by
hand, or it acts on your real instances.

## Rules

- **Nightcap and Sober stay as they are.** No patching or memory access. Sober's license also bans reverse
  engineering, so learn from its files, sockets, logs and process state only.
- **Leave logins alone.** Never read, copy or log Nightcap's `auth` folder or Sober's `cookies` file.
- **No automation.** No macros, anti-AFK or automatic rejoining. They put accounts at more risk.
- **No new dependencies** beyond the Python standard library and PyGObject.
- Add a unit test for changes to the core. Update the docs when behaviour changes.

## Reporting a bug

Say which distribution, desktop and Nightcap or Sober version you use. Read any log before you post it:
`output.log` is not filtered and can contain login details. The app's log viewer hides the ones
it recognises.
