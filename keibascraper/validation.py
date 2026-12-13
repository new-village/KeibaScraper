"""Validate packaged extraction rules before processing a response."""

import inspect
import re
from string import Formatter
from typing import Any, Dict

import jq
import soupsieve

from .errors import ConfigError
from .helper import (classify_length, concat, convert_type, count_tr, create_uid,
                     fmt_date, get_title, get_url, get_weather, time_to_seconds, zero_fill)


PRE = {f.__name__: f for f in (get_title, get_url, get_weather, count_tr, time_to_seconds)}
POST = {f.__name__: f for f in (classify_length, concat, convert_type, create_uid, fmt_date, zero_fill)}
TYPES = {"text": (str,), "integer": (int,), "real": (float, int)}
COLUMN_KEYS = {
    "col_name", "alias", "selector", "sources", "attribute", "var_type", "index",
    "reg", "pre_func", "post_func", "description", "default", "nullable",
    "allowed_values", "primary_key", "db_index",
}


def _require(ok, path, message):
    if not ok:
        raise ConfigError(f"{path}: {message}")


def _string(value):
    return isinstance(value, str) and bool(value.strip())


def _selector(value, mode, path):
    _require(_string(value), path, "expected a selector")
    try:
        if mode == "html":
            soupsieve.compile(value)
        else:
            jq.compile(value)
    except (soupsieve.SelectorSyntaxError, NotImplementedError, ValueError) as exc:
        raise ConfigError(f"{path}: invalid {mode} selector: {exc}") from exc


def _check_sources(col, mode, path):
    if "sources" in col:
        sources = col["sources"]
        _require(mode == "html" and isinstance(sources, list) and sources, path,
                 "sources must be a nonempty HTML source list")
        _require(not {"selector", "attribute", "pre_func"}.intersection(col), path,
                 "sources replaces selector, attribute and pre_func")
        for i, source in enumerate(sources):
            loc = f"{path}.sources[{i}]"
            _require(isinstance(source, dict) and set(source) <= {"selector", "attribute"},
                     loc, "expected selector and optional attribute")
            _selector(source.get("selector"), mode, loc)
            _require(_string(source.get("attribute", "text")), loc, "invalid attribute")
    else:
        selector = col.get("selector")
        if selector != "null":
            _selector(selector, mode, path)
        if "attribute" in col:
            _require(mode == "html" and selector != "null" and "pre_func" not in col
                     and _string(col["attribute"]), path, "invalid attribute or pre_func conflict")


def _check_constraints(col, path):
    kind = col.get("var_type")
    _require(isinstance(kind, str) and kind in TYPES, path, "invalid var_type")
    for key in ("nullable", "primary_key", "db_index"):
        _require(isinstance(col.get(key, False), bool), path, f"{key} must be boolean")
    if "index" in col:
        _require(col["index"] in ("entity_id", col["col_name"]), path, "invalid index")
    if "description" in col:
        _require(isinstance(col["description"], str), path, "invalid description")
    if "reg" in col:
        _require(_string(col["reg"]), path, "expected a regex")
        try:
            re.compile(col["reg"])
        except re.error as exc:
            raise ConfigError(f"{path}: invalid regex: {exc}") from exc

    allowed = col.get("allowed_values")
    if "allowed_values" in col:
        _require(isinstance(allowed, list) and allowed and
                 all(type(v) in TYPES[kind] for v in allowed), path, "invalid allowed_values")
    if "default" in col:
        value = col["default"]
        if value is None:
            _require(col.get("nullable", True), path, "null default on required column")
        else:
            _require(type(value) in TYPES[kind] and (allowed is None or value in allowed),
                     path, "invalid default")


def _check_function(spec, registry, available, path):
    _require(isinstance(spec, dict), path, "invalid function")
    name, args = spec.get("name"), spec.get("args")
    _require(isinstance(name, str) and name in registry, path, f"unknown function {name}")
    _require(isinstance(args, list) and args and
             all(isinstance(a, str) and a in available for a in args),
             path, "unknown or forward argument reference")
    try:
        inspect.signature(registry[name]).bind(*args)
    except TypeError as exc:
        raise ConfigError(f"{path}: invalid arguments for {name}") from exc


def validate_config(config: Dict[str, Any], name: str = "config") -> None:
    """Raise ConfigError with a field path if a decoded JSON definition is invalid."""
    _require(isinstance(config, dict), name, "expected an object")
    prop, columns = config.get("property"), config.get("columns")
    if not isinstance(prop, dict):
        raise ConfigError(f"{name}: missing property")
    mode = prop.get("mode")
    _require(mode in ("html", "json"), name, "invalid mode")
    _require(set(prop) <= {"entry", "url", "mode", "selector", "validator", "row_key"},
             name, "unknown property option")
    _require(_string(prop.get("url")) and _string(prop.get("entry")), name, "missing url or entry")
    try:
        fields = {key for _, key, _, _ in Formatter().parse(prop["url"]) if key is not None}
    except ValueError as exc:
        raise ConfigError(f"{name}.property.url: invalid template") from exc
    expected = {"year", "month"} if prop["entry"] == "cal" else {"ID"}
    _require(fields == expected, f"{name}.property.url", f"expected placeholders {expected}")
    _selector(prop.get("selector"), mode, f"{name}.property.selector")
    if mode == "html":
        _selector(prop.get("validator"), mode, f"{name}.property.validator")
    if not isinstance(columns, list) or not columns:
        raise ConfigError(f"{name}: expected nonempty columns")
    seen = set()
    sql_names = set()
    for i, col in enumerate(columns):
        path = f"{name}.columns[{i}]"
        _require(isinstance(col, dict), path, "expected a column")
        key = col.get("col_name")
        _require(_string(key) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key),
                 path, "invalid col_name")
        path = f"{name}.{key}"
        _require(key.lower() not in sql_names, path, "duplicate column")
        sql_names.add(key.lower())
        seen.add(key)
        _require(set(col) <= COLUMN_KEYS, path, f"unknown options {set(col) - COLUMN_KEYS}")
        _check_sources(col, mode, path)
        _check_constraints(col, path)
        if "pre_func" in col:
            _require(mode == "html" and col["selector"] != "null", path, "expected HTML selector")
            _check_function(col["pre_func"], PRE, {key}, path)
        if "post_func" in col:
            _check_function(col["post_func"], POST, seen, path)
    if mode == "json":
        _require(_string(prop.get("row_key")) and prop["row_key"] in seen, name, "invalid row_key")
    _require(sum(c.get("primary_key", c["col_name"] == "id") for c in columns) <= 1,
             name, "multiple primary keys")
