# helper.py

import json
import os
import re
from datetime import datetime
from functools import lru_cache
from typing import Optional

from bs4 import Tag

from .errors import ConfigError


def formatter(pattern, target, var_type):
    """
    Extract and convert a substring from the target string based on a regex pattern.

    Parameters:
        pattern (str): Regular expression pattern to match.
        target (str): String to extract data from.
        var_type (str): Type to convert the extracted data into ('integer', 'real', 'text').

    Returns:
        Any: Extracted and converted value, or None if no match is found or conversion fails.
    """
    # Search for the pattern in the target string
    match = re.search(pattern, target)
    if not match:
        return None  # Return None if no match is found

    # Determine whether to use a capture group or the entire match.
    # If multiple capture groups exist, pick the first non-empty one.
    if match.groups():
        value = next((g for g in match.groups() if g), None)
    else:
        value = match.group(0)  # Use the entire matched string if no capture groups

    if value is None:
        return None

    # Remove commas for numerical conversions to handle numbers like "1,234"
    if var_type in ['integer', 'real']:
        value = value.replace(',', '')

    try:
        # Convert the extracted value to the specified type
        if var_type == 'integer':
            return int(value)
        elif var_type == 'real':
            return float(value)
        elif var_type == 'text':
            return value
        else:
            # Raise an error if the var_type is not supported
            raise ValueError(f"Unsupported var_type: {var_type}")
    except (ValueError, TypeError):
        # Return None if conversion fails due to invalid data
        return None


def time_to_seconds(time_str: Optional[Tag]) -> Optional[str]:
    """Convert a time cell (seconds, M:SS or H:MM:SS) for the numeric formatter."""
    if time_str is None:
        return None
    text = time_str.get_text(strip=True)
    if not re.fullmatch(r"(?:[0-9]+:){0,2}[0-9]+(?:\.[0-9]+)?", text):
        return None
    parts = text.split(":")
    if len(parts) == 1:
        return text
    minutes, seconds = int(parts[-2]), float(parts[-1])
    if seconds >= 60 or (len(parts) == 3 and minutes >= 60):
        return None
    hours = int(parts[0]) if len(parts) == 3 else 0
    return str(hours * 3600 + minutes * 60 + seconds)


def zero_suppress(value):
    """
    Remove leading zeros from a numeric string.

    Parameters:
        value (str): Numeric string possibly with leading zeros.

    Returns:
        str: Numeric string without leading zeros.
    """
    return str(int(value))


def zero_fill(value):
    """
    Replace None with zero.

    Parameters:
        value (Any): Value to check.

    Returns:
        Any: Original value or zero if None.
    """
    return value if value is not None else 0


def get_weather(soup: Tag) -> str:
    """Read the weather icon label or the older inline weather text."""
    icon = soup.select_one(".Icon_Weather")
    if icon:
        label = icon.get("aria-label") or icon.get("title")
        if isinstance(label, str) and label:
            return label
    return soup.get_text(strip=True)


def get_title(soup: Optional[Tag]) -> Optional[str]:
    """Return the title attribute, if present."""
    value = soup.get("title") if soup is not None else None
    return value if isinstance(value, str) else None


def get_url(soup: Optional[Tag]) -> Optional[str]:
    """Return the link target, if present."""
    value = soup.get("href") if soup is not None else None
    return value if isinstance(value, str) else None


def count_tr(soup: Tag) -> int:
    """ Counting TR elements in the soup for filling head count.
    :param soup: bs4 object includes Table element.
    :return: Int object
    """
    return len(soup.select("tr")) - 1


def create_uid(race_id: Optional[str], horse_number: Optional[int]) -> Optional[str]:
    """
    Create a unique identifier by combining race ID and horse number.

    Parameters:
        race_id (str): Race identifier.
        horse_number (int): Horse number.

    Returns:
        str or None: Missing components cannot identify a runner.
    """
    if race_id is None or horse_number is None:
        return None
    if not str(race_id).strip() or not str(horse_number).strip():
        return None
    return f"{race_id}{str(horse_number).zfill(2)}"


def set_diff_times(records):
    """Compute margins using only the winner of this race, in any row order."""
    winner_time = next(
        (row["rap_time"] for row in records
         if row["rank"] == 1 and row["rap_time"] is not None),
        None,
    )
    for row in records:
        time = row["rap_time"]
        row["diff_time"] = None if winner_time is None or time is None else time - winner_time


def normalize_race_name(name: Optional[str]) -> Optional[str]:
    """Strip an edition prefix and a recognized grade, preserving other qualifiers."""
    if name is None:
        return None
    name = re.sub(r"^第[0-9０-９]+回\s*", "", name.strip())
    return re.sub(r"\s*[(（](?:J\.?\s*G|Jpn|G)(?:I{1,3}|[1-3ⅠⅡⅢ])[)）]$", "", name)


def convert_type(type_abbr):
    """
    Convert race type abbreviation to full form.

    Parameters:
        type_abbr (str): Abbreviation of the race type.

    Returns:
        str: Full form of the race type.
    """
    type_dict = {'芝': '芝', 'ダ': 'ダート', '障': '障害'}
    return type_dict.get(type_abbr, type_abbr)


def classify_length(length: Optional[int]) -> Optional[str]:
    """
    Classify race length into predefined categories.

    Parameters:
        length (int): Length of the race in meters.

    Returns:
        str: Category of the race length.
    """
    if length is None:
        return None
    if length < 1400:
        return 'Sprint'
    elif 1400 <= length < 1800:
        return 'Mile'
    elif 1800 <= length < 2200:
        return 'Intermediate'
    elif 2200 <= length < 2800:
        return 'Long'
    else:
        return 'Extended'


def concat(*args):
    """
    Concatenate multiple arguments into a single string.

    Parameters:
        *args: Arguments to concatenate.

    Returns:
        str: Concatenated string.
    """
    if any(value is None for value in args):
        return None
    return ''.join(map(str, args))


def fmt_date(date_str: Optional[str]) -> Optional[str]:
    """
    Format a date string from 'YYYYMMDD' to 'YYYY-MM-DD'.

    Parameters:
        date_str (str): Date string in 'YYYYMMDD' format.

    Returns:
        str: Formatted date string in 'YYYY-MM-DD' format.
    """
    if date_str is None:
        return None
    return datetime.strptime(date_str, '%Y%m%d').strftime('%Y-%m-%d')


@lru_cache(maxsize=None)
def load_config(data_type):
    """Load and validate a package configuration once per data type."""
    from .validation import validate_config

    if not isinstance(data_type, str) or not re.fullmatch(r"[a-z_]+", data_type):
        raise ConfigError(f"Invalid configuration name: {data_type}")
    config_path = os.path.join(os.path.dirname(__file__), "config", f"{data_type}.json")
    try:
        with open(config_path, encoding="utf-8") as stream:
            config = json.load(stream)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Cannot read {data_type}.json: {exc}") from exc
    validate_config(config, data_type)
    return config


def create_table_sql(data_type: Optional[str] = None) -> str:
    """Generate a SQLite table using the column constraints."""
    if data_type is None:
        raise ValueError("Data type is not specified.")
    definitions = []
    for col in load_config(data_type)["columns"]:
        name = col["col_name"]
        definition = f"{name} {col['var_type']}"
        if col.get("primary_key", name == "id"):
            definition += " PRIMARY KEY"
        if not col.get("nullable", True):
            definition += " NOT NULL"
        definitions.append(definition)
    return f"CREATE TABLE IF NOT EXISTS {data_type} ({', '.join(definitions)});"


def create_index_sql(data_type: Optional[str] = None) -> str:
    """Generate SQLite indexes for columns marked db_index."""
    if data_type not in ("entry", "result", "history", "odds"):
        raise ValueError(f"Unexpected data type: {data_type}")
    names = (col["col_name"] for col in load_config(data_type)["columns"] if col.get("db_index"))
    return " ".join(
        f"CREATE INDEX IF NOT EXISTS idx_{data_type}_{column} ON {data_type} ({column});"
        for column in names
    )
