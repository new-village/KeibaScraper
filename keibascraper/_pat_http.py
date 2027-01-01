"""Isolated desktop PAT session. Only documented read operations can reach the network."""

from __future__ import annotations

import http.client
import logging
import os
import re
from contextlib import ExitStack
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin

import requests

from . import _pat_data as data
from . import jra
from .client import Client
from .errors import PatError
from .records import PatPurchase, PatReceipt

ORIGIN = "https://www.ipat.jra.go.jp/"
_MEMBER = "pw_080_i.cgi"
_MENU = "2017/pw_890_i.cgi"
_FIELDS = {"1003": set(), "3003": set(), "3001": {"reqk"}, "1004": {"reqc"}, "4002": {"tr"}}


def _require(condition: bool) -> None:
    if not condition:
        raise PatError("Unsupported PAT response")


def _debugging() -> bool:
    return bool(
        http.client.HTTPConnection.debuglevel
        or http.client.HTTPSConnection.debuglevel
        or logging.getLogger("urllib3.connectionpool").isEnabledFor(logging.DEBUG)
        or logging.getLogger("requests").isEnabledFor(logging.DEBUG)
    )


def _var(source: str, name: str) -> str:
    values = re.findall(r"""\b""" + re.escape(name) + r"""\s*=\s*["']([^"']+)["']""", source)
    _require(len(values) == 1)
    return str(values[0])


class MemberForm(HTMLParser):
    """Read the member form without executing scripts or accepting agreements."""

    def __init__(self, source: str) -> None:
        super().__init__()
        self.fields: dict[str, dict[str, str]] = {}
        self.scripts: list[str] = []
        # The PC form contains an empty outlet for later messages.
        self.feed(
            re.sub(r"""<div\s+id=["']switch_area["']>\s*</div>""", "", source, flags=re.IGNORECASE)
        )
        self.close()
        for key, kind in (("i", "text"), ("p", "password"), ("r", "text")):
            _require(self.fields.get(key, {}).get("type", "").lower() == kind)
        _require(_var(source, "g080_cAuthReqId") == "1001")
        _require(_var(source, "g080_cFrameReqId") == "1002")
        self.target = _var(source, "g080_cFrameURL")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = {k: v or "" for k, v in attrs}
        name = fields.get("name", "")
        if tag == "input" and name in ("i", "p", "r", "inetid", "uh", "uf", "ckn"):
            # The navigation form can also contain empty placeholders filled after login.
            if name in ("inetid", "uh") and not fields.get("value"):
                return
            _require(name not in self.fields)
            self.fields[name] = fields
        if tag == "script" and "src" in fields:
            self.scripts.append(fields["src"])
        if fields.get("id") in ("contract_area", "switch_area"):
            _require("display:none" in fields.get("style", "").replace(" ", "").lower())

    def hidden(self, name: str) -> str:
        field = self.fields.get(name, {})
        _require(field.get("type", "").lower() == "hidden")
        return field.get("value", "")


def _token(value: object, width: int) -> str:
    if not isinstance(value, str) or len(value) != width or not value.isascii() or not value.isalnum():
        raise PatError("Invalid PAT session field")
    return value


def landing(response: requests.Response, expected: str, method: str) -> None:
    data.check_landing(response)
    text = response.content.decode("cp932", errors="replace")
    _require(urljoin(ORIGIN, _var(text, "URL")) == urljoin(ORIGIN, expected))
    _require(
        bool(re.search(r"""<form\b[^>]*\bmethod=["']""" + method + r"""["']""", text, re.IGNORECASE))
    )


class Desktop:
    """One client, one fresh cookie jar. No redirects, automatic retries or third-party URLs."""

    # The demo exposes order records but no live submission contract.
    # An offline transport may supply a destination for those records.
    order_url: str | None = None
    login_error = "PAT login failed before entering the INET-ID"

    def __init__(self, stack: ExitStack) -> None:
        _require(not _debugging())
        self.http = stack.enter_context(requests.Session())
        self.http.trust_env = False  # Do not send .netrc credentials.
        self.http.proxies.update(requests.utils.get_environ_proxies(ORIGIN))
        self.http.verify = os.getenv("REQUESTS_CA_BUNDLE") or os.getenv("CURL_CA_BUNDLE") or True
        self.http.headers.update({"Accept-Language": "ja", "Cache-Control": "no-store"})
        self._state: dict[str, str] = {}
        self._pending: requests.PreparedRequest | None = None
        self._landing: requests.Response | None = None
        stack.callback(self.clear)

    def clear(self) -> None:
        self._pending = None
        self._state.clear()
        self._landing = None
        self.http.cookies.clear()

    def _request(
        self, path: str, fields: dict[str, str] | None = None, *, api: bool = False
    ) -> requests.Response:
        _require(not _debugging())
        url = ORIGIN + path
        headers = {}
        if fields is not None:
            headers["Origin"] = ORIGIN.rstrip("/")
            headers["Referer"] = ORIGIN + (_MENU if api else _MEMBER if path == _MENU else "")
            headers["Content-Type"] = (
                "application/json;charset=UTF-8" if api else "application/x-www-form-urlencoded"
            )
        response = self.http.request(
            "GET" if fields is None else "POST",
            url,
            headers=headers,
            data=None if fields is None else urlencode(fields),
            allow_redirects=False,
            timeout=10,
        )
        if response.status_code == 403:
            raise PatError("PAT access denied")
        _require(response.status_code == 200 and response.url == url)
        # When the site closes mid-session it can return a notice in place of the expected page.
        if path in (_MEMBER, _MENU):
            body = response.content.removeprefix(b"\xef\xbb\xbf").lstrip()
            if not body.startswith((b"{", b"[")):
                data.check_hours(body)
        return response

    def preflight(self) -> None:
        try:
            response = self._request("")
            landing(response, _MEMBER, "post")
        except PatError as error:
            # Only the fixed errors from the public preflight may cross this boundary.
            self.login_error = str(error)
            raise
        self._landing = response

    def _member(self, inet_id: str) -> MemberForm:
        if self._landing is None:
            self.preflight()
        self._landing = None
        self.login_error = "PAT member form could not be verified. Do not retry automatically"
        response = self._request(_MEMBER, {"inetid": inet_id})
        form = MemberForm(response.content.decode("cp932", errors="replace"))
        _require(urljoin(ORIGIN + _MEMBER, form.target) == ORIGIN + _MENU)
        self._state = {"inetid": _token(form.hidden("inetid"), 8), "uh": _token(form.hidden("uh"), 6)}
        # Only support a first-party script explicitly declaring the plain
        # member-field mapping. Stop before the PIN if it differs or is absent.
        scripts = [urljoin(ORIGIN, src) for src in form.scripts]
        paths = [
            url.removeprefix(ORIGIN)
            for url in scripts
            if url.startswith(ORIGIN) and re.fullmatch(r"tmpl/080_\w+\.js", url.removeprefix(ORIGIN))
        ]
        _require(len(paths) == 1)
        script = self._request(paths[0]).content
        compact = re.sub(rb"\s+", b"", script)
        mapping = b"cUserInfoCode=document.FORM1.i.value+document.FORM2.p.value+document.FORM3.r.value;"
        _require(compact.count(mapping) == 1 and b"ReqModernFrame();return;" not in compact)
        tail = compact.split(mapping, 1)[1]
        _require(
            tail.startswith(
                b'cPostData="reqid="+cReqIdCode+"&inetid="+cInetIdCode+"&uh="+cOperationDateCode+"&u="+cUserInfoCode;'
            )
        )
        _require(b'g080_oXMLHttpReq.open("POST",g080_cFrameURL)' in tail)
        _require(b"g080_oXMLHttpReq.send(cPostData)" in tail)
        return form

    def login(self, subscriber_id: str, pin: str, pars_number: str, inet_id: str) -> None:
        form = self._member(inet_id)
        self.login_error = "PAT member authentication unverified. Do not retry automatically"
        auth = data.read(
            self._request(
                _MENU, {"reqid": "1001", **self._state, "u": subscriber_id + pin + pars_number}
            )
        )
        self.login_error = "PAT menu unverified. Do not retry automatically"
        data.limit_yen(auth)
        self._state.update(u=_token(auth.get("u"), 12), nm=_token(auth.get("nm"), 6))
        frame = {"reqid": "1002", **self._state, "mzj": str(auth["mzj"]), "fidf": "1"}
        if "mli" in auth:
            frame["mli"] = _token(auth["mli"], 31)
        if "ckn" in form.fields:
            frame["ckn"] = _token(form.hidden("ckn"), 11)
        menu = self._request(_MENU, frame).content.decode("utf-8")
        _require("<ui-view>" in menu)
        # If the menu issues a new operation value use it on every subsequent read.
        if re.search(r"\bcOperationDate\s*=", menu):
            self._state["uh"] = _token(_var(menu, "cOperationDate"), 6)
        self._verify_menu()

    def _verify_menu(self) -> None:
        self.query("1003")
        self.balance()

    def logout(self) -> None:
        # The desktop demo's logout route is local. No server URL is inferred.
        self.clear()

    def query(self, operation: str, **params: str) -> dict[str, object]:
        _require(operation in _FIELDS and set(params) == _FIELDS[operation])
        _require(set(self._state) == {"inetid", "uh", "u", "nm"})
        fields = {"reqid": operation, **self._state, **params}
        if operation not in ("1003", "1004"):
            del fields["nm"]
        # A response can advance the session token. Never reuse it after an ambiguous reply.
        self._state.pop("u")
        result = data.read(self._request(_MENU, fields, api=True))
        self._state["u"] = _token(result.get("u"), 12)
        return result

    def balance(self) -> int:
        return data.limit_yen(self.query("3003"))

    def history(self) -> list[PatReceipt]:
        return data.history(self.query("3001", reqk="1"))

    def check_entry(self, rid: str) -> None:
        day = datetime.strptime(rid[:8], "%Y%m%d").date()
        if (day - jra.today()).days not in (0, 1):
            raise PatError("Expected today's or tomorrow's JRA race (JST)")
        with Client(retries=0) as public:
            public.load("entry", rid)

    @property
    def can_submit(self) -> bool:
        # Never allow the default network adapter to handle a simulated order.
        return (
            self.order_url is not None
            and self.order_url in self.http.adapters
            and not isinstance(self.http.get_adapter(self.order_url), requests.adapters.HTTPAdapter)
        )

    def prepare(self, order: PatPurchase) -> None:
        _require(self._pending is None and self.can_submit and not _debugging())
        rid = order["race_id"]
        guide = self.query("1004", reqc="0")
        card = self.query("4002", tr=data.card_key(guide, rid))
        data.check_guide(guide, rid, data.racecard(card), order["bets"])
        cart = {"race_id": rid, "nb": data.lines(order), "tot": f"{order['total_amount_yen']:012d}"}
        request = self.http.prepare_request(requests.Request("POST", self.order_url, json=cart))
        _require(request.method == "POST" and request.url == self.order_url)
        data.check_body(request.body, order)
        self._pending = request

    def confirm(self, order: PatPurchase, *, timeout: int | None) -> str | None:
        # Consume once, even on a lost reply. Never re-encode the reviewed request.
        request, self._pending = self._pending, None
        if (
            request is None
            or not self.can_submit
            or request.method != "POST"
            or request.url != self.order_url
            or _debugging()
        ):
            raise PatError("No verified PAT order")
        data.check_body(request.body, order)
        response = self.http.send(
            request, allow_redirects=False, timeout=10 if timeout is None else timeout / 1000
        )
        _require(response.url == request.url)
        return data.receipt(data.read(response), order)
