"""Pipeline models (PRD section 44).

Split across two modules and re-exported here, matching the pattern in
``apps.campaigns``: ``pipeline_models`` holds the shape of the process (what
the stages are and what they mean), ``opportunity_models`` holds the work
moving through it. Import from ``apps.pipeline.models``.
"""

from __future__ import annotations

from apps.pipeline.opportunity_models import (
    Opportunity,
    OpportunitySource,
    StageChange,
    Task,
)
from apps.pipeline.pipeline_models import (
    CLOSED_KINDS,
    Pipeline,
    Stage,
    StageKind,
)

__all__ = [
    "CLOSED_KINDS",
    "Opportunity",
    "OpportunitySource",
    "Pipeline",
    "Stage",
    "StageChange",
    "StageKind",
    "Task",
]
