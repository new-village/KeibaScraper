"""Run PatClient against the public PC demo or its saved files. No account or live POST."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit

import requests

import keibascraper as ks
from keibascraper import _pat_data as data
from keibascraper._pat_http import Desktop, MemberForm, landing

DEMO = "https://jra.jp/IPAT_TAIKEN/"
# The fixture gives meeting, day, weekday and race but no year. Never use this ID on JRA.
RID = "2026122604030706"
SAMPLES = {
    "1003": "Information",
    "3001": "ReceiptNum-day",
    "3002": "BetRefer-0001-1",
    "4002": "BasicRacecard",
    "1004": "Guide-all",
}
BETS = [
    ks.PatBet(bet_type="win", numbers=(1,), amount_yen=100),
    ks.PatBet(bet_type="place", numbers=(18,), amount_yen=100),
    ks.PatBet(bet_type="bracket", numbers=(8, 8), amount_yen=100),
    ks.PatBet(bet_type="quinella", numbers=(1, 2), amount_yen=100),
    ks.PatBet(bet_type="wide", numbers=(3, 4), amount_yen=100),
    ks.PatBet(bet_type="exacta", numbers=(2, 1), amount_yen=100),
    ks.PatBet(bet_type="trio", numbers=(1, 2, 3), amount_yen=100),
    ks.PatBet(bet_type="trifecta", numbers=(18, 2, 1), amount_yen=100),
]


def _check(ok: bool) -> None:
    if not ok:
        raise ks.PatError("Unexpected desktop demo data")


@contextmanager
def saved(root: Path) -> Iterator[str]:
    """Exercise requests over loopback. Serve only the demo assets used below."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            key = urlsplit(self.path).path.lstrip("/")
            if not re.fullmatch(
                r"s-pat/pw_0[18]0_i\.html|tmpl/080_\w+\.js|2017/(?:pw_modern_i\.html|"
                r"tmpl/scripts_\d+\.js|data/Req[\w-]+\.json)",
                key,
            ):
                self.send_error(404)
                return
            path = (root / key).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                self.send_error(404)
                return
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            worker.join()


class ReceiptAdapter(requests.adapters.BaseAdapter):
    """The demo produces its receipt locally. This adapter never opens a socket."""

    def __init__(self, receipt: str, clock: str) -> None:
        self.receipt = receipt
        self.clock = clock
        self.count = 0

    def send(
        self, request: requests.PreparedRequest, *args: object, **kwargs: object
    ) -> requests.Response:
        _check(request.method == "POST" and request.url == Demo.order_url)
        if not isinstance(request.body, bytes):
            raise ks.PatError("Missing demo order")
        order = json.loads(request.body)
        _check(order["race_id"] == RID)
        rows = order["nb"]
        total = sum(int(row[24:], 16) * 100 for row in rows)
        reply = {
            "nb": rows,
            "tot": f"{total:012d}",
            "erc": "000",
            "uk": self.receipt,
            "rti": self.clock,
            "sbn": f"{len(rows):05d}",
            "ss": None,
            "ch": None,
        }
        self.count += 1
        result = requests.Response()
        result.url = str(request.url)
        result.status_code = 200
        result._content = json.dumps(reply).encode()
        return result

    def close(self) -> None:
        pass


class Demo(Desktop):
    order_url = "https://demo.invalid/receipt"
    base: str
    receipt: str
    clock: str
    count = 0

    def _request(
        self, path: str, fields: dict[str, str] | None = None, *, api: bool = False
    ) -> requests.Response:
        raise ks.PatError("Live transport disabled")

    def get(self, path: str) -> requests.Response:
        self.count += 1
        response = self.http.get(self.base + path, timeout=10, allow_redirects=False)
        if response.status_code != 200:
            self.login_error = f"Demo HTTP {response.status_code}"
            raise ks.PatError(self.login_error)
        return response

    def login(self, subscriber_id: str, pin: str, pars_number: str, inet_id: str) -> None:
        # The demo's two forms navigate via GET. Never put even dummy credentials in a URL.
        self.login_error = "Cannot read the public demo landing page"
        first = self.get("s-pat/pw_010_i.html")
        landing(first, "pw_080_i.html", "get")
        self.login_error = "Cannot verify the demo member form"
        member = self.get("s-pat/pw_080_i.html").content.decode("cp932")
        form = MemberForm(member)
        _check(form.target == "../2017/pw_modern_i.html" and form.hidden("uf") == "1")
        scripts = [v[3:] for v in form.scripts if re.fullmatch(r"\.\./tmpl/080_\w+\.js", v)]
        _check(len(scripts) == 1)
        source = re.sub(rb"\s+", b"", self.get(scripts[0]).content)
        _check(b"ReqModernFrame();return;" in source and b"document.FORM5.submit()" in source)
        self.login_error = "Cannot verify the demo menu"
        app = self.get("2017/pw_modern_i.html?uf=1").content.decode("utf-8")
        assets = re.findall(r'src="(tmpl/scripts_\d+\.js)"', app)
        _check("<ui-view>" in app and len(assets) == 1)
        js = self.get("2017/" + assets[0]).content.decode("utf-8")
        # Read only fixed demo receipt fields. No JS runtime, eval, or request to a payment URL.
        result = re.search(r'\.uk="([0-9]{4})",\w+\.rti="([0-9]{4})"', js)
        if (
            not result
            or "function makeNbArray(" not in js
            or ".ss=null" not in js
            or ".ch=null" not in js
        ):
            raise ks.PatError("Unrecognized local demo receipt generator")
        self.receipt, self.clock = result.groups()
        self.adapter = ReceiptAdapter(self.receipt, self.clock)
        self.http.mount(self.order_url, self.adapter)
        self._verify_menu()

    def query(self, operation: str, **params: str) -> dict[str, object]:
        if operation == "3003":
            # The saved demo exposes the same limit in the day's receipt summary.
            operation = "3001"
            params = {"reqk": "1"}
        expected = {
            "3001": {"reqk": "1"},
            "3002": {"uk": "0001", "reqk": "1"},
            "1004": {"reqc": "0"},
            "4002": {"tr": "A06"},
        }
        _check(params == expected.get(operation, {}))
        return data.read(self.get("2017/data/Req" + SAMPLES[operation] + ".json"))

    def check_entry(self, rid: str) -> None:
        _check(rid == RID)


class DemoClient(ks.PatClient):
    """Developer-only fixture. All public operations are inherited unchanged."""

    def __init__(self, base: str):
        _check(base == DEMO or bool(re.fullmatch(r"http://127\.0\.0\.1:\d+/", base)))
        super().__init__(subscriber_id="5" + "0" * 7, pin="0" * 4, pars_number="0" * 4, inet_id="X" * 8)
        self.base = base

    def _connect(self) -> Demo:
        self.demo = Demo(self._stack)
        self.demo.base = self.base
        if self.base != DEMO:
            self.demo.http.proxies.clear()
        return self.demo


def verify(base: str) -> None:
    with DemoClient(base) as pat:
        limit, history = pat.balance(), pat.history()
        detail = pat.demo.query("3002", uk="0001", reqk="1")
        _check(limit == data.limit_yen(detail))
        _check(
            any(
                row["category"] == "JRA"
                and row["receipt_number"] == detail.get("uk")
                and row["received_at"].strftime("%H%M") == detail.get("rti")
                for row in history
            )
        )
        before = pat.demo.count
        results = [pat.purchase(ks.PatOrder(RID, BETS)), pat.purchase(RID, [BETS[0]])]
        _check(
            all(r["status"] == "accepted" and r["receipt_number"] == pat.demo.receipt for r in results)
        )
        _check([r["total_amount_yen"] for r in results] == [800, 100])
        _check(pat.demo.adapter.count == 2)
        _check(pat.demo.count == before + 4)  # Only guide and card for each order.
        _check(pat.balance() == limit and pat.history() == history)
    _check(not pat.demo.http.cookies and pat._credentials is None)
    print(
        f"Demo OK. {pat.demo.count} GETs, 2 in-memory POSTs, 0 network POSTs, {limit} yen, {len(history)} receipts, matching detail."
    )
    print("Both purchase signatures passed. Eight markets, simulated receipts only, unchanged history.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--online", action="store_true", help="GET public demo files only")
    inputs.add_argument("directory", nargs="?", type=Path, help="Saved desktop demo root")
    args = parser.parse_args()
    try:
        if args.online:
            verify(DEMO)
        else:
            with saved(args.directory) as address:
                verify(address)
    except ks.PatError as error:
        raise SystemExit(str(error)) from None
