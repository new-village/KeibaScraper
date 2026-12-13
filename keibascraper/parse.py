# parse.py

import json
import jq
from bs4 import BeautifulSoup, Tag

from keibascraper.helper import *


def parse_html(data_type, text, entity_id=None):
    """
    Parse HTML content based on the configuration for the specified data type.

    Parameters:
        data_type (str): Type of data to parse.
        text (str): HTML content to parse.
        entity_id (str, optional): Identifier for the data entity.

    Returns:
        list or dict: Parsed data as a list or dictionary.
    """
    parser = HTMLParser(data_type, text, entity_id)
    return parser.parse()


def parse_json(data_type, text, entity_id=None):
    """
    Parse JSON content based on the configuration for the specified data type.

    Parameters:
        data_type (str): Type of data to parse.
        text (str): JSON content to parse.
        entity_id (str, optional): Identifier for the data entity.

    Returns:
        list or dict: Parsed data as a list or dictionary.
    """
    parser = JSONParser(data_type, text, entity_id)
    return parser.parse()


class BaseParser:
    """
    Base parser class providing common functionality for HTML and JSON parsers.

    Attributes:
        data_type (str): Type of data to parse.
        text (str): Content to parse.
        entity_id (str, optional): Identifier for the data entity.
        config (dict): Parsing configuration loaded from the config file.
    """

    def __init__(self, data_type, text, entity_id):
        self.data_type = data_type
        self.text = text
        self.entity_id = entity_id
        self.config = load_config(data_type)
        self.columns = self.config.get('columns', [])
        self.selector = self.config['property'].get('selector', '')
        self.validator = self.config['property'].get('validator', '')

    def apply_pre_func(self, col, record):
        """
        Apply pre-processing function to the specified column in the record.

        Parameters:
            col (dict): Column configuration.
            record (dict): Record containing the data.

        Returns:
            Any: Processed value for the column.
        """
        value = record.get(col['col_name'])
        if 'pre_func' in col:
            func_name = col['pre_func']['name']
            args = [record.get(arg) for arg in col['pre_func']['args']]
            if any(arg is None for arg in args):
                return None
            func = globals().get(func_name)
            if not func:
                raise ValueError(f"Function {func_name} is not defined.")
            value = func(*args)
        elif isinstance(value, Tag):
            value = value.get_text(strip=True)
        return value

    def apply_post_func(self, col, record):
        """
        Apply post-processing function to the specified column in the record.

        Parameters:
            col (dict): Column configuration.
            record (dict): Record containing the data.

        Returns:
            Any: Processed value for the column.
        """
        value = record.get(col['col_name'])
        if 'post_func' in col:
            func_name = col['post_func']['name']
            args = [record.get(arg) for arg in col['post_func']['args']]
            func = globals().get(func_name)
            if not func:
                raise ValueError(f"Function {func_name} is not defined.")
            value = func(*args)
        return value

    def apply_format(self, col, value):
        """
        Apply formatting to the value based on the column configuration.

        Parameters:
            col (dict): Column configuration.
            value (Any): Value to format.

        Returns:
            Any: Formatted value.
        """
        if 'reg' in col and value is not None:
            value = formatter(col['reg'], value, col['var_type'])
        return value

    def add_entity_id(self, col, record):
        """
        Add entity ID to the record if specified in the column configuration.

        Parameters:
            col (dict): Column configuration.
            record (dict): Record containing the data.

        Returns:
            Any: Value with entity ID added if applicable.
        """
        if col.get('index') == 'entity_id':
            return self.entity_id
        else:
            return record.get(col['col_name'])


class HTMLParser(BaseParser):
    """
    Parser for processing HTML content.
    """

    def parse(self):
        """
        Parse the HTML content and extract data based on the configuration.

        Returns:
            list: List of dictionaries containing parsed data.

        Raises:
            RuntimeError: If the data is invalid or not found.
        """
        soup = BeautifulSoup(self.text, 'html.parser')

        # Check for invalid data indicators
        if self.is_invalid_data(soup):
            raise RuntimeError(f"No valid data found for {self.data_type} with ID {self.entity_id}")

        elements = soup.select(self.selector)
        if not elements:
            raise RuntimeError(f"No elements found for selector {self.selector}")

        records = []

        for element in elements:
            record = {}
            for col in self.columns:
                col_name = col['col_name']
                selector = col['selector']
                selected = element.select_one(selector)
                record[col_name] = selected

            # Apply pre-processing, formatting, and post-processing
            for col in self.columns:
                col_name = col['col_name']
                record[col_name] = self.apply_pre_func(col, record)
                record[col_name] = self.apply_format(col, record[col_name])
                record[col_name] = self.add_entity_id(col, record)
                record[col_name] = self.apply_post_func(col, record)

            has_real_value = False
            for col in self.columns:
                if col.get('selector') == 'null':
                    continue
                val = record.get(col['col_name'])
                if val is None:
                    continue
                if isinstance(val, str) and val.strip() == '':
                    continue
                has_real_value = True
                break

            if has_real_value:
                records.append(record)

        if not records:
            raise RuntimeError(f"No valid data found for {self.data_type} with ID {self.entity_id}")
        if self.data_type == "result":
            set_diff_times(records)
        return records

    def is_invalid_data(self, soup):
        """
        Check if the soup indicates invalid or missing data.

        Parameters:
            soup (BeautifulSoup): Parsed HTML content.

        Returns:
            bool: True if data is invalid, False otherwise.
        """
        # Check for a specific error message or missing validator element.
        # netkeiba error messages may include extra whitespace or surrounding text,
        # so match by substring instead of exact string.
        if soup.find(string=lambda s: isinstance(s, str) and "該当するデータはありません" in s):
            return True
        # Missing races can return another race from the same meeting.
        if self.data_type == "race_db" and self.entity_id:
            active = soup.select_one("div.race_num a.active[href]")
            if active:
                race_id = active["href"].rstrip("/").split("/")[-1]
                if race_id != self.entity_id:
                    return True
        if not soup.select_one(self.validator):
            return True
        return False

class JSONParser(BaseParser):
    """
    Parser for processing JSON content.
    """

    def parse(self):
        """
        Parse the JSON content and extract data based on the configuration.

        Returns:
            list: List of dictionaries containing parsed data.

        Raises:
            RuntimeError: If the data is invalid or not found.
        """
        try:
            data = json.loads(self.text)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Invalid JSON content for {self.data_type} with ID {self.entity_id}") from e

        # Check for invalid data indicators
        if self.is_invalid_data(data):
            raise RuntimeError(f"No valid data found for {self.data_type} with ID {self.entity_id}")

        # Each market can omit runners or list them in a different order.
        # Join by numeric horse number, preserving first-seen order.
        markets = jq.compile(self.selector).input(data).first()
        row_key = self.config["property"]["row_key"]
        rows = {}
        for col in self.columns:
            if col["selector"] == "null":
                continue
            try:
                pairs = jq.compile(col["selector"]).input(markets).all()
            except ValueError as exc:
                raise RuntimeError(f"Invalid {self.data_type} column {col['col_name']}") from exc
            for key, value in pairs:
                if not isinstance(key, str) or not key.isdecimal():
                    continue
                number = zero_suppress(key)
                if number == "0":
                    continue
                record = rows.setdefault(number, {row_key: number})
                record[col["col_name"]] = str(value) if value is not None else None

        if not rows:
            raise RuntimeError(f"No valid data found for {self.data_type} with ID {self.entity_id}")

        records = []
        for row in rows.values():
            # Keep the same order as the columns in create_table_sql().
            record = {col["col_name"]: row.get(col["col_name"]) for col in self.columns}
            # Apply pre-processing, formatting, and post-processing
            for col in self.columns:
                col_name = col['col_name']
                record[col_name] = self.apply_pre_func(col, record)
                record[col_name] = self.apply_format(col, record[col_name])
                record[col_name] = self.add_entity_id(col, record)
                record[col_name] = self.apply_post_func(col, record)

            records.append(record)
        return records

    def is_invalid_data(self, data):
        """
        Check if the JSON data indicates invalid or missing data.

        Parameters:
            data (dict): Parsed JSON content.

        Returns:
            bool: True if data is invalid, False otherwise.
        """
        # Check if 'data' key is missing or if 'error' key is present
        if not data.get('data') or data.get('error'):
            return True
        return False