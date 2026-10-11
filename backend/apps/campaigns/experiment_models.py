"""The three dimensions of a campaign experiment (PRD section 8.10).

Section 8.10 requires that every message record which **segment**, which
**offer** and which **message variant** it belonged to, and it makes this a
core feature rather than a reporting layer for one reason: *the recording
cannot be added retroactively*. Which offer a prospect received is
unrecoverable if it was never stored, so a campaign that runs before this
exists is permanently unanalysable.

The three dimensions sit at different levels, because they are different kinds
of thing:

**A segment is who they are.** It is chosen by a human while assembling the
audience, never randomised -- "Kenyan logistics SaaS, 20-50 staff" is a
description, and assigning it by coin flip would be nonsense. It lives on the
enrolment.

**An offer is what we propose.** It *can* be randomised, and should be: if an
offer is fixed per campaign then comparing two offers means comparing two
campaigns, which differ in audience, mailbox and week as well. Randomising
within one campaign removes all three confounds. It lives on the enrolment,
assigned once, because a sequence that offers a free pilot on Monday and a
discount on Thursday contradicts itself.

**A variant is how we said it.** It belongs to a sequence step, so an
experiment compares two ways of writing the same message. It is chosen per
(enrolment, step).

**All three are copied onto the message.** Reading them through the enrolment
would be less storage and a worse record: if somebody moves an enrolment to a
different offer next month, what was already sent must keep saying what it
actually was. Same reasoning as ``email_at_enrollment`` and the stored body.

**Deleting a dimension that has messages is refused.** An arm with no label is
an unanalysable arm, which defeats the point of having recorded it.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class Segment(TenantOwnedModel):
    """A named slice of the audience (section 8.10).

    ``criteria`` is a record of how the slice was described, not a query that
    is re-run. Campaigns already refuse to re-evaluate their audience for the
    reason in ``campaign_models`` -- an audience that grows because a filter
    now matches more companies is an audience nobody approved -- and a segment
    used for comparison has a second reason: an arm whose membership changes
    after the fact cannot be compared with anything.
    """

    name = models.CharField(_("name"), max_length=150)
    description = models.TextField(_("description"), blank=True)
    #: How this slice was defined, for the record. Descriptive only.
    criteria = models.JSONField(_("criteria"), default=dict, blank=True)

    class Meta:
        verbose_name = _("segment")
        verbose_name_plural = _("segments")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"], name="one_segment_name_per_org"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        guard_dimension_delete(self, "segment")
        return super().delete(*args, **kwargs)


class Offer(TenantOwnedModel):
    """Something being proposed to a prospect (section 8.10).

    Separate from the message that carries it. "A free two-week pilot" is the
    same offer whether it is described in one sentence or three, and the point
    of the experiment is to tell those two questions apart.
    """

    name = models.CharField(_("name"), max_length=150)
    description = models.TextField(_("description"), blank=True)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        verbose_name = _("offer")
        verbose_name_plural = _("offers")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="one_offer_name_per_org")
        ]

    def __str__(self) -> str:
        return self.name

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        guard_dimension_delete(self, "offer")
        return super().delete(*args, **kwargs)


class Variant(TenantOwnedModel):
    """One way of writing a sequence step (section 8.10).

    A step with no variants uses its own ``subject`` and ``body``, so adding
    variants is opt-in and every existing campaign keeps working unchanged.
    A step with variants ignores its own text, and ``problems()`` says so
    rather than leaving somebody to wonder which copy is live.
    """

    step = models.ForeignKey(
        "campaigns.SequenceStep",
        verbose_name=_("step"),
        on_delete=models.CASCADE,
        related_name="variants",
    )
    #: Short and human: "A", "B", "shorter", "names the signal".
    label = models.CharField(_("label"), max_length=60)
    subject = models.CharField(_("subject"), max_length=500, blank=True)
    body = models.TextField(_("body"), blank=True)
    #: Deactivating a variant stops it being assigned to anybody new. It is
    #: never deleted, because messages already sent belong to it.
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        verbose_name = _("variant")
        verbose_name_plural = _("variants")
        ordering = ["step_id", "label"]
        constraints = [
            models.UniqueConstraint(fields=["step", "label"], name="one_variant_label_per_step")
        ]

    def __str__(self) -> str:
        return f"{self.step}: {self.label}"

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        guard_dimension_delete(self, "variant")
        return super().delete(*args, **kwargs)

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not self.subject.strip():
            issues.append(f"Variant {self.label} has no subject line.")
        if not self.body.strip():
            issues.append(f"Variant {self.label} has no message body.")
        return issues


def guard_dimension_delete(instance: Any, field: str) -> None:
    """Refuse to delete a dimension that messages were recorded against.

    Called from each model's ``delete``. An arm whose label has been deleted
    is an arm that cannot be compared with anything, which is the one outcome
    section 8.10 exists to prevent -- and it would be a silent loss, because
    the messages would still be there, just unattributable.
    """
    from apps.campaigns.message_models import Message

    count = Message.all_objects.filter(**{field: instance.pk}).count()
    if count:
        raise models.ProtectedError(
            f"{count} message(s) were sent under '{instance}'. Deleting it would "
            f"make those messages unattributable. Deactivate it instead.",
            set(),
        )


__all__ = ["Offer", "Segment", "Variant", "guard_dimension_delete"]
