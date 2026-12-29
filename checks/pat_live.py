"""Explicitly authorized read-only PAT smoke test. No transactions or raw response output."""

from __future__ import annotations

import argparse
import os

import keibascraper as ks
from checks.pat_login_guard import login_once
from keibascraper._pat_http import Desktop


class ReadOnlyClient(ks.PatClient):
    """Guard the library login and use the same session for the public check."""

    def _login(self, page: Desktop) -> None:
        def verify() -> bool:
            super(ReadOnlyClient, self)._login(page)
            return True

        if self._credentials is None or page.can_submit:
            raise ks.PatError("Read-only check unavailable")
        try:
            login_once(verify, preflight=page.preflight)
        except ks.PatError as error:
            if str(error).startswith("PAT login unverified"):
                # login_error is a fixed stage description, never server text.
                print(page.login_error)
            raise


def check() -> None:
    with ReadOnlyClient(
        subscriber_id=os.environ["PAT_SUBSCRIBER_ID"],
        pin=os.environ["PAT_PIN"],
        pars_number=os.environ["PAT_PARS_NUMBER"],
        inet_id=os.environ["PAT_INET_ID"],
    ) as client:
        print("Login verified. One attempt, zero consecutive failures.")
        client.balance()
        print("Purchase limit verified.")
        client.history()
        print("Receipt summary verified.")
    print("Session closed.")


def main() -> int:
    try:
        check()
    except (KeyError, ValueError):
        print("Check the four PAT environment variables locally.")
    except ks.PatError as error:
        print(str(error))
    except Exception:  # noqa: BLE001 - never expose a request or a traceback.
        print("Read-only check interrupted. Do not retry automatically.")
    else:
        return 0
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--read-only", action="store_true", required=True, help="Use the live PAT service"
    )
    parser.parse_args()
    raise SystemExit(main())
