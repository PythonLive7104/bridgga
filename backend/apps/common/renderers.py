"""Translate the sentences the server wrote, as they leave the API.

Plenty of server text is a fixed sentence raised from deep inside a service
("You cannot remove yourself.") and returned by a view that never sees the
reader's language. Marking every one at its source would touch a hundred call
sites for no gain, so the translation happens once, here: any string in a JSON
response that is *exactly* a sentence in the French catalogue is swapped for
its translation.

Exact matching is the safety. A customer's own text (a prospect's name, an
email they wrote) will not equal one of these sentences, and where it does the
swap is harmless. English is the identity, so nothing is walked when the reader
uses it.
"""

from __future__ import annotations

from typing import Any

from django.utils import translation
from rest_framework.renderers import JSONRenderer

#: Longer than any sentence in the catalogue by a margin; a bigger value is data.
_LONGEST = 600


def localise(value: Any) -> Any:
    if isinstance(value, str):
        # A sentence has spaces. A single word ("Meeting", "Won") is far more
        # likely to be a customer's own data than one of ours, so it is left alone.
        if " " in value and 10 < len(value) <= _LONGEST:
            return translation.gettext(value)
        return value
    if isinstance(value, list):
        return [localise(item) for item in value]
    if isinstance(value, dict):
        return {key: localise(item) for key, item in value.items()}
    return value


class LocalisedJSONRenderer(JSONRenderer):
    def render(
        self, data: Any, accepted_media_type: str | None = None, renderer_context: Any = None
    ) -> bytes:
        language = (translation.get_language() or "en").split("-")[0]
        if language != "en" and data is not None:
            data = localise(data)
        return super().render(data, accepted_media_type, renderer_context)
