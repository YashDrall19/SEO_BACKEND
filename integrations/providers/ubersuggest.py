"""Disabled Ubersuggest adapter stub pending API specification and credentials."""

from django.conf import settings
from core.exceptions import ProviderDisabledError


class UbersuggestAdapter:
    """Explicitly disabled stub until Ubersuggest API details and credentials are supplied."""

    def fetch_keywords(self, *, seed_keyword: str, country: str = "us", limit: int = 20):
        if not getattr(settings, "UBERSUGGEST_ENABLED", False):
            raise ProviderDisabledError(
                "Ubersuggest adapter is disabled until API credentials and integration specs are available."
            )
        raise ProviderDisabledError("Ubersuggest integration is not yet implemented.")
