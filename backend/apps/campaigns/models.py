"""Campaign models (PRD section 36).

Split across two modules and re-exported here, matching the pattern in
``apps.intelligence``: ``campaign_models`` holds the decision (what the
campaign is), ``message_models`` holds the work (who is in it and what goes
out). Import from ``apps.campaigns.models``.
"""

from __future__ import annotations

from apps.campaigns.campaign_models import (
    FINISHED_STATUSES,
    LAUNCHABLE_STATUSES,
    SENDABLE_STATUSES,
    ApprovalMode,
    Campaign,
    CampaignStatus,
    Channel,
    PersonalizeMode,
    SequenceStep,
    next_position,
)
from apps.campaigns.experiment_models import Offer, Segment, Variant
from apps.campaigns.message_models import (
    ATTEMPTED_STATUSES,
    OPEN_ENROLLMENT_STATUSES,
    SENDABLE_MESSAGE_STATUSES,
    Enrollment,
    EnrollmentStatus,
    Message,
    MessageStatus,
)

__all__ = [
    "ATTEMPTED_STATUSES",
    "FINISHED_STATUSES",
    "LAUNCHABLE_STATUSES",
    "OPEN_ENROLLMENT_STATUSES",
    "SENDABLE_MESSAGE_STATUSES",
    "SENDABLE_STATUSES",
    "ApprovalMode",
    "Campaign",
    "CampaignStatus",
    "Channel",
    "Enrollment",
    "EnrollmentStatus",
    "Message",
    "MessageStatus",
    "Offer",
    "PersonalizeMode",
    "Segment",
    "SequenceStep",
    "Variant",
    "next_position",
]
