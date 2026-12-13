# load.py

import random
import time
from types import ModuleType
from typing import List, Literal, Optional, Tuple, Type, Union, overload

import requests
from bs4 import UnicodeDammit

browser_requests: Optional[ModuleType]
try:
    from curl_cffi import requests as browser_requests
except ImportError:  # pragma: no cover - optional transport dependency may be absent
    browser_requests = None

from .errors import FetchError
from .records import EntryData, HorseData, LoadData, OddsData, ResultData
from .helper import load_config
from .parse import parse_html, parse_json

HTTP_ERRORS: Tuple[Type[Exception], ...] = (requests.RequestException,)
if browser_requests is not None:
    HTTP_ERRORS += (browser_requests.exceptions.RequestException,)


DEFAULT_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/124.0.0.0 Safari/537.36'
    ),
    'Accept': (
        'text/html,application/xhtml+xml,application/xml;q=0.9,'
        'image/avif,image/webp,image/apng,*/*;q=0.8'
    ),
    'Accept-Language': 'ja,en-US;q=0.9,en;q=0.8',
    'Connection': 'keep-alive',
}


@overload
def load(data_type: Literal["entry"], entity_id: str) -> EntryData: ...


@overload
def load(data_type: Literal["result"], entity_id: str) -> ResultData: ...


@overload
def load(data_type: Literal["horse"], entity_id: str) -> HorseData: ...


@overload
def load(data_type: Literal["odds"], entity_id: str) -> OddsData: ...


@overload
def load(data_type: str, entity_id: str) -> LoadData: ...


def load(data_type: str, entity_id: str) -> LoadData:
    """
    Load data from netkeiba.com based on the specified data type and entity ID.
    """
    loader = _loader_for(data_type)(entity_id)
    try:
        return loader.load()
    finally:
        loader.session.close()


def _loader_for(data_type):
    loaders = {
        'entry': EntryLoader,
        'odds': OddsLoader,
        'result': ResultLoader,
        'horse': HorseLoader,
    }

    loader_class = loaders.get(data_type)
    if not loader_class:
        raise ValueError(f"Unexpected data type: {data_type}")

    return loader_class


def race_list(year: Union[int, str], month: Union[int, str]) -> List[str]:
    """ collect arguments race id. """
    calc = CalendarLoader(year, month)
    return calc.load()


def _create_session():
    """Create an HTTP session that can reach netkeiba's Akamai-protected DB pages."""
    if browser_requests is not None:
        session = browser_requests.Session(impersonate='chrome124')
    else:
        session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    return session


def _response_text(response):
    """Return response text with reliable Japanese encoding detection across transports."""
    apparent_encoding = getattr(response, 'apparent_encoding', None)
    if apparent_encoding:
        response.encoding = apparent_encoding
        return response.text

    content = getattr(response, 'content', None)
    if content:
        return UnicodeDammit(content).unicode_markup

    return response.text


class BaseLoader:
    def __init__(self, entity_id, client=None, force_refresh=False):
        self.entity_id = entity_id
        self.client = client
        self.force_refresh = force_refresh
        self.session = _create_session() if client is None else None

    def read_page(self, kind, parse):
        url = self.create_url(load_config(kind)["property"]["url"])
        if self.client is not None and self.client._cache is not None:
            return self.client._cache.read(
                kind, self.entity_id, url, self.load_contents, parse, self.force_refresh
            )
        return parse(self.load_contents(url))

    def create_url(self, base_url):
        return base_url.replace('{ID}', self.entity_id)

    def load_contents(self, url):
        headers = {"Referer": self._referer_for(url)}
        if self.client is not None:
            return self.client._request(url, headers)
        time.sleep(random.uniform(2, 3))

        try:
            response = self.session.get(url, headers=headers, timeout=20)
            response.raise_for_status()
            return _response_text(response)
        except HTTP_ERRORS as e:
            raise FetchError(f"Failed to load contents from {url}") from e

    def _referer_for(self, url):
        if 'db.netkeiba.com' in url:
            return 'https://db.netkeiba.com/'
        if 'race.netkeiba.com' in url:
            return 'https://race.netkeiba.com/'
        return 'https://www.netkeiba.com/'


class EntryLoader(BaseLoader):
    def load(self):
        return self.read_page("entry", lambda page: (
            parse_html("race", page, self.entity_id),
            parse_html("entry", page, self.entity_id),
        ))


class OddsLoader(BaseLoader):
    def load(self):
        return self.read_page("odds", lambda page: parse_json("odds", page, self.entity_id))


class ResultLoader(BaseLoader):
    def load(self):
        return self.read_page("result", lambda page: (
            parse_html("race_db", page, self.entity_id),
            parse_html("result", page, self.entity_id),
        ))


class HorseLoader(BaseLoader):
    def load(self):
        horse = self.read_page("horse", lambda page: parse_html("horse", page, self.entity_id))
        history = self.read_page("history", lambda page: parse_html("history", page, self.entity_id))
        return horse, history


class CalendarLoader(BaseLoader):
    def __init__(self, year, month, client=None, force_refresh=False):
        self.year = year
        self.month = month
        self.entity_id = f"{year}-{str(month).zfill(2)}"
        self.client = client
        self.force_refresh = force_refresh

    def create_url(self, base_url):
        return base_url.format(year=self.year, month=self.month)

    def load(self):
        return self.read_page("cal", self._parse_calendar)

    def _parse_calendar(self, content):
        return self.expand_race_ids(parse_html("cal", content))

    def load_contents(self, url):
        if self.client is not None:
            return self.client._request(url, {"Referer": "https://sports.yahoo.co.jp/"}, calendar=True)
        try:
            headers = dict(DEFAULT_HEADERS)
            headers['Referer'] = 'https://sports.yahoo.co.jp/'
            response = requests.get(url, headers=headers, timeout=20)
            response.raise_for_status()
            return _response_text(response)
        except requests.RequestException as e:
            raise FetchError(f"Failed to load contents from {url}") from e
    
    def expand_race_ids(self, input_data):
        race_ids = []
        for item in input_data:
            race_id = item.get('race_id')
            if not race_id:
                print(f"Warning: Item {item} does not contain 'race_id'. Skipping.")
                continue
            
            if len(race_id) == 8:
                base_id = '20' + race_id
                expanded_ids = [f"{base_id}{str(i).zfill(2)}" for i in range(1, 13)]
                race_ids.extend(expanded_ids)
            else:
                print(f"Warning: race_id '{race_id}' has invalid length ({len(race_id)}). Skipping.")
        
        return race_ids
