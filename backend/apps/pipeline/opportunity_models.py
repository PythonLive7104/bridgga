"""Opportunities, their stage history, and the tasks on them (PRD section 44).

## The pipeline is not a list of everyone who was emailed

Section 8.8 makes qualified opportunities and paying customers the only
success metrics, and forbids any proxy for message volume taking their place
on a screen. A pipeline auto-populated from enrolments would be exactly that
proxy wearing a sales word: four hundred people emailed, four hundred cards
in "New", a board that looks like work and contains none.

So an opportunity is opened by **a fact or a person**, never by volume and
never by a model:

* **A human reply opens one.** That somebody wrote back is a fact, established
  by the same header checks that stop a sequence (ADR 0017). It lands in the
  stage the pipeline marks as where engaged work starts.
* **A person opens one by hand.** A referral, a phone call, an inbound
  enquiry, an imported deal. This is what the `New` and `Contacted` stages
  are for, and why they exist in the default despite campaigns never putting
  anything there.

Nothing else creates one. In particular **the reply classifier does not move
a stage.** It can read a reply as `meeting_request`; it may not put the
opportunity in Meeting. ADR 0020 settled that a label sorts an inbox and does
not decide, and a pipeline stage is a decision with a forecast attached.

## Qualified is recorded when it happens, and is two questions

``qualified_at`` is stamped the first time an opportunity enters a stage whose
``counts_as_qualified`` is set, and is never cleared. ``stage`` answers a
different question -- where it is now.

The split matters because the two are asked by different readers. A campaign
report attributing qualified opportunities to an experiment arm is a
historical claim: if dragging a card backwards last Tuesday silently reduced
last quarter's number, no report could be trusted twice. The board, meanwhile,
must show where the deal actually is today.

## History is kept because it cannot be reconstructed

How long a deal sat in Proposal is unanswerable from a current-state row, and
unrecoverable afterwards. Every move writes a ``StageChange`` with who moved
it -- null for a machine -- for the same reason 3.3h captured experiment arms
at plan time: the question gets asked later and the data has to already exist.

## Money is minor units plus a currency

ADR 0005. A pipeline total across NGN and USD is not a number, so anything
that sums ``value_minor`` must group by currency or say which currency it
converted to and when.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel
from apps.pipeline.pipeline_models import CLOSED_KINDS, StageKind


class OpportunitySource(models.TextChoices):
    """How the opportunity came to exist.

    Recorded because "where do our deals come from?" is the question section
    46's attribution exists to answer, and because the answer must survive a
    campaign being deleted.
    """

    #: Somebody replied to a campaign like a human.
    REPLY = "reply", _("Replied to a campaign")
    #: A person created it in the product.
    MANUAL = "manual", _("Added by hand")
    #: Carried in from a spreadsheet or another CRM.
    IMPORT = "import", _("Imported")
    #: Named by somebody else in a reply. Section 42's `referral` label is a
    #: prompt for a person to do this; it never does it on its own.
    REFERRAL = "referral", _("Referred")


class Opportunity(TenantOwnedModel):
    """One live sales process with one company."""

    pipeline = models.ForeignKey(
        "pipeline.Pipeline",
        verbose_name=_("pipeline"),
        on_delete=models.PROTECT,
        related_name="opportunities",
    )
    #: PROTECT rather than CASCADE: deleting a stage must not delete the
    #: deals in it. Moving them is an explicit act -- see ``services``.
    stage = models.ForeignKey(
        "pipeline.Stage",
        verbose_name=_("stage"),
        on_delete=models.PROTECT,
        related_name="opportunities",
    )

    company = models.ForeignKey(
        "companies.Company",
        verbose_name=_("company"),
        on_delete=models.CASCADE,
        related_name="opportunities",
    )
    #: The person being dealt with. Nullable because a deal can outlive the
    #: contact who started it, and because an imported deal may name only a
    #: company.
    person = models.ForeignKey(
        "contacts.Person",
        verbose_name=_("contact"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities",
    )

    title = models.CharField(_("title"), max_length=200)

    # --- where it came from ----------------------------------------------
    source = models.CharField(
        _("source"),
        max_length=16,
        choices=OpportunitySource.choices,
        default=OpportunitySource.MANUAL,
    )
    #: SET_NULL, not CASCADE: a deleted campaign must not take the deals it
    #: produced with it. ``source`` still records that a reply started this.
    campaign = models.ForeignKey(
        "campaigns.Campaign",
        verbose_name=_("campaign"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities",
    )
    conversation = models.ForeignKey(
        "messaging.Conversation",
        verbose_name=_("conversation"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities",
    )
    lead = models.ForeignKey(
        "leads.Lead",
        verbose_name=_("lead"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities",
    )

    # --- money (ADR 0005) -------------------------------------------------
    #: Nullable, and that is the point. An opportunity with no figure yet is
    #: the normal state early on, and storing 0 would put it in a pipeline
    #: total as a deal worth nothing rather than as a deal not yet sized.
    value_minor = models.BigIntegerField(
        _("value"),
        null=True,
        blank=True,
        help_text=_("Minor units -- kobo, cents. Empty means not sized yet, which is not zero."),
    )
    currency = models.CharField(_("currency"), max_length=3, blank=True)
    expected_close_on = models.DateField(_("expected close"), null=True, blank=True)

    # --- people -----------------------------------------------------------
    owner = models.ForeignKey(
        "accounts.User",
        verbose_name=_("owner"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities_owned",
    )
    created_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities_created",
    )

    # --- the two different questions about qualification -----------------
    #: When it first reached a qualifying stage. Never cleared: a historical
    #: claim that changes when somebody drags a card is a claim nobody can
    #: use. "Is it qualified now?" is ``stage.counts_as_qualified``.
    qualified_at = models.DateTimeField(_("first qualified"), null=True, blank=True)

    closed_at = models.DateTimeField(_("closed at"), null=True, blank=True)
    #: Free text, asked for on a loss and optional on a win. The reason a deal
    #: died is the most useful sentence in a CRM and the one least likely to
    #: be written down if the product does not ask.
    close_reason = models.CharField(_("reason"), max_length=300, blank=True)

    last_activity_at = models.DateTimeField(_("last activity"), null=True, blank=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("opportunity")
        verbose_name_plural = _("opportunities")
        ordering = ["-created_at"]
        constraints = [
            # One open deal per person per pipeline. Without it, somebody who
            # replies three times gets three cards -- the auto-open path runs
            # on every human reply -- and a board full of duplicates is a
            # board nobody trusts. A second deal with the same person is
            # allowed once the first is closed, which is the real case
            # (last year's customer, renewing).
            models.UniqueConstraint(
                fields=["organization", "person", "pipeline"],
                condition=Q(closed_at__isnull=True, person__isnull=False),
                name="one_open_opportunity_per_person_per_pipeline",
            ),
            models.CheckConstraint(
                condition=Q(value_minor__isnull=True) | Q(value_minor__gte=0),
                name="opportunity_value_is_not_negative",
            ),
            # A figure without a currency is not an amount (ADR 0005).
            models.CheckConstraint(
                condition=Q(value_minor__isnull=True) | ~Q(currency=""),
                name="opportunity_value_carries_a_currency",
            ),
        ]
        indexes = [
            models.Index(
                fields=["organization", "pipeline", "stage"], name="opportunity_board_idx"
            ),
            models.Index(fields=["organization", "owner"], name="opportunity_owner_idx"),
            models.Index(fields=["organization", "qualified_at"], name="opportunity_qual_idx"),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_open(self) -> bool:
        return self.closed_at is None

    @property
    def is_won(self) -> bool:
        return self.closed_at is not None and self.stage.kind == StageKind.WON

    @property
    def is_lost(self) -> bool:
        return self.closed_at is not None and self.stage.kind == StageKind.LOST

    @property
    def was_ever_qualified(self) -> bool:
        """The historical fact, which no later move retracts."""
        return self.qualified_at is not None

    @property
    def is_qualified_now(self) -> bool:
        """Where it stands today, which is a different question."""
        return bool(self.stage.counts_as_qualified)

    @property
    def days_in_stage(self) -> int | None:
        """Days since it last moved, or None when it has never moved.

        None rather than zero: a card that has sat in New since it was
        created has been there as long as it has existed, and the honest
        answer comes from ``created_at`` -- which the caller has.
        """
        latest = self.stage_changes.order_by("-at").first()
        if latest is None:
            return None
        return (timezone.now() - latest.at).days


class StageChange(TenantOwnedModel):
    """One move, kept because the question is asked later.

    "How long do deals sit in Proposal?" and "who moved this?" are both
    unanswerable from a current-state row, and both are asked. Appended on
    every move including the first, so the row's own history begins where the
    opportunity did.
    """

    opportunity = models.ForeignKey(
        Opportunity,
        verbose_name=_("opportunity"),
        on_delete=models.CASCADE,
        related_name="stage_changes",
    )
    #: Null on the first entry: there was nowhere before.
    from_stage = models.ForeignKey(
        "pipeline.Stage",
        verbose_name=_("from"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moves_out",
    )
    to_stage = models.ForeignKey(
        "pipeline.Stage",
        verbose_name=_("to"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="moves_in",
    )
    #: Kept as text as well as a foreign key, so the history still reads
    #: correctly after a stage is renamed or a pipeline is rebuilt. The name
    #: at the time is what the person saw when they moved it.
    to_stage_name = models.CharField(_("stage name"), max_length=80, blank=True)

    #: Null means a machine did it -- the only machine path being the first
    #: entry when a human reply opens an opportunity. Every other move has a
    #: person, which is what makes "who moved my deal?" answerable.
    by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("moved by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stage_changes",
    )
    note = models.CharField(_("note"), max_length=300, blank=True)
    at = models.DateTimeField(_("at"), default=timezone.now, db_index=True)

    class Meta:
        verbose_name = _("stage change")
        verbose_name_plural = _("stage changes")
        ordering = ["-at", "-pk"]
        indexes = [
            models.Index(fields=["opportunity", "at"], name="stage_change_history_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.opportunity}: -> {self.to_stage_name}"


class Task(TenantOwnedModel):
    """Something a person said they would do (PRD section 44).

    Deliberately thin. A task here is a reminder with an owner and a date,
    not a project-management system: the thing it must do well is make "I
    said I would send pricing on Thursday" survive the week.

    ``due_on`` is a date, not a datetime. "Follow up on Thursday" is what
    anybody actually means, and a time would force a precision nobody has and
    then get it wrong across the five time zones the product ships to.
    """

    opportunity = models.ForeignKey(
        Opportunity,
        verbose_name=_("opportunity"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="tasks",
    )
    #: A task can hang off a thread with nobody in the pipeline yet -- "reply
    #: to this before Friday" is work whether or not a deal exists.
    conversation = models.ForeignKey(
        "messaging.Conversation",
        verbose_name=_("conversation"),
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="tasks",
    )

    title = models.CharField(_("what"), max_length=200)
    details = models.TextField(_("details"), blank=True)
    due_on = models.DateField(_("due"), null=True, blank=True, db_index=True)

    assignee = models.ForeignKey(
        "accounts.User",
        verbose_name=_("assigned to"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks",
    )
    created_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks_created",
    )

    #: A timestamp rather than a boolean, because "when was this done?" is
    #: asked and a boolean cannot answer it. Null is not done.
    done_at = models.DateTimeField(_("done at"), null=True, blank=True)
    done_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("done by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks_completed",
    )

    class Meta:
        verbose_name = _("task")
        verbose_name_plural = _("tasks")
        # Undated tasks last, then soonest first. `due_on` ascending with
        # nulls last is what a to-do list means by "in order".
        ordering = [models.F("due_on").asc(nulls_last=True), "-created_at"]
        indexes = [
            models.Index(
                fields=["organization", "assignee", "due_on"], name="task_assignee_due_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def is_done(self) -> bool:
        return self.done_at is not None

    @property
    def is_overdue(self) -> bool:
        """Past its date and not done.

        A task with no date is never overdue -- nobody promised a day, and
        colouring it red would train people to ignore the colour.
        """
        if self.done_at is not None or self.due_on is None:
            return False
        return self.due_on < timezone.localdate()

    def complete(self, *, by: Any = None, at: Any = None) -> None:
        if self.done_at is not None:
            return
        self.done_at = at or timezone.now()
        self.done_by = by if getattr(by, "pk", None) else None
        self.save(update_fields=["done_at", "done_by", "updated_at"])

    def reopen(self) -> None:
        self.done_at = None
        self.done_by = None
        self.save(update_fields=["done_at", "done_by", "updated_at"])


__all__ = [
    "CLOSED_KINDS",
    "Opportunity",
    "OpportunitySource",
    "StageChange",
    "Task",
]
