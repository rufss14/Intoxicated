# Contributing

Bug reports and pull requests are welcome. Read [Architecture](docs/architecture.md) before
changing how instances start, stop or are detected.

## Tests

```bash
python3 tests/test_intoxicated.py   # unit tests, under a second
python3 tests/test_gui.py           # the real app off-screen, about 15 seconds; needs sway and pasta
python3 tests/screenshots.py --screenshots docs/images   # new pictures for the README; also needs grim
```

None of these start Nightcap. Set `INTOXICATED_DIR` to a temporary folder for anything you run by
hand, or it acts on your real instances.

## Rules

- **Nightcap stays as it is.** No patching or memory access.
- **Leave logins alone.** Never read, copy or log Nightcap's `auth` folder, or the `cookies` file that
  instances from Sober still have.
- **No macro files.** Do not add files, patterns, pictures or text from Revolution Macro or any
  other macro.
- **No new dependencies** beyond the Python standard library and PyGObject.
- Add a unit test for changes to the core. Update the docs when behaviour changes.

## Reporting a bug

Say which distribution, desktop and Nightcap version you use. Read any log before you post it:
`output.log` is not filtered and can contain login details. The app's log viewer hides the ones
it recognises.
