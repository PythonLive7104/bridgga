"""What a prospect provider must be, and what it must not be trusted with.

A provider answers one question: *which companies look like this ICP?* It
returns candidates and nothing else. It is never handed the database, the
organization, or a way to create a lead, because a provider is somebody else's
code talking to somebody else's data and everything it returns is untrusted
input. The service in ``discovery.service`` is the only thing that writes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class ProviderError(Exception):
    """The provider could not answer. The message is shown to the customer."""


@dataclass(frozen=True)
class Criteria:
    """The part of an ICP a provider needs, and none of the rest.

    Deliberately not the ICP object: the rationale, evidence and the
    organization's other fields have no business leaving the platform.
    """

    industries: tuple[str, ...] = ()
    countries: tuple[str, ...] = ()
    employee_range: str = ""
    technologies: tuple[str, ...] = ()
    limit: int = 25


@dataclass(frozen=True)
class Candidate:
    """One company a provider says matches. Every field but the name optional."""

    company: str
    website: str = ""
    industry: str = ""
    country: str = ""
    city: str = ""
    employee_range: str = ""
    #: Where this record came from, for provenance (PRD section 61).
    source_url: str = ""
    extra: dict[str, str] = field(default_factory=dict)


class ProspectProvider(Protocol):
    #: Stable identifier, stored on every run and every record it produced.
    key: str
    #: Shown to the customer next to the results.
    label: str
    #: The licence the data arrives under. Blank is refused: section 61 says a
    #: provider's usage rights must be reviewable, and an empty string is not
    #: a licence.
    usage_license: str
    #: True only for providers returning invented data. Such a run is labelled
    #: on every screen and never counts as a real search.
    is_sample: bool

    def search(self, criteria: Criteria) -> list[Candidate]: ...
