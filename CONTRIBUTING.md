# Development and releases

## Local checks

Use a virtual environment with Python 3.13. Run these commands at the repository root.

```bash
python -m pip install -e . -r checks/requirements.txt
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict keibascraper checks/typing_api.py
python -m checks.schema_docs
python -m checks.readme
python -m unittest discover -s checks
python -m coverage run --source=keibascraper --branch -m unittest
python -m coverage report --fail-under=90
```

PAT browser tests use a synthetic `.invalid` origin with networking disabled.
Install Chromium or Google Chrome on `PATH` to run them with Playwright. Without
both dependencies, the browser tests are skipped. Never use actual credentials,
cookies, live PAT traffic or captured account screens in tests.

Run `python -m unittest checks.test_pat_http` to exercise the proposed PAT
data handling without a browser. An in-memory `requests` adapter accepts
only synthetic routes. The login, cart and receipt exchanges are simulations.

With a local copy of the [desktop demo](https://jra.jp/IPAT_TAIKEN/index.html),
run `python -m checks.pat_demo /path/to/demo` from the checkout. The directory
must contain `s-pat/`, `2017/pw_modern_i.html` and `2017/data/`. The check
reads the pages and sample JSON locally. It never downloads the demo or
submits a form. Keep the demo files outside the repository.

For authorized read-only checks on a POSIX host, verify availability before
wrapping a single login attempt in `checks.pat_login_guard.login_once`.
The callback must return `True` only after positive authentication. All
check scripts must use the same home directory. The guard locks a one-byte
counter at `~/.keibascraper-pat-attempts`. Interrupted or uncertain attempts
count as failures. Inspect the cause after one failure and stop after two
consecutive failures. This helper has no network access of its own. The
offline tests use a temporary home directory.

Run `python -m ruff format .` to fix formatting. Keep all examples identical in
both guides and use `./` for local links. The build pins those links to the
release tag on PyPI. After editing public records, run
`python -m checks.schema_docs --write` and review the resulting diff.

## Shipping a change

1. Commit the code, tests and documentation. Choose a short subject that will
   read well in the release notes, e.g. `fix: Handle missing horse weights`.
   The generator groups `feat`, `fix`, `perf`, `refactor`, `docs`, `test`
   and `chore` subjects since the previous tag. Unprefixed subjects are included
   under Other changes.
2. For a release, increase only `VERSION` in `setup.py` to a stable
   `X.Y.Z` and include it in the push to `main`. Leave it unchanged for
   ordinary development. Wait for each release to finish before starting another.
3. Check **Actions → CI**. Branch pushes, pull requests and manual runs test
   Python 3.13–3.15 and build and test the wheel. Only a version increase
   pushed to `main` creates the tag, publishes to PyPI, creates a GitHub
   release and tests a clean install from PyPI. CI uses the repository's
   `PYPI_API_TOKEN` secret and its automatic GitHub token.

If tests fail before a release tag exists, fix the code and use a new
version increase to request a release. A same-version push only runs CI.

If publication fails, select **Re-run failed jobs** on the original push.
The workflow keeps the tested distributions for 30 days. It checks the tag's
commit, PyPI file hashes and GitHub release contents before skipping completed
steps. Investigate mismatches before continuing. Never move a published tag
or replace published files. A fresh manual run only tests the selected revision.

## Monthly JRA check

**Actions → JRA health check** runs on the second Saturday of each month at
09:17 JST. On other Saturdays only the calendar job runs. Manual runs on
`main` bypass the date check.

The check covers a known race, its result, all eight odds markets and the
winner's pedigree and history. It also checks Saturday's entries when
available. A failure opens a tracking issue unless one is already open.
Re-run the check on `main` after recovery and close the issue once it passes.

For a local live check, run `python -m checks.healthcheck` sparingly.
This check contacts JRA and is separate from offline CI.
