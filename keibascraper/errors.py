"""Public errors. Existing callers catching RuntimeError still handle these."""


class KeibaScraperError(RuntimeError):
    """Base class for scraper failures."""


class ConfigError(KeibaScraperError):
    """A configuration cannot be loaded or contains an invalid rule."""


class FetchError(KeibaScraperError):
    """Unable to retrieve a page."""


class ParseError(KeibaScraperError):
    """A response cannot be parsed."""


class DataNotFoundError(ParseError):
    """The requested entity or its records were not found."""


class ValidationError(ParseError):
    """A parsed value violates a column constraint."""


class CacheError(KeibaScraperError):
    """The configured disk cache could not be opened, read or updated."""
