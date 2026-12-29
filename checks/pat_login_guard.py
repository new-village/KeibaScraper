"""Serialize individual login checks on one POSIX host. No PAT access of its own."""

import os
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from keibascraper import PatError


def login_once(verify: Callable[[], bool], *, preflight: Callable[[], None] | None = None) -> None:
    """Call once after checking availability. Only confirmed success clears failures."""
    import fcntl

    # Every invocation by this user shares the same counter, even across checkouts.
    path = Path.home() / ".keibascraper-pat-attempts"
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags, 0o600), "r+b", buffering=0) as state:
        try:
            fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise PatError("Another PAT login check is active") from None
        last = state.read(2) or b"0"
        if last not in (b"0", b"1"):
            raise PatError("PAT login checks stopped. Review the last attempt")

        def record(value: int) -> None:
            state.seek(0)
            if state.write(str(value).encode("ascii")) != 1:
                raise PatError("Cannot save PAT login check state")
            os.fsync(state.fileno())

        # Even the public check must stop after two failures. A closed site is not a failure.
        if preflight is not None:
            preflight()

        # Reserve before sending anything. A crash or ambiguous reply counts as a failure.
        failure = int(last) + 1
        record(failure)
        success = False
        with suppress(Exception):
            success = verify() is True
        if not success:
            raise PatError(f"PAT login unverified ({failure}/2)")
        record(0)
