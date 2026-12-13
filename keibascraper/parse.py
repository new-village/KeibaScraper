"""Configuration-driven HTML and JSON parsers."""

import json

import jq
from bs4 import BeautifulSoup

from .errors import ConfigError, DataNotFoundError, ParseError, ValidationError
from .helper import formatter, load_config, set_diff_times, zero_suppress
from .validation import POST, PRE


def parse_html(data_type, text, entity_id=None):
    return HTMLParser(data_type, text, entity_id).parse()


def parse_json(data_type, text, entity_id=None):
    return JSONParser(data_type, text, entity_id).parse()


class BaseParser:
    def __init__(self, data_type, text, entity_id):
        self.data_type = data_type
        self.text = text
        self.entity_id = entity_id
        self.config = load_config(data_type)
        if self.config["property"]["mode"] != self.mode:
            raise ConfigError(f"{data_type}: expected {self.mode} mode")
        self.columns = self.config["columns"]
        self.selector = self.config["property"]["selector"]
        self.context = f"{data_type} with ID {entity_id}"

    def missing(self):
        return DataNotFoundError(f"No valid data found for {self.context}")

    @staticmethod
    def convert(col, value):
        if value is None:
            return None
        if "reg" in col:
            return formatter(col["reg"], value, col["var_type"])
        if col["var_type"] in ("integer", "real") and isinstance(value, str):
            return formatter(r"^(.+)$", value, col["var_type"])
        return value

    def record(self, row):
        """Process columns in definition order so derived fields can refer to earlier ones."""
        record = {}
        found = False
        for col in self.columns:
            key = col["col_name"]
            try:
                value = self.extract(row, col)
                if value is not None and value != "":
                    found = True
                if col.get("index") == "entity_id":
                    value = self.entity_id
                record[key] = value
                if "post_func" in col:
                    spec = col["post_func"]
                    value = POST[spec["name"]](*(record[arg] for arg in spec["args"]))
            except (ValueError, TypeError, OverflowError) as exc:
                raise ParseError(f"Cannot parse {key} for {self.context}: {exc}") from exc
            record[key] = col.get("default") if value is None else value
        # An injected ID or a default prize alone does not make a valid row.
        if not found:
            return None
        return record

    def finish(self, rows):
        parsed = (self.record(row) for row in rows)
        records = [row for row in parsed if row is not None]
        if not records:
            raise self.missing()
        if self.data_type == "result":
            set_diff_times(records)
        for i, row in enumerate(records):
            for col in self.columns:
                key = col["col_name"]
                value = row[key]
                if value is None:
                    if not col.get("nullable", True):
                        raise ValidationError(f"{self.context}, row {i}: {key} is required")
                elif "allowed_values" in col and value not in col["allowed_values"]:
                    raise ValidationError(f"{self.context}, row {i}: invalid {key} {value!r}")
        return records


class HTMLParser(BaseParser):
    mode = "html"

    def extract(self, element, col):
        if col.get("selector") == "null":
            return None
        for source in col.get("sources", (col,)):
            tag = element.select_one(source["selector"])
            if tag is None:
                continue
            if "pre_func" in col:
                value = PRE[col["pre_func"]["name"]](tag)
            else:
                attr = source.get("attribute", "text")
                value = tag.get_text(strip=True) if attr == "text" else tag.get(attr)
                if isinstance(value, list):
                    value = " ".join(value)
                if isinstance(value, str):
                    value = value.strip()
            if ("sources" in col or "attribute" in col) and value == "":
                continue
            value = self.convert(col, value)
            if value is not None:
                return value
        return None

    def parse(self):
        if not isinstance(self.text, (str, bytes)):
            raise ParseError(f"Invalid HTML content for {self.context}")
        soup = BeautifulSoup(self.text, "html.parser")
        if soup.find(string=lambda s: s and "該当するデータはありません" in s):
            raise self.missing()
        # Missing races can return another race from the same meeting.
        if self.data_type == "race_db" and self.entity_id:
            active = soup.select_one("div.race_num a.active[href]")
            if active and active["href"].rstrip("/").split("/")[-1] != self.entity_id:
                raise self.missing()
        if not soup.select_one(self.config["property"]["validator"]):
            raise self.missing()
        elements = soup.select(self.selector)
        if not elements:
            raise ParseError(f"No elements found for selector {self.selector} in {self.context}")
        return self.finish(elements)


class JSONParser(BaseParser):
    mode = "json"

    def extract(self, row, col):
        return self.convert(col, row.get(col["col_name"]))

    def parse(self):
        try:
            data = json.loads(self.text)
        except (ValueError, TypeError) as exc:
            raise ParseError(f"Invalid JSON content for {self.context}") from exc
        if not isinstance(data, dict):
            raise ParseError(f"Expected JSON object for {self.context}")
        if not data.get("data") or data.get("error"):
            raise self.missing()

        # Markets may omit runners or list them in different orders.
        try:
            markets = jq.compile(self.selector).input(data).first()
        except (ValueError, StopIteration) as exc:
            raise ParseError(f"Invalid markets for {self.context}") from exc
        if not markets:
            raise self.missing()
        if not isinstance(markets, dict):
            raise ParseError(f"Expected a market object for {self.context}")
        row_key = self.config["property"]["row_key"]
        rows = {}
        for col in self.columns:
            if col["selector"] == "null":
                continue
            try:
                pairs = jq.compile(col["selector"]).input(markets).all()
                for key, value in pairs:
                    if not isinstance(key, str) or not key.isdecimal():
                        continue
                    number = zero_suppress(key)
                    if number == "0":
                        continue
                    record = rows.setdefault(number, {row_key: number})
                    record[col["col_name"]] = str(value) if value is not None else None
            except (ValueError, TypeError) as exc:
                raise ParseError(f"Invalid {col['col_name']} for {self.context}") from exc

        return self.finish(rows.values())
