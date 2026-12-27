# Contributing

Bug reports, fixes and new ideas are welcome, in English or Thai.

## Set up

```bash
git clone https://github.com/LiangDej/Project179.git
cd Project179
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python GarminRawData/tests/make_fixtures.py
```

The last command creates example data, so you need no Garmin account. It never overwrites files you already have.

## Test

```bash
.venv/bin/python GarminRawData/tests/test_suite.py
(cd GarminRawData/tools && ../../.venv/bin/python -m unittest tests.test_tools)
```

GitHub runs the same tests on every pull request.

## Rules that keep the coach trustworthy

1. **Fix a wrong answer test-first.** Write a test that fails, then fix the code.
2. **One decision path.** A new readiness rule is a vote in `readiness.py`, never a second engine.
3. **No personal or training values in code.** They belong in the data files; limits belong in `coach_rules.json`. A test scans for this.
4. **Check for an existing tool first.** [ARCHITECTURE.md](ARCHITECTURE.md) section 5 lists them all.
5. **Training rules need a source**, such as Daniels' Running Formula or a published study.
6. **Every message in both languages:** `tr("English", "ไทย")` from `i18n.py`. If you do not write Thai, repeat the English and say so in the pull request.
7. **Metric only in code and files.** `units.py` converts the printed text, so always print a number together with its unit (`5:30/km`, `12 km`).
8. **No personal data in commits**, screenshots included.

`CLAUDE.md` and `AGENTS.md` tell AI assistants to ask before they edit tool code. They do not restrict human contributors.

## Pull requests

Keep each one to a single topic. Say why in the commit message, not only what. Add a line to
[CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.

## Releasing (maintainer)

Move `[Unreleased]` to a version, update the badge in both READMEs, run `bash GarminRawData/tools/check_before_push.sh`,
then push the commit and its tag.
