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

### PAT checks

Run `python -m unittest test.test_pat test.test_pat_http` to test the installed
client with synthetic account pages and responses. The tests intercept HTTP
at the adapter boundary. Never use real credentials, cookies or live traffic
as fixtures. No browser installation is required.

Run `python -m checks.pat_demo /path/to/demo` with a saved copy of the
[public PC demo](https://jra.jp/IPAT_TAIKEN/index.html). Keep its `s-pat/`,
`tmpl/`, `2017/tmpl/`, `2017/data/` and `2017/pw_modern_i.html` outside the
repository. The runner serves selected files over loopback. Alternatively,
`python -m checks.pat_demo --online` reads only public demo resources via GET.
Both runs use the library's account queries, order validation and receipt
checks. The demo skips authentication and generates receipts locally. The
runner reproduces that step in Python. It reads back the prepared POST body
and sends it once to an in-memory adapter. A missing adapter stops the order.
The simulated JSON envelope and rejection cases are test contracts. The demo
does not expose the live wire format.

### Authorized read-only checks

Only with the member's permission, run `python -m checks.pat_live --read-only`
once on a POSIX host with the four environment variables from the README.
This separate command contacts the live site. It prints only status messages
and performs no transactions. Live purchases are disabled in this branch.
Use the same home directory for every check. The command locks a one-byte
counter at `~/.keibascraper-pat-attempts` before checking availability.
A closed notice (including EUC-JP) or access denial stops before authentication.
Interrupted or uncertain logins count as failures. Review the cause after
one failure and stop after two consecutive failures. Do not clear the
counter or switch hosts to continue testing.

### Formatting and reference files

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
