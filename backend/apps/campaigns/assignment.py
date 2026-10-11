"""Which arm a person is in (PRD section 8.10).

One rule: **assignment is derived from the enrolment, never drawn at random
and never stored as a decision.** Given the same enrolment and the same set of
arms, this module returns the same answer every time, in every process, after
every restart.

That matters more than it sounds. Messages are planned lazily -- one step at a
time, and re-planned whenever a pass finds an enrolment with nothing
outstanding. If assignment used ``random``, a person could receive step one of
variant A and step two of variant B, and the comparison would be measuring a
mixture nobody designed. Worse, it would do so invisibly: every row would look
fine on its own.

**Python's built-in ``hash()`` is unusable here.** It is salted per process for
strings, so ``hash("abc")`` differs between runs of the same program. Code that
used it would be deterministic in a test, deterministic within one worker, and
silently inconsistent across the four workers actually running in production.
This module uses SHA-256, which is stable by definition.

**Weighting is deliberately absent.** A 90/10 split is a way to run an
experiment you have already decided the answer to, and it needs several times
the sample to reach the same confidence. Even arms, or no experiment.
"""

from __future__ import annotations

import hashlib
from typing import Any

#: Separates the parts of a hash key so that ("ab", "c") and ("a", "bc")
#: cannot collide into the same arm.
SEPARATOR = "|"


def arm_index(*, key: str, dimension: str, count: int) -> int:
    """A stable arm number in ``range(count)`` for this key and dimension.

    ``dimension`` keeps the dimensions independent: without it, a person in
    arm 0 of the offer split would also be in arm 0 of the variant split, and
    the two experiments would be perfectly correlated -- so neither could be
    read on its own.
    """
    if count <= 0:
        raise ValueError("count must be positive")
    digest = hashlib.sha256(f"{key}{SEPARATOR}{dimension}".encode()).digest()
    return int.from_bytes(digest[:8], "big") % count


def assign(*, enrollment: Any, options: list[Any], dimension: str) -> Any | None:
    """Pick one of ``options`` for this enrolment, stably.

    Returns ``None`` for an empty list, because "there are no variants of this
    step" is a normal state and not an error -- a step without variants uses
    its own text.

    Options are sorted by primary key before indexing. Without that, the
    arm a person lands in would depend on the order the database happened to
    return rows in, which is not guaranteed and would quietly re-randomise
    the whole experiment on a query-plan change.
    """
    if not options:
        return None
    ordered = sorted(options, key=lambda option: option.pk)
    if len(ordered) == 1:
        return ordered[0]
    index = arm_index(key=str(enrollment.public_id), dimension=dimension, count=len(ordered))
    return ordered[index]


def assign_offer(*, enrollment: Any, offers: list[Any]) -> Any | None:
    """The offer this person gets, for the whole sequence.

    Assigned once at enrolment rather than per message: a sequence that
    proposes a free pilot on Monday and a discount on Thursday is not two arms
    of an experiment, it is one confused conversation.
    """
    return assign(enrollment=enrollment, options=offers, dimension="offer")


def assign_variant(*, enrollment: Any, step: Any) -> Any | None:
    """The variant of this step that this person gets.

    Keyed on the step's position as well as the enrolment, so one person can
    legitimately receive variant A of step one and variant B of step two --
    those are different experiments. What must not happen is the *same* step
    returning different variants on different calls, and it cannot: the key
    is fixed by the enrolment and the position.

    Only active variants are considered. A variant switched off mid-campaign
    stops being assigned to anybody new, and the messages already sent under
    it keep pointing at it.
    """
    variants = [variant for variant in step.variants.all() if variant.is_active]
    return assign(enrollment=enrollment, options=variants, dimension=f"variant:{step.position}")


def copy_for(*, step: Any, variant: Any) -> tuple[str, str]:
    """The subject and body to send: the variant's if there is one.

    A step with variants ignores its own text. Falling back to it per-field
    would let a half-filled variant silently mix two pieces of copy, and
    "which message won" would be answered about a message nobody wrote.
    """
    if variant is not None:
        return variant.subject, variant.body
    return step.subject, step.body


__all__ = [
    "SEPARATOR",
    "arm_index",
    "assign",
    "assign_offer",
    "assign_variant",
    "copy_for",
]
