# Contributing

Thanks for your interest in AnniWin11.

## Set up

```powershell
git clone <AnniWin11 repo>
git clone <Anni repo>            # the shared package, next to AnniWin11
cd AnniWin11
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ..\Anni -e ".[dev]"
```

## Before you open a pull request

All four must pass; CI runs the same checks.

```powershell
ruff format .
ruff check .
mypy
pytest
```

## Rules of the codebase

- **Only `anniwin11/system/` touches Windows.** Everything else works on
  plain data and is tested with fakes, without admin rights.
- **Nothing changes the PC without a plan the user has seen**, and every
  change is verified afterwards.
- **No colours in code or stylesheets.** Use theme variables (`$primary`,
  `$surface`, `$text-muted`, ...). Colours live in palettes in `anni`.
- **Every source file starts with the license header.** Copy it from any
  existing file; `tests/test_headers.py` checks it.
- **Code shared by several Anni tools goes into `anni`**, not here.
- Type hints everywhere; `mypy --strict` must pass.

## Commits

Conventional prefixes: `feat:`, `fix:`, `docs:`, `test:`, `refactor:`,
`chore:`. Update `CHANGELOG.md` under the unreleased version.

## License

By contributing you agree that your contribution is licensed under the
GNU General Public License v3.0 or later.
