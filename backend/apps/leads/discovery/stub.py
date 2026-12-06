"""A provider that returns made-up companies, for development and tests.

It exists so the whole path -- ICP in, leads out -- can be exercised without a
data licence. It must never be mistaken for a real search, so:

* every company sits on a reserved ``.example`` domain, which cannot resolve
  and cannot receive mail;
* ``is_sample`` is true, and the service refuses it unless
  ``PROSPECT_ALLOW_SAMPLE`` is set deliberately.
"""

from __future__ import annotations

from apps.leads.discovery.base import Candidate, Criteria

_STEMS = [
    "Harmattan", "Baobab", "Savanna", "Kilimanjaro", "Niger", "Zambezi", "Atlas", "Sahel",
    "Lagoon", "Serengeti", "Nile", "Cedar", "Kente", "Ubuntu", "Rift", "Dune",
]  # fmt: skip
_KINDS = ["Logistics", "Pay", "Cloud", "Health", "Farms", "Works", "Labs", "Retail"]


class SampleProvider:
    key = "sample"
    label = "Sample data (invented companies, not real)"
    usage_license = "Generated locally; no third-party data."
    is_sample = True

    def search(self, criteria: Criteria) -> list[Candidate]:
        countries = criteria.countries or ("NG",)
        industries = criteria.industries or ("Software",)
        out: list[Candidate] = []
        for i in range(max(0, criteria.limit)):
            stem = _STEMS[i % len(_STEMS)]
            kind = _KINDS[(i // len(_STEMS) + i) % len(_KINDS)]
            slug = f"{stem}{kind}{i}".lower()
            out.append(
                Candidate(
                    company=f"{stem} {kind} {i}",
                    website=f"https://www.{slug}.example",
                    industry=industries[i % len(industries)],
                    country=countries[i % len(countries)],
                    employee_range=criteria.employee_range,
                    source_url=f"https://sample.invalid/{slug}",
                )
            )
        return out
