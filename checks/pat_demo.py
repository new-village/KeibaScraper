"""Replay saved JRA demo files with requests. No network adapters or PAT credentials."""

import argparse
from collections.abc import Callable
from pathlib import Path

import requests

from checks import pat_http as pat
from keibascraper import PatError

ORIGIN = "https://pat.invalid/"


class Replay(requests.adapters.BaseAdapter):
    """Handle prepared requests in memory. Never delegate to an HTTP adapter."""

    def __init__(self, respond: Callable[[requests.PreparedRequest], bytes]) -> None:
        self.respond = respond

    def send(
        self, request: requests.PreparedRequest, *args: object, **kwargs: object
    ) -> requests.Response:
        response = requests.Response()
        response.request = request
        response.status_code = 200
        response._content = self.respond(request)
        return response

    def close(self) -> None:
        pass


def offline(respond: Callable[[requests.PreparedRequest], bytes]) -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    session.adapters.clear()
    session.mount(ORIGIN, Replay(respond))
    return session


def verify(root: Path) -> tuple[int, int]:
    """Check a local copy of the desktop demo without printing any rows."""
    files = {
        ORIGIN + name: root / "2017/data" / f"Req{name}.json"
        for name in ("Guide-all", "BasicRacecard", "ReceiptNum-day", "BetRefer-0001-1")
    }

    files.update(
        {
            ORIGIN + "first": root / "s-pat/pw_010_i.html",
            ORIGIN + "member": root / "s-pat/pw_080_i.html",
            ORIGIN + "app": root / "2017/pw_modern_i.html",
        }
    )

    def load(req: requests.PreparedRequest) -> bytes:
        if req.method != "GET" or req.url not in files:
            raise PatError("Unexpected demo request")
        return files[req.url].read_bytes()

    with offline(load) as session:

        def get(name: str) -> dict[str, object]:
            return pat.read(session.get(ORIGIN + name, allow_redirects=False))

        first = session.get(ORIGIN + "first")
        pat.check_landing(first)
        member = session.get(ORIGIN + "member").content.decode("cp932")
        app = session.get(ORIGIN + "app").content
        if (
            b"pw_080_i.html" not in first.content
            or not all(
                label in member for label in ("加入者番号", "暗証番号", "P-ARS", "pw_modern_i.html")
            )
            or b"<ui-view>" not in app
        ):
            raise PatError("Unrecognized demo navigation")

        # A synthetic Saturday matching the demo's Niigata meeting, not an actual race date.
        horses = pat.racecard(get("BasicRacecard"))
        pat.check_guide(get("Guide-all"), "2026122604030706", horses)
        day = get("ReceiptNum-day")
        receipts = pat.history(day)
        detail = get("BetRefer-0001-1")
        if pat.limit_yen(day) != pat.limit_yen(detail):
            raise PatError("Inconsistent demo purchase limits")
        if not any(
            r["category"] == "JRA"
            and r["receipt_number"] == detail.get("uk")
            and r["received_at"].strftime("%H%M") == detail.get("rti")
            for r in receipts
        ):
            raise PatError("Receipt not in demo history")
        return len(horses), len(receipts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Local desktop demo root containing s-pat and 2017")
    horses, receipts = verify(parser.parse_args().directory)
    print(f"Demo OK: {horses} runners, {receipts} receipts, matching receipt detail and purchase limit.")
