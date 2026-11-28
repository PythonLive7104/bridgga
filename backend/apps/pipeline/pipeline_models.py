"""Pipelines and their stages (PRD section 44).

Section 44 gives a default of nine stages -- New, Contacted, Engaged,
Qualified, Meeting, Proposal, Negotiation, Won, Lost -- and asks for custom
pipelines alongside it. Those two requirements together create the problem
this module exists to solve.

## The meaning lives in the flags, not in the name

The moment a customer can rename a stage, every piece of code that asks "is
this deal won?" by comparing a string is wrong. And they will rename them:
"Won" becomes "Signed", "Qualified" becomes "SQL", "Lost" becomes "Closed --
no decision". A pipeline is the first thing a sales team makes their own.

So nothing in this product ever matches a stage by name. Two declared
properties carry the meaning instead:

* ``kind`` -- ``open``, ``won`` or ``lost``. What closing here means.
* ``counts_as_qualified`` -- whether reaching this stage makes an opportunity
  a **qualified opportunity**, which section 8.8 names as one of the only two
  success metrics the product may optimise for. It is a stored flag rather
  than "position >= 3", because a custom pipeline may put qualification
  anywhere and a position is not a meaning.

Both are set when the default pipeline is seeded and both are editable. A
customer who marks nothing as qualifying gets an honest empty metric, which
is better than a number computed from a guess about their process.

## Order is a position, and positions are not meanings

``position`` orders the board left to right and nothing else. It does not
decide whether a stage is late in the process, and reaching stage 7 does not
imply having passed stage 4: a deal can be dragged from Contacted to
Negotiation, because that happens in real sales.

That is also why ``counts_as_qualified`` is per stage rather than a single
"qualification gate" index. A deal dragged straight to Proposal is qualified
if Proposal says so, and a rule based on an index would have to decide
whether it had "passed" a stage it never touched.

## A stage with work in it cannot be deleted

Same rule as the experiment dimensions in 3.3h, for the same reason: the
opportunities would survive with a dangling stage, or be silently moved
somewhere nobody chose. Deleting a stage means moving its opportunities
first, as an explicit act. A pipeline must also keep at least one ``won``
stage, or there is no way to record a sale.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.common.models import TenantOwnedModel


class StageKind(models.TextChoices):
    """What arriving in a stage means for the deal.

    Three values, not two, because "closed" is not one outcome. A report that
    cannot separate won from lost cannot produce a win rate, which is the
    only number a sales manager asks for first.
    """

    #: Still live. The default, and the only kind the board counts as work.
    OPEN = "open", _("Open")
    #: Sold. Where section 46's revenue chain begins.
    WON = "won", _("Won")
    #: Over, without a sale. Several are allowed, so a team can record *why*
    #: -- "Lost to a competitor" and "No budget" are different lessons and a
    #: single Lost stage throws the difference away.
    LOST = "lost", _("Lost")


#: Kinds that end an opportunity. Used wherever "is this still live?" is
#: asked, so that adding a fourth closed kind later is one edit.
CLOSED_KINDS = frozenset({StageKind.WON, StageKind.LOST})


class Pipeline(TenantOwnedModel):
    """One sales process, as a named, ordered set of stages."""

    name = models.CharField(_("name"), max_length=120)
    description = models.CharField(_("description"), max_length=300, blank=True)

    #: The one new opportunities land in when nobody chose. Exactly one per
    #: organization, enforced by a partial unique index below -- two defaults
    #: means an opportunity created by a webhook lands in whichever row the
    #: database returned first, and nobody would notice for weeks.
    is_default = models.BooleanField(_("default"), default=False)

    #: Kept rather than deleted when retired, because closed opportunities in
    #: it are the historical record of how deals used to be worked.
    is_archived = models.BooleanField(_("archived"), default=False)

    created_by = models.ForeignKey(
        "accounts.User",
        verbose_name=_("created by"),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pipelines_created",
    )

    class Meta:
        verbose_name = _("pipeline")
        verbose_name_plural = _("pipelines")
        ordering = ["-is_default", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="one_pipeline_name_per_organization",
            ),
            models.UniqueConstraint(
                fields=["organization"],
                condition=Q(is_default=True),
                name="one_default_pipeline_per_organization",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    # --- the stages, by meaning rather than by name ----------------------

    def ordered_stages(self) -> Any:
        return self.stages.order_by("position", "pk")

    def first_stage(self) -> Any:
        """Where an opportunity starts when nobody said.

        The first *open* stage, not simply the first: a pipeline whose
        leftmost column someone set to ``lost`` would otherwise create every
        new opportunity already dead.
        """
        return self.stages.filter(kind=StageKind.OPEN).order_by("position", "pk").first()

    def won_stage(self) -> Any:
        return self.stages.filter(kind=StageKind.WON).order_by("position", "pk").first()

    def lost_stage(self) -> Any:
        return self.stages.filter(kind=StageKind.LOST).order_by("position", "pk").first()

    @property
    def qualifies_anywhere(self) -> bool:
        """Whether any stage marks an opportunity as qualified.

        False is a legitimate configuration and the metric then reports
        itself as unavailable rather than as zero (section 8.9).
        """
        return self.stages.filter(counts_as_qualified=True).exists()


class Stage(TenantOwnedModel):
    """One column of a pipeline."""

    pipeline = models.ForeignKey(
        Pipeline,
        verbose_name=_("pipeline"),
        on_delete=models.CASCADE,
        related_name="stages",
    )
    name = models.CharField(_("name"), max_length=80)
    #: Left-to-right order on the board. Not a meaning -- see the module
    #: docstring.
    position = models.PositiveIntegerField(_("position"), default=0)
    kind = models.CharField(
        _("kind"), max_length=8, choices=StageKind.choices, default=StageKind.OPEN
    )

    #: Whether reaching this stage makes the opportunity a **qualified
    #: opportunity** (section 8.8). Stored rather than derived from the
    #: position, because a position is not a meaning and a renamed or
    #: reordered pipeline must not silently change what the product reports
    #: as its headline success metric.
    counts_as_qualified = models.BooleanField(_("counts as qualified"), default=False)

    #: A team's own estimate, shown beside a weighted total and never used to
    #: compute a figure the product presents as fact. Nullable, because "we
    #: have not decided" is a real answer and 0% is not the same claim.
    win_probability = models.PositiveSmallIntegerField(
        _("win probability"),
        null=True,
        blank=True,
        help_text=_("The team's own estimate, 0-100. Left empty where they have not set one."),
    )

    description = models.CharField(_("what this stage means"), max_length=300, blank=True)

    class Meta:
        verbose_name = _("stage")
        verbose_name_plural = _("stages")
        ordering = ["position", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["pipeline", "name"],
                name="one_stage_name_per_pipeline",
            ),
            models.CheckConstraint(
                condition=Q(win_probability__isnull=True)
                | Q(win_probability__gte=0, win_probability__lte=100),
                name="win_probability_is_a_percentage",
            ),
        ]
        indexes = [
            models.Index(fields=["pipeline", "position"], name="stage_board_order_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.pipeline.name}: {self.name}"

    @property
    def is_closed(self) -> bool:
        return self.kind in CLOSED_KINDS

    @property
    def is_won(self) -> bool:
        return self.kind == StageKind.WON

    @property
    def is_lost(self) -> bool:
        return self.kind == StageKind.LOST


__all__ = [
    "CLOSED_KINDS",
    "Pipeline",
    "Stage",
    "StageKind",
]
