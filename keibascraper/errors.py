"""Exceptions raised after validating the caller's arguments."""


class KeibaScraperError(RuntimeError):
    """Base class for scraper failures."""


class FetchError(KeibaScraperError):
    """A request failed."""


class ParseError(KeibaScraperError):
    """JRA returned an unexpected page or inconsistent data."""


class DataNotFoundError(KeibaScraperError):
    """The page explicitly reports that the requested data is unavailable."""

    def __init__(self, data_type: str, entity_id: str, reason: str) -> None:
        self.data_type = data_type
        self.entity_id = entity_id
        super().__init__(f"{data_type} {entity_id}: {reason}")


class CacheError(KeibaScraperError):
    """The opt-in cache could not be opened, read or updated."""


class PatError(KeibaScraperError):
    """The PAT session failed or a purchase could not be verified before submission."""
