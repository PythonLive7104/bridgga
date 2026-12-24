"""v1 serializers.

Serializers validate and shape; they do not contain business rules. Anything
with a rule behind it delegates to a service module.

No serializer exposes a primary key. ``public_id`` is the only identifier that
crosses the API boundary.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from django.conf import settings
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.accounts.models import User
from apps.ai.schemas import SignalType
from apps.audit.models import AuditLog
from apps.billing.models import CreditEntry, Plan, Subscription
from apps.campaigns.models import (
    Campaign,
    Enrollment,
    Message,
    Offer,
    Segment,
    SequenceStep,
    Variant,
)
from apps.common.currencies import UnsupportedCurrency, normalize_currency
from apps.companies.models import Company, CompanyEvent, LeadSignal, SavedSearch
from apps.compliance.models import (
    AbuseFinding,
    ConsentBasis,
    RegionalPolicy,
    SuppressionEntry,
    SuppressionReason,
    SuppressionScope,
)
from apps.contacts.models import Person
from apps.intelligence import seller
from apps.intelligence.models import (
    ICP,
    CompanyProfile,
    CountryProfile,
    MarketRecommendation,
    ProspectResearch,
    WebsiteAudit,
    WebsiteSnapshot,
)
from apps.leads.models import DiscoveryRun, ImportJob, NeedSearch, ScoringProfile
from apps.leads.scoring_models import DEFAULT_WEIGHTS, ScoreComponent, merge_weights
from apps.meetings.models import (
    BookingLink,
    CalendarConnection,
    Meeting,
    MeetingReminder,
)
from apps.messaging.models import Conversation, InboundMessage, MailboxConnection
from apps.organizations.models import Invitation, Membership, Organization, Workspace
from apps.organizations.roles import Role, capabilities_for
from apps.pipeline import names as pipeline_names
from apps.pipeline.models import Opportunity, Pipeline, Stage, StageChange, Task
from apps.revenue.models import Customer, Deal, RevenueEvent


class UserSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    full_name = serializers.CharField(source="get_full_name", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "first_name",
            "last_name",
            "full_name",
            "locale",
            "timezone",
            "date_joined",
        ]
        read_only_fields = ["id", "email", "date_joined"]

    def validate_locale(self, value: str) -> str:
        """Only a language the platform is configured for (``LANGUAGES``)."""
        allowed = {code for code, _ in settings.LANGUAGES}
        if value not in allowed:
            raise serializers.ValidationError(f"Choose one of: {', '.join(sorted(allowed))}.")
        return value


class OrganizationSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Organization
        fields = [
            "id",
            "name",
            "slug",
            "country",
            "default_currency",
            "timezone",
            "website",
            "created_at",
        ]
        read_only_fields = ["id", "slug", "created_at"]


class OrganizationCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    country = serializers.CharField(max_length=2, required=False, allow_blank=True)
    default_currency = serializers.CharField(max_length=3, required=False, allow_blank=True)
    timezone = serializers.CharField(max_length=64, required=False, allow_blank=True)
    website = serializers.URLField(required=False, allow_blank=True)

    def validate_default_currency(self, value: str) -> str:
        try:
            return normalize_currency(value)
        except UnsupportedCurrency as exc:
            raise serializers.ValidationError(str(exc)) from exc


class WorkspaceSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Workspace
        fields = ["id", "name", "slug", "is_default", "country", "timezone", "created_at"]
        read_only_fields = ["id", "slug", "created_at"]


class MembershipSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    user = UserSerializer(read_only=True)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["id", "user", "role", "is_active", "joined_at", "capabilities"]
        read_only_fields = ["id", "user", "is_active", "joined_at"]

    def get_capabilities(self, obj: Membership) -> list[str]:
        return sorted(capabilities_for(obj.role))


class MembershipRoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=Role.choices)


class MembershipSummarySerializer(serializers.ModelSerializer):
    """The membership list returned by /me, used by the workspace switcher."""

    organization = OrganizationSerializer(read_only=True)
    capabilities = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["organization", "role", "capabilities"]

    def get_capabilities(self, obj: Membership) -> list[str]:
        return sorted(capabilities_for(obj.role))


class InvitationSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    invited_by = serializers.EmailField(source="invited_by.email", read_only=True, default=None)
    is_pending = serializers.BooleanField(read_only=True)

    class Meta:
        model = Invitation
        fields = [
            "id",
            "email",
            "role",
            "invited_by",
            "expires_at",
            "accepted_at",
            "revoked_at",
            "is_pending",
            "created_at",
        ]
        # token_hash is deliberately absent: it never leaves the database.
        read_only_fields = ["id", "expires_at", "accepted_at", "revoked_at", "created_at"]


class InvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=Role.choices, default=Role.VIEWER)


class InvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=200, trim_whitespace=True)


class AuditLogSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "action",
            "actor_email",
            "target_type",
            "target_id",
            "target_label",
            "metadata",
            "ip_address",
            "request_id",
            "created_at",
        ]
        read_only_fields = fields


class PlanSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Plan
        fields = [
            "id",
            "tier",
            "name",
            "description",
            "monthly_price_minor",
            "currency",
            "included_credits",
            "max_seats",
            "max_workspaces",
            "max_websites",
            "max_prospects_per_month",
        ]
        read_only_fields = fields


class SubscriptionSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    plan = PlanSerializer(read_only=True)

    class Meta:
        model = Subscription
        fields = [
            "id",
            "plan",
            "status",
            "seats",
            "currency",
            "current_period_start",
            "current_period_end",
            "trial_ends_at",
        ]
        read_only_fields = fields


class CreditEntrySerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = CreditEntry
        fields = ["id", "amount", "reason", "description", "feature", "created_at"]
        read_only_fields = fields


class CreditBalanceSerializer(serializers.Serializer):
    balance = serializers.IntegerField(read_only=True)


class MeSerializer(serializers.Serializer):
    """Everything the SPA needs on boot: identity, orgs, and active context."""

    user = UserSerializer(read_only=True)
    memberships = MembershipSummarySerializer(many=True, read_only=True)
    active_organization = OrganizationSerializer(read_only=True, allow_null=True)
    active_role = serializers.CharField(read_only=True, allow_null=True)
    active_capabilities = serializers.ListField(child=serializers.CharField(), read_only=True)


class WebsiteSnapshotSerializer(serializers.ModelSerializer):
    """The evidence trail behind a profile (PRD section 58)."""

    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = WebsiteSnapshot
        fields = [
            "id",
            "requested_url",
            "final_url",
            "status",
            "status_code",
            "error_reason",
            "title",
            "fetched_at",
        ]
        read_only_fields = fields


class CompanyProfileSerializer(serializers.ModelSerializer):
    """The company profile, with provenance attached to each field.

    ``fields_meta`` is the part that matters to the UI. Every AI-written field
    reports whether a human has edited it and what the agent originally said,
    which is what lets the interface show "edited — revert to the AI version"
    rather than presenting an edited field and a generated one identically.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    sources = WebsiteSnapshotSerializer(source="source_snapshots", many=True, read_only=True)
    fields_meta = serializers.SerializerMethodField()

    class Meta:
        model = CompanyProfile
        fields = [
            "id",
            "website",
            "company_name",
            "one_line_summary",
            "industry",
            "business_model",
            "value_proposition",
            "pricing_summary",
            "products",
            "target_customers",
            "use_cases",
            "pain_points_solved",
            "geographies",
            "buyer_personas",
            "competitors",
            "seller_kind",
            "freelancer_services",
            "freelancer_rate_note",
            "freelancer_availability",
            "freelancer_proof",
            "evidence",
            "unknowns",
            "confidence",
            "status",
            "analysis_error",
            "prompt_pin",
            "last_analyzed_at",
            "confirmed_at",
            "edited_fields",
            "sources",
            "fields_meta",
            "created_at",
            "updated_at",
        ]
        # The editable surface is exactly AI_FIELDS. Status, evidence and
        # provenance are the system's account of what happened and are not
        # writable: a client that could set `status` could mark an unanalysed
        # profile confirmed.
        read_only_fields = [
            field
            for field in fields
            if field not in CompanyProfile.AI_FIELDS
            and field != "website"
            and field not in CompanyProfile.SELLER_FIELDS
        ]

    def validate_freelancer_services(self, value: Any) -> list[str]:
        if not isinstance(value, list) or len(value) > seller.MAX_SERVICES:
            raise serializers.ValidationError(
                f"List up to {seller.MAX_SERVICES} services, one per line."
            )
        cleaned = [str(item).strip() for item in value if str(item).strip()]
        if any(len(item) > 100 for item in cleaned):
            raise serializers.ValidationError("Keep each service under 100 characters.")
        return cleaned

    def validate_freelancer_proof(self, value: Any) -> list[dict[str, str]]:
        """Past results, as the freelancer wrote them.

        A link has to be a real web address: a proof point that points nowhere
        is how a cold email loses its one chance to be believed.
        """
        if not isinstance(value, list) or len(value) > seller.MAX_PROOF:
            raise serializers.ValidationError(f"Add up to {seller.MAX_PROOF} past results.")
        cleaned: list[dict[str, str]] = []
        link_check = serializers.URLField(max_length=2048)
        for entry in value:
            if not isinstance(entry, dict):
                raise serializers.ValidationError("Each result needs text and an optional link.")
            result = str(entry.get("result", "")).strip()
            link = str(entry.get("link", "")).strip()
            if not result:
                continue
            if len(result) > 300:
                raise serializers.ValidationError("Keep each result under 300 characters.")
            if link:
                link = link_check.run_validation(link)
            cleaned.append({"result": result, "link": link})
        return cleaned

    @extend_schema_field(
        {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "properties": {
                    "edited": {"type": "boolean"},
                    "ai_value": {},
                },
            },
        }
    )
    def get_fields_meta(self, obj: CompanyProfile) -> dict[str, dict]:
        return {
            field: {"edited": obj.was_edited(field), "ai_value": obj.ai_value_for(field)}
            for field in CompanyProfile.AI_FIELDS
        }


class CompanyProfileAnalyzeSerializer(serializers.Serializer):
    website = serializers.URLField(required=False, allow_blank=True, max_length=2048)


class CompanyProfileResetSerializer(serializers.Serializer):
    """Which edited fields to restore to the agent's version."""

    fields = serializers.ListField(
        child=serializers.ChoiceField(choices=[(f, f) for f in CompanyProfile.AI_FIELDS]),
        allow_empty=False,
    )


class ICPSerializer(serializers.ModelSerializer):
    """An ideal customer profile, with the same per-field provenance as the profile."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    fields_meta = serializers.SerializerMethodField()

    class Meta:
        model = ICP
        fields = [
            "id",
            "name",
            "industries",
            "countries",
            "employee_range",
            "business_size",
            "business_models",
            "technologies",
            "growth_stage",
            "job_titles",
            "departments",
            "seniority",
            "responsibilities",
            "pain_signals",
            "rationale",
            "evidence",
            "confidence",
            "status",
            "generation_error",
            "prompt_pin",
            "is_active",
            "edited_fields",
            "fields_meta",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [f for f in fields if f not in ICP.AI_FIELDS]

    @extend_schema_field(
        {
            "type": "object",
            "additionalProperties": {
                "type": "object",
                "properties": {"edited": {"type": "boolean"}, "ai_value": {}},
            },
        }
    )
    def get_fields_meta(self, obj: ICP) -> dict[str, dict]:
        return obj.fields_meta()

    def validate_pain_signals(self, value: list) -> list:
        """Keep the signal vocabulary closed on the way in.

        A free-text type would be accepted here and then never match anything
        the signal engine detects, which fails silently and much later.
        """
        valid = {member.value for member in SignalType}
        for entry in value:
            if not isinstance(entry, dict):
                raise serializers.ValidationError("Each signal must be an object.")
            if entry.get("type") not in valid:
                raise serializers.ValidationError(
                    f"Unknown signal type {entry.get('type')!r}. "
                    f"Choose one of: {', '.join(sorted(valid))}."
                )
            if not entry.get("description"):
                raise serializers.ValidationError("Each signal needs a description.")
        return value


class ICPResetSerializer(serializers.Serializer):
    fields = serializers.ListField(
        child=serializers.ChoiceField(choices=[(f, f) for f in ICP.AI_FIELDS]),
        allow_empty=False,
    )


class CountryProfileSerializer(serializers.ModelSerializer):
    """Seeded country facts (PRD section 71). Read-only: these are not a tenant's to edit."""

    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = CountryProfile
        fields = [
            "id",
            "code",
            "name",
            "region",
            "currency",
            "languages",
            "timezones",
            "major_industries",
            "business_hubs",
            "channels",
            "communication_notes",
            "data_protection_law",
            "regulatory_notes",
            "is_launch_market",
        ]
        read_only_fields = fields


class MarketRecommendationSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    country = CountryProfileSerializer(read_only=True)
    fit_label = serializers.CharField(source="get_fit_display", read_only=True)

    class Meta:
        model = MarketRecommendation
        fields = [
            "id",
            "country",
            "fit",
            "fit_label",
            "score",
            "rank",
            "reasoning",
            "factors",
            "recommended_channels",
            "cautions",
            "is_selected",
            "prompt_pin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class MarketRecommendRequestSerializer(serializers.Serializer):
    include_international = serializers.BooleanField(required=False, default=False)


class MarketSelectionSerializer(serializers.Serializer):
    """The markets the customer has actually decided to work."""

    codes = serializers.ListField(child=serializers.CharField(max_length=2), allow_empty=True)


class DiscoveryRunSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    icp = serializers.UUIDField(source="icp.public_id", read_only=True, allow_null=True)

    class Meta:
        model = DiscoveryRun
        fields = [
            "id",
            "icp",
            "provider",
            "is_sample",
            "status",
            "requested",
            "returned",
            "added",
            "already_known",
            "rejected",
            "error_message",
            "created_at",
        ]
        read_only_fields = fields


class DiscoveryRequestSerializer(serializers.Serializer):
    icp = serializers.UUIDField(required=False)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=1000)


class ImportJobSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    source_name = serializers.CharField(source="source.name", read_only=True)
    summary = serializers.SerializerMethodField()

    class Meta:
        model = ImportJob
        fields = [
            "id",
            "original_filename",
            "content_type",
            "size_bytes",
            "source_name",
            "status",
            "column_mapping",
            "detected_headers",
            "sample_rows",
            "summary",
            "errors",
            "error_message",
            "started_at",
            "finished_at",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field({"type": "object", "additionalProperties": {"type": "integer"}})
    def get_summary(self, obj: ImportJob) -> dict:
        return obj.summary()


class ImportUploadSerializer(serializers.Serializer):
    """Validates an upload before a byte of it is stored (PRD section 110)."""

    file = serializers.FileField()
    source_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    icp = serializers.UUIDField(required=False, allow_null=True)

    def validate_file(self, uploaded: Any) -> Any:
        from django.conf import settings

        if uploaded.size > settings.IMPORT_MAX_BYTES:
            limit = settings.IMPORT_MAX_BYTES // (1024 * 1024)
            raise serializers.ValidationError(f"The file is larger than {limit}MB.")

        allowed = settings.IMPORT_ALLOWED_TYPES
        extension = PurePosixPath(uploaded.name or "").suffix.lower()
        # Both the declared type and the extension must be acceptable. Either
        # alone is trivially lied about, and the parser is chosen from the
        # extension, so a mismatch is a reason to refuse rather than guess.
        if extension not in set(allowed.values()):
            raise serializers.ValidationError(
                f"Unsupported file type. Accepted: {', '.join(sorted(set(allowed.values())))}."
            )
        declared = (uploaded.content_type or "").split(";")[0].strip().lower()
        if declared and declared not in allowed:
            raise serializers.ValidationError(
                f"Unsupported content type {declared!r} for a {extension} file."
            )
        return uploaded


class ImportMappingSerializer(serializers.Serializer):
    """The confirmed column mapping, which starts the run."""

    column_mapping = serializers.DictField(child=serializers.CharField(), allow_empty=False)

    def validate_column_mapping(self, mapping: dict) -> dict:
        from apps.leads.importing import CANONICAL_FIELDS

        unknown = set(mapping) - set(CANONICAL_FIELDS)
        if unknown:
            raise serializers.ValidationError(f"Unknown field(s): {', '.join(sorted(unknown))}.")
        # Without one of these there is nothing to identify a company by, and
        # every row would create a new record.
        if not ({"company", "website", "email"} & set(mapping)):
            raise serializers.ValidationError(
                "Map at least one of company, website or email, or rows cannot be matched."
            )
        return mapping


class ProspectResearchSerializer(serializers.ModelSerializer):
    """The sales brief (PRD section 34) and the section 35 explanation.

    ``reason_sentence`` is composed on the server from the two stored halves.
    The client is given the sentence *and* the halves: the sentence to show,
    the halves because the observation is the part that carries evidence and
    the part a rep may legitimately reword.

    ``reason_rejected`` is exposed on purpose. "Nothing to say yet" and "the
    agent wrote something we could not verify and discarded it" are different
    situations, and a reader who cannot tell them apart will assume the first.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    company = serializers.UUIDField(source="company.public_id", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    icp_name = serializers.CharField(source="icp.name", read_only=True, default=None)
    reason_sentence = serializers.CharField(read_only=True)
    has_reason = serializers.BooleanField(read_only=True)
    fields_meta = serializers.SerializerMethodField()
    source_signal_count = serializers.SerializerMethodField()

    class Meta:
        model = ProspectResearch
        fields = [
            "id",
            "company",
            "company_name",
            "icp_name",
            "summary",
            "why_they_may_buy",
            "likely_pain",
            "possible_use_case",
            "suggested_approach",
            "personalization_points",
            "decision_maker_titles",
            "reason_sentence",
            "reason_observation",
            "reason_implication",
            "reason_evidence",
            "reason_confidence",
            "reason_rejected",
            "has_reason",
            "evidence",
            "unknowns",
            "confidence",
            "status",
            "research_error",
            "prompt_pin",
            "researched_at",
            "score_at_research",
            "source_signal_count",
            "edited_fields",
            "fields_meta",
        ]
        read_only_fields = [
            "id",
            "company",
            "company_name",
            "icp_name",
            "reason_sentence",
            "reason_evidence",
            "reason_confidence",
            "reason_rejected",
            "has_reason",
            "evidence",
            "unknowns",
            "confidence",
            "status",
            "research_error",
            "prompt_pin",
            "researched_at",
            "score_at_research",
            "source_signal_count",
            "edited_fields",
            "fields_meta",
        ]

    @extend_schema_field({"type": "object"})
    def get_fields_meta(self, obj: ProspectResearch) -> dict:
        return obj.fields_meta()

    def get_source_signal_count(self, obj: ProspectResearch) -> int:
        return obj.source_signals.count()


class MailboxSerializer(serializers.ModelSerializer):
    """A connected mailbox (PRD section 39).

    ``secret`` is write-only in the strongest sense available: it is accepted
    on write, never returned, and never round-tripped through an edit form.
    There is no "show password", because the only reason to read a credential
    back out of the database is to put it somewhere less safe.

    What *is* returned is everything needed to judge the mailbox without it:
    whether a credential is stored, whether it has been verified, what it may
    send today, and what its domain publishes.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    secret = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_secret = serializers.BooleanField(read_only=True)
    #: Write-only for the same reason as the sending credential. Unlike the
    #: credential, a customer has to paste this one *into* the provider's
    #: console, so the URL it belongs to is returned and the secret is not.
    webhook_secret = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_webhook_secret = serializers.BooleanField(read_only=True)
    webhook_url = serializers.SerializerMethodField()
    domain = serializers.CharField(read_only=True)
    allowance_today = serializers.SerializerMethodField()
    is_warming_up = serializers.BooleanField(read_only=True)
    can_send_now = serializers.SerializerMethodField()
    bounce_rate = serializers.FloatField(read_only=True)
    complaint_rate = serializers.FloatField(read_only=True)
    reputation_warning = serializers.CharField(read_only=True)
    domain_ready = serializers.BooleanField(read_only=True)

    class Meta:
        model = MailboxConnection
        fields = [
            "id",
            "provider",
            "email_address",
            "display_name",
            "reply_to",
            "status",
            "last_error",
            "verified_at",
            "host",
            "port",
            "use_tls",
            "username",
            "secret",
            "has_secret",
            "domain",
            "daily_limit",
            "hourly_limit",
            "warmup_started_on",
            "allowance_today",
            "is_warming_up",
            "send_window_start",
            "send_window_end",
            "send_days",
            "timezone_name",
            "can_send_now",
            "sent_total",
            "bounced_total",
            "complained_total",
            "bounce_rate",
            "complaint_rate",
            "reputation_warning",
            "last_sent_at",
            "domain_report",
            "domain_checked_at",
            "domain_ready",
            "webhook_secret",
            "has_webhook_secret",
            "webhook_url",
            "last_event_at",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "last_error",
            "verified_at",
            "has_secret",
            "has_webhook_secret",
            "webhook_url",
            "last_event_at",
            "domain",
            "allowance_today",
            "is_warming_up",
            "can_send_now",
            "sent_total",
            "bounced_total",
            "complained_total",
            "bounce_rate",
            "complaint_rate",
            "reputation_warning",
            "last_sent_at",
            "domain_report",
            "domain_checked_at",
            "domain_ready",
            "created_at",
        ]

    def get_webhook_url(self, obj: MailboxConnection) -> str:
        """Where this mailbox's provider should post its events.

        Returned rather than the secret, because the customer pastes this URL
        into the provider's console. It carries a per-mailbox token so the
        organization is known before a payload is parsed -- see
        ``MailboxConnection.webhook_token``.
        """
        from apps.messaging.webhooks import VERIFIERS

        if obj.provider not in VERIFIERS or not obj.webhook_token:
            return ""
        base = getattr(settings, "PUBLIC_API_URL", "").rstrip("/")
        return f"{base}/api/v1/webhooks/{obj.provider}/{obj.webhook_token}"

    def get_allowance_today(self, obj: MailboxConnection) -> int:
        return obj.allowance_for()

    def get_can_send_now(self, obj: MailboxConnection) -> bool:
        return obj.within_sending_window()

    def create(self, validated_data: dict) -> MailboxConnection:
        secret = validated_data.pop("secret", "")
        webhook_secret = validated_data.pop("webhook_secret", "")
        mailbox = MailboxConnection(**validated_data)
        mailbox.set_secret(secret)
        mailbox.set_webhook_secret(webhook_secret)
        mailbox.save()
        return mailbox

    def update(self, instance: MailboxConnection, validated_data: dict) -> MailboxConnection:
        secret = validated_data.pop("secret", None)
        webhook_secret = validated_data.pop("webhook_secret", None)
        if webhook_secret:
            # Same rule as the sending credential: an empty field in an edit
            # form means leave it alone, never clear it. Unlike the sending
            # credential this does not reset the mailbox status -- a webhook
            # secret has nothing to do with whether the mailbox can send.
            instance.set_webhook_secret(webhook_secret)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if secret:
            # Only when a new one is supplied. An empty field in an edit form
            # means "leave it alone", never "clear the credential".
            instance.set_secret(secret)
            # A new credential has not been proved to work, so the mailbox
            # stops being connected until it is verified again. Leaving the
            # old status would let a customer paste a typo over a working key
            # and be told everything is fine until the next campaign.
            from apps.messaging.models import MailboxStatus

            instance.status = MailboxStatus.PENDING
            instance.verified_at = None
        instance.save()
        return instance


class SuppressionEntrySerializer(serializers.ModelSerializer):
    """One row of the suppression list (PRD section 63).

    ``value`` is returned in full here, unlike on the public unsubscribe page:
    this is the customer's own list, and a suppression list you cannot read is
    one you cannot check before a campaign. A redacted entry shows nothing,
    because the address was erased on request and the hash is all that remains.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    is_removable = serializers.BooleanField(read_only=True)
    is_redacted = serializers.BooleanField(read_only=True)
    added_by = serializers.CharField(source="created_by.email", read_only=True, default=None)

    class Meta:
        model = SuppressionEntry
        fields = [
            "id",
            "kind",
            "value",
            "scope",
            "reason",
            "source",
            "notes",
            "suppressed_at",
            "is_removable",
            "is_redacted",
            "added_by",
            "evidence",
            "created_at",
        ]
        read_only_fields = fields


class SuppressionCreateSerializer(serializers.Serializer):
    address = serializers.CharField(max_length=320)
    scope = serializers.ChoiceField(choices=SuppressionScope.choices, default=SuppressionScope.ALL)
    # Deliberately a narrow set. `unsubscribed` and `complained` record what a
    # person did and are written by the unsubscribe route and the webhook
    # handlers; an operator adding a row by hand is doing something else, and
    # letting them pick those labels would make the list's history unreliable.
    reason = serializers.ChoiceField(
        choices=[
            (SuppressionReason.MANUAL, "Added by hand"),
            (SuppressionReason.IMPORTED, "Imported"),
            (SuppressionReason.LEGAL_REQUEST, "Legal or erasure request"),
        ],
        default=SuppressionReason.MANUAL,
    )
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True)


class SuppressionImportSerializer(serializers.Serializer):
    # Blanks are allowed through on purpose and counted as skipped by the
    # service. A ten-thousand-row suppression list with one empty line in it
    # must not be rejected whole: the rows that parse are exactly the ones
    # somebody is relying on not to be contacted.
    addresses = serializers.ListField(
        child=serializers.CharField(max_length=320, allow_blank=True),
        allow_empty=False,
        max_length=10_000,
    )


class ConsentRecordSerializer(serializers.Serializer):
    address = serializers.CharField(max_length=320)
    basis = serializers.ChoiceField(
        choices=ConsentBasis.choices, default=ConsentBasis.LEGITIMATE_INTEREST
    )
    source = serializers.CharField(max_length=200, required=False, allow_blank=True)
    evidence = serializers.CharField(required=False, allow_blank=True)
    country = serializers.CharField(max_length=2, required=False, allow_blank=True)


class RegionalPolicySerializer(serializers.ModelSerializer):
    """What a market requires, and what that means in practice."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    requirements = serializers.SerializerMethodField()

    class Meta:
        model = RegionalPolicy
        fields = [
            "id",
            "code",
            "name",
            "law",
            "b2b_requires_prior_consent",
            "opt_out_required",
            "sender_identity_required",
            "postal_address_required",
            "opt_out_honoured_within_days",
            "max_retention_days",
            "requirements",
            "notes",
        ]
        read_only_fields = fields

    @extend_schema_field({"type": "array", "items": {"type": "string"}})
    def get_requirements(self, obj: RegionalPolicy) -> list[str]:
        return obj.requirements()


class UnsubscribeSerializer(serializers.Serializer):
    """Optional detail from the unsubscribe page. Never required.

    A reason box is useful feedback and must never be a condition of leaving:
    the opt-out has to work on the first click, which is also what RFC 8058
    requires of the one-click POST.
    """

    reason = serializers.CharField(max_length=255, required=False, allow_blank=True)


class WebsiteAuditRequestSerializer(serializers.Serializer):
    """What a stranger submits (PRD sections 17, 49)."""

    url = serializers.CharField(max_length=2048)
    # Section 17's "optional signup". Optional means the audit runs and is
    # shown in full without it; it is not a gate.
    email = serializers.EmailField(required=False, allow_blank=True)


class WebsiteAuditSerializer(serializers.ModelSerializer):
    """An audit result.

    ``checks`` carries every measurement with what was found and how to fix
    it, and ``judged`` says whether a model saw the page at all -- because an
    audit that ran its measured half and lost the model call is still a
    useful result, and a reader is entitled to know which they have.

    The submitted email is never echoed back. It arrived from an anonymous
    form and the result is shared by link, so returning it would publish an
    address to whoever the link reaches.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    band = serializers.CharField(read_only=True)
    failed_checks = serializers.SerializerMethodField()

    class Meta:
        model = WebsiteAudit
        fields = [
            "id",
            "url",
            "final_url",
            "domain",
            "status",
            "error_reason",
            "overall_score",
            "band",
            "scores",
            "checks",
            "failed_checks",
            "performance",
            "recommendations",
            "notes",
            "what_they_sell",
            "who_its_for",
            "confidence",
            "judged",
            "page_title",
            "page_description",
            "fetched_at",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field({"type": "array", "items": {"type": "object"}})
    def get_failed_checks(self, obj: WebsiteAudit) -> list[dict]:
        return obj.failed_checks


class ResearchResetSerializer(serializers.Serializer):
    fields = serializers.ListField(
        child=serializers.ChoiceField(choices=ProspectResearch.AI_FIELDS),
        allow_empty=False,
    )


class ScoringProfileSerializer(serializers.ModelSerializer):
    """The section 32 weighting, as a plain mapping.

    Weights are not required to add up to anything. A customer who sets every
    component to 10 means "weigh these equally", and the engine normalises by
    whatever they total -- so validating a sum to 100 would reject a sensible
    intent and tell them nothing useful.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    weights = serializers.DictField(child=serializers.IntegerField(min_value=0, max_value=100))
    components = serializers.SerializerMethodField()
    is_customised = serializers.BooleanField(read_only=True)
    updated_by_email = serializers.CharField(source="updated_by.email", read_only=True)

    class Meta:
        model = ScoringProfile
        fields = [
            "id",
            "weights",
            "components",
            "is_customised",
            "notes",
            "updated_by_email",
            "updated_at",
        ]
        read_only_fields = ["id", "components", "is_customised", "updated_by_email", "updated_at"]

    @extend_schema_field({"type": "array", "items": {"type": "object"}})
    def get_components(self, obj: ScoringProfile) -> list[dict]:
        """The vocabulary, so a client can build the form without hardcoding it."""
        weights = obj.resolved_weights()
        return [
            {
                "component": value,
                "label": str(label),
                "weight": weights.get(value, 0),
                "default": DEFAULT_WEIGHTS.get(value, 0),
            }
            for value, label in ScoreComponent.choices
        ]

    def validate_weights(self, value: dict) -> dict:
        unknown = sorted(set(value) - set(ScoreComponent.values))
        if unknown:
            raise serializers.ValidationError(f"Unknown scoring components: {', '.join(unknown)}.")
        if not any(value.values()):
            raise serializers.ValidationError(
                "At least one component must carry some weight, or the score has no meaning."
            )
        # Merged rather than replaced, so omitting a component leaves it at
        # its current weight instead of silently zeroing it.
        return merge_weights(
            {**self.instance.resolved_weights(), **value} if self.instance else value
        )


class ProspectContactSerializer(serializers.ModelSerializer):
    """The one contact a prospect row shows (PRD section 117, "contact")."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    name = serializers.CharField(source="display_name", read_only=True)
    contactable = serializers.BooleanField(source="can_be_emailed", read_only=True)

    class Meta:
        model = Person
        fields = ["id", "name", "job_title", "email", "email_status", "contactable"]
        read_only_fields = fields


class LeadSignalSerializer(serializers.ModelSerializer):
    """One buying signal (PRD section 33), with everything needed to judge it.

    ``evidence`` is included in full rather than counted. Section 58 makes the
    evidence the product: a rep about to mention a signal in a message needs
    to read the quote and follow the link first, and a UI that had to fetch
    each signal individually to show that would fetch none of them.

    ``strength`` and ``decayed_strength`` are both returned because they
    answer different questions -- how good this signal is, and how good it is
    *today*. Showing only the decayed figure makes a strong month-old signal
    indistinguishable from a weak new one.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    company = serializers.UUIDField(source="company.public_id", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    company_domain = serializers.CharField(source="company.domain", read_only=True)
    decayed_strength = serializers.SerializerMethodField()
    freshness = serializers.SerializerMethodField()
    age_days = serializers.SerializerMethodField()
    is_active = serializers.SerializerMethodField()
    is_dismissed = serializers.BooleanField(read_only=True)

    class Meta:
        model = LeadSignal
        fields = [
            "id",
            "company",
            "company_name",
            "company_domain",
            "signal_type",
            "title",
            "description",
            "detector",
            "strength",
            "decayed_strength",
            "freshness",
            "confidence",
            "occurred_at",
            "detected_at",
            "last_seen_at",
            "expires_at",
            "age_days",
            "is_active",
            "is_dismissed",
            "dismiss_reason",
            "source",
            "source_url",
            "evidence",
        ]
        read_only_fields = fields

    def get_decayed_strength(self, obj: LeadSignal) -> int:
        return obj.decayed_strength()

    def get_freshness(self, obj: LeadSignal) -> float:
        return obj.freshness()

    def get_age_days(self, obj: LeadSignal) -> int:
        return obj.age_days()

    def get_is_active(self, obj: LeadSignal) -> bool:
        return obj.is_active()


class SignalDismissSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True)


class ProspectSignalSerializer(serializers.ModelSerializer):
    """The compact form shown on a prospect row (PRD section 117)."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    decayed_strength = serializers.SerializerMethodField()
    evidence_count = serializers.SerializerMethodField()

    class Meta:
        model = LeadSignal
        fields = [
            "id",
            "signal_type",
            "title",
            "occurred_at",
            "detected_at",
            "expires_at",
            "strength",
            "decayed_strength",
            "confidence",
            "source",
            "source_url",
            "evidence_count",
        ]
        read_only_fields = fields

    def get_decayed_strength(self, obj: LeadSignal) -> int:
        return obj.decayed_strength()

    def get_evidence_count(self, obj: LeadSignal) -> int:
        return len(obj.evidence or [])


class CompanyEventSerializer(serializers.ModelSerializer):
    """A recorded fact about a company, as distinct from a signal.

    Kept available because the two are not interchangeable: an event is dated
    history that never expires, a signal is a reason to call that does.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = CompanyEvent
        fields = ["id", "event_type", "title", "occurred_at", "url", "source", "confidence"]
        read_only_fields = fields


class ProspectSerializer(serializers.ModelSerializer):
    """One row of the prospect table (PRD section 117).

    The columns the PRD names are assembled here rather than left to the
    client: `score`, `status`, `owner` and `last activity` live on the Lead,
    `signals` on the company's events, and a table that had to stitch those
    together itself would make N+1 queries to draw one page.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    contact = serializers.SerializerMethodField()
    signals = serializers.SerializerMethodField()
    lead = serializers.SerializerMethodField()
    reason = serializers.SerializerMethodField()
    is_stale = serializers.BooleanField(read_only=True)

    class Meta:
        model = Company
        fields = [
            "id",
            "name",
            "domain",
            "website",
            "country",
            "city",
            "industry",
            "employee_range",
            "description",
            "status",
            "source",
            "last_verified_at",
            "is_stale",
            "contact",
            "signals",
            "lead",
            "reason",
        ]
        read_only_fields = fields

    @extend_schema_field(ProspectContactSerializer(allow_null=True))
    def get_contact(self, obj: Company) -> dict | None:
        # `prefetched_people` is set by the view; falling back to a query here
        # would reintroduce the N+1 the prefetch exists to avoid.
        people = getattr(obj, "prefetched_people", None)
        if people is None:
            return None
        best = next((person for person in people if person.can_be_emailed), None)
        chosen = best or (people[0] if people else None)
        return ProspectContactSerializer(chosen).data if chosen else None

    @extend_schema_field(ProspectSignalSerializer(many=True))
    def get_signals(self, obj: Company) -> list:
        # `active_signals` is set by the view's prefetch and holds live
        # signals only. An expired one is not a reason to call, and putting it
        # on the row would undo the expiry that makes signals trustworthy.
        return ProspectSignalSerializer(getattr(obj, "active_signals", []), many=True).data

    @extend_schema_field(
        {
            "type": "object",
            "nullable": True,
            "properties": {
                "id": {"type": "string"},
                "status": {"type": "string"},
                "score": {"type": "integer"},
                "band": {"type": "string"},
                "confidence": {"type": "integer"},
                "scored_at": {"type": "string", "nullable": True},
                "owner": {"type": "string", "nullable": True},
                "last_activity_at": {"type": "string", "nullable": True},
            },
        }
    )
    @extend_schema_field(
        {
            "type": "object",
            "nullable": True,
            "properties": {
                "sentence": {"type": "string"},
                "confidence": {"type": "string"},
                "evidence_count": {"type": "integer"},
                "rejected": {"type": "string"},
            },
        }
    )
    def get_reason(self, obj: Company) -> dict | None:
        """The section 35 explanation, where one has been verified."""
        research = getattr(obj, "prefetched_research", None)
        if not research:
            return None
        brief = research[0]
        if not brief.has_reason:
            # Still returned, carrying why. A row that silently shows nothing
            # looks identical whether the agent has not run, found nothing
            # worth saying, or wrote something that failed verification.
            return {
                "sentence": "",
                "confidence": "",
                "evidence_count": 0,
                "rejected": brief.reason_rejected,
            }
        return {
            "sentence": brief.reason_sentence,
            "confidence": brief.reason_confidence,
            "evidence_count": len(brief.reason_evidence or []),
            "rejected": "",
        }

    def get_lead(self, obj: Company) -> dict | None:
        leads = getattr(obj, "prefetched_leads", None)
        if not leads:
            return None
        lead = leads[0]
        breakdown = lead.score_breakdown or {}
        return {
            "id": str(lead.public_id),
            "status": lead.status,
            "score": lead.score,
            # The band and confidence come from the stored breakdown rather
            # than being recomputed here: the server names the band so the
            # label and the badge colour cannot disagree, and a score of 82
            # from three components is a different claim from 82 from eight.
            "band": breakdown.get("band", ""),
            "confidence": breakdown.get("confidence"),
            "scored_at": lead.scored_at,
            "owner": lead.owner.get_full_name() if lead.owner else None,
            "last_activity_at": lead.last_activity_at,
        }


class SavedSearchSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    created_by_email = serializers.CharField(source="created_by.email", read_only=True)

    class Meta:
        model = SavedSearch
        fields = [
            "id",
            "name",
            "description",
            "filters",
            "is_shared",
            "created_by_email",
            "last_run_at",
            "last_result_count",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "created_by_email",
            "last_run_at",
            "last_result_count",
            "created_at",
        ]


# --------------------------------------------------------------------------- #
# Campaigns (PRD section 36)
# --------------------------------------------------------------------------- #


class VariantSerializer(serializers.ModelSerializer):
    """One way of writing a step (PRD section 8.10)."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    problems = serializers.SerializerMethodField()

    class Meta:
        model = Variant
        fields = ["id", "label", "subject", "body", "is_active", "problems"]
        read_only_fields = ["id", "problems"]

    def get_problems(self, obj: Variant) -> list[str]:
        return obj.problems()


class SequenceStepSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    variants = VariantSerializer(many=True, read_only=True)
    problems = serializers.SerializerMethodField()

    class Meta:
        model = SequenceStep
        fields = [
            "id",
            "position",
            "name",
            "delay_days",
            "delay_hours",
            "subject",
            "body",
            "variants",
            "problems",
        ]
        read_only_fields = ["id", "position", "variants", "problems"]

    def get_problems(self, obj: SequenceStep) -> list[str]:
        return obj.problems()


class CampaignSerializer(serializers.ModelSerializer):
    """A campaign (PRD section 36).

    ``status`` is read-only. A campaign moves between statuses through
    ``launch``, ``pause`` and ``stop``, each of which has rules and side
    effects: planning messages, cancelling them, recording who approved it.
    A writable status field would be a way to start a campaign without any of
    that happening.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    steps = SequenceStepSerializer(many=True, read_only=True)
    mailbox_ids = serializers.SlugRelatedField(
        slug_field="public_id",
        source="mailboxes",
        many=True,
        required=False,
        queryset=MailboxConnection.objects.all(),
    )
    icp_id = serializers.SlugRelatedField(
        slug_field="public_id",
        source="icp",
        required=False,
        allow_null=True,
        queryset=ICP.objects.all(),
    )
    enrolled = serializers.SerializerMethodField()
    problems = serializers.SerializerMethodField()
    can_launch = serializers.BooleanField(read_only=True)
    launched_by_email = serializers.CharField(source="launched_by.email", read_only=True)

    class Meta:
        model = Campaign
        fields = [
            "id",
            "name",
            "status",
            "channel",
            "icp_id",
            "countries",
            "industries",
            "mailbox_ids",
            "approval_mode",
            "review_first_count",
            "personalize_mode",
            "daily_cap",
            "stop_on_reply",
            "starts_at",
            "ends_at",
            "steps",
            "enrolled",
            "problems",
            "can_launch",
            "launched_at",
            "launched_by_email",
            "stopped_at",
            "stop_reason",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "steps",
            "enrolled",
            "problems",
            "can_launch",
            "launched_at",
            "launched_by_email",
            "stopped_at",
            "stop_reason",
            "created_at",
        ]

    def get_enrolled(self, obj: Campaign) -> int:
        return obj.enrollments.count()

    def get_problems(self, obj: Campaign) -> list[str]:
        return obj.problems()


class EnrollmentSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    person_name = serializers.CharField(source="person.full_name", read_only=True)
    person_email = serializers.CharField(source="person.email", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    mailbox = serializers.CharField(source="mailbox.email_address", read_only=True)
    segment_name = serializers.CharField(source="segment.name", read_only=True)
    offer_name = serializers.CharField(source="offer.name", read_only=True)

    class Meta:
        model = Enrollment
        fields = [
            "id",
            "person_name",
            "person_email",
            "company_name",
            "mailbox",
            "segment_name",
            "offer_name",
            "status",
            "last_position",
            "enrolled_at",
            "finished_at",
            "stop_reason",
        ]
        read_only_fields = fields


class CampaignMessageSerializer(serializers.ModelSerializer):
    """One planned or delivered message.

    ``personalized`` and ``personalization_note`` are returned together on
    purpose: "the agent did not write this one" is only useful alongside why,
    and a customer judging whether personalisation is worth paying for needs
    to see the ones it declined and the reasons.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    variant_label = serializers.CharField(source="variant.label", read_only=True)
    offer_name = serializers.CharField(source="offer.name", read_only=True)
    segment_name = serializers.CharField(source="segment.name", read_only=True)
    step_position = serializers.IntegerField(source="step.position", read_only=True)

    class Meta:
        model = Message
        fields = [
            "id",
            "to_address",
            "subject",
            "body",
            "status",
            "scheduled_for",
            "step_position",
            "variant_label",
            "offer_name",
            "segment_name",
            "personalized",
            "personalization_note",
            "window_note",
            "attempted_at",
            "sent_at",
            "error",
            "blocked_reason",
            "skip_reason",
        ]
        read_only_fields = fields


class EnrollRequestSerializer(serializers.Serializer):
    """Who to add, and which arm they belong to."""

    person_ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=2000
    )
    segment_id = serializers.UUIDField(required=False, allow_null=True)
    offer_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=True, max_length=8
    )


class StepWriteSerializer(serializers.Serializer):
    """Adding a step. Position is assigned, never chosen.

    A caller that picks its own position can collide with an existing one, and
    the unique constraint would reject the whole request with a database
    error rather than a sentence.
    """

    name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    subject = serializers.CharField(required=False, allow_blank=True, max_length=500)
    body = serializers.CharField(required=False, allow_blank=True)
    delay_days = serializers.IntegerField(required=False, min_value=0, max_value=365)
    delay_hours = serializers.IntegerField(required=False, min_value=0, max_value=23)


class VariantWriteSerializer(serializers.Serializer):
    step_id = serializers.UUIDField()
    label = serializers.CharField(max_length=60)
    subject = serializers.CharField(required=False, allow_blank=True, max_length=500)
    body = serializers.CharField(required=False, allow_blank=True)


class CampaignActionSerializer(serializers.Serializer):
    """A reason, for the actions that end something."""

    reason = serializers.CharField(required=False, allow_blank=True, max_length=255)


class SegmentSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Segment
        fields = ["id", "name", "description", "criteria", "created_at"]
        read_only_fields = ["id", "created_at"]


class OfferSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = Offer
        fields = ["id", "name", "description", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]


class CampaignPlanRequestSerializer(serializers.Serializer):
    """One or two sentences describing the campaign (PRD section 37)."""

    brief = serializers.CharField(max_length=2000)
    icp_id = serializers.UUIDField(required=False, allow_null=True)


class CampaignPlanAcceptSerializer(serializers.Serializer):
    """An approved plan, as edited by a person.

    The plan comes back from the client rather than being read from the job
    that produced it, so the strategy and the copy can be corrected first.
    That is the point: what ends up on the campaign should be text a human
    approved, and an uneditable plan would make the model the author of what
    gets sent.
    """

    plan = serializers.JSONField()
    name = serializers.CharField(required=False, allow_blank=True, max_length=200)


class InboundMessageSerializer(serializers.ModelSerializer):
    """One arrived email (PRD sections 42, 43).

    ``new_text`` is returned alongside ``body`` because they answer different
    questions: the body is the record, and the new text is what this person
    wrote *this time*. An inbox preview built from the body shows our own
    quoted footer back to us.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    matched_with_certainty = serializers.BooleanField(read_only=True)
    replying_to_subject = serializers.CharField(source="replying_to.subject", read_only=True)
    is_classified = serializers.BooleanField(read_only=True)
    classification_attempted = serializers.BooleanField(read_only=True)
    needs_a_human = serializers.BooleanField(read_only=True)

    class Meta:
        model = InboundMessage
        fields = [
            "id",
            "from_address",
            "from_name",
            "subject",
            "body",
            "new_text",
            "is_human",
            "auto_reply_kind",
            "opt_out_detected",
            "matched_by",
            "matched_with_certainty",
            "replying_to_subject",
            "source",
            "received_at",
            # Section 42. The label never travels alone: the reasoning, the
            # confidence and the prompt version go with it, because a bare
            # category is an assertion and section 8.9 wants what it rests
            # on beside it. `is_classified` and `classification_attempted`
            # are both returned so a screen can tell "not looked at yet"
            # from "looked at and could not tell" -- one is a queue that has
            # not drained and the other is a failure with a reason.
            "category",
            "category_confidence",
            "category_reasoning",
            "category_next_step",
            "category_opt_out",
            "category_prompt_pin",
            "classified_at",
            "classification_error",
            "is_classified",
            "classification_attempted",
            "needs_a_human",
        ]
        read_only_fields = fields


class ConversationSerializer(serializers.ModelSerializer):
    """A thread with one person (PRD section 43)."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    person_name = serializers.CharField(source="person.full_name", read_only=True)
    person_email = serializers.CharField(source="person.email", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    campaign_name = serializers.CharField(source="campaign.name", read_only=True)
    mailbox = serializers.CharField(source="mailbox.email_address", read_only=True)
    owner_email = serializers.CharField(source="owner.email", read_only=True)
    has_human_reply = serializers.BooleanField(read_only=True)
    brief_is_current = serializers.BooleanField(read_only=True)
    latest = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = [
            "id",
            "person_name",
            "person_email",
            "company_name",
            "campaign_name",
            "mailbox",
            "subject",
            "state",
            "matched_by",
            "inbound_count",
            "human_inbound_count",
            "has_human_reply",
            # The label on the newest classified reply (section 42), which is
            # what the inbox filters and sorts on. Blank means no reply in
            # this thread has been classified yet -- not that none could be.
            "latest_category",
            "latest_category_at",
            "first_sent_at",
            "last_inbound_at",
            "last_outbound_at",
            "closed_at",
            "owner_email",
            "latest",
            # Section 43's panel. The draft is returned so a person can read
            # and edit it; nothing in this product sends it.
            "ai_summary",
            "ai_what_they_want",
            "ai_sentiment",
            "ai_next_action",
            "ai_next_action_why",
            "ai_draft_reply",
            "ai_draft_rejected",
            "ai_commitments_avoided",
            "ai_unknowns",
            "ai_confidence",
            "ai_briefed_at",
            "brief_is_current",
            "created_at",
        ]
        read_only_fields = [field for field in fields if field not in {"state", "subject"}]

    def get_latest(self, obj: Conversation) -> dict | None:
        """The most recent arrival, so a list does not need a second request.

        Prefers the latest *human* message: a thread whose newest entry is an
        out-of-office should still preview what the person actually said.
        """
        messages = list(obj.inbound.order_by("-received_at")[:5])
        if not messages:
            return None
        latest = next((m for m in messages if m.is_human), messages[0])
        return {
            "from_address": latest.from_address,
            "preview": latest.new_text[:280],
            "is_human": latest.is_human,
            "auto_reply_kind": latest.auto_reply_kind,
            "received_at": latest.received_at,
            # This message's own label, which is not always the thread's:
            # `latest_category` follows the newest *classified* reply and
            # this one may be newer and still in the queue.
            "category": latest.category,
            "category_confidence": latest.category_confidence,
            "classification_attempted": latest.classified_at is not None,
        }


class AbuseFindingSerializer(serializers.ModelSerializer):
    """Something section 64 found (PRD section 64).

    ``evidence`` is returned because a claim about somebody's sending has to
    carry what it was measured from -- section 8.9. "Your complaint rate is
    too high" without the numbers is an accusation.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    campaign_name = serializers.CharField(source="campaign.name", read_only=True)
    mailbox = serializers.CharField(source="mailbox.email_address", read_only=True)
    is_open = serializers.BooleanField(read_only=True)
    actions = serializers.SerializerMethodField()

    class Meta:
        model = AbuseFinding
        fields = [
            "id",
            "kind",
            "severity",
            "detail",
            "fix",
            "evidence",
            "campaign_name",
            "mailbox",
            "times_seen",
            "first_seen_at",
            "last_seen_at",
            "resolved_at",
            "resolution",
            "is_open",
            "actions",
        ]
        read_only_fields = fields

    def get_actions(self, obj: AbuseFinding) -> list[dict]:
        """What was done, and whether a machine or a person did it.

        A customer asking "who stopped my campaign?" gets either a name or
        "automatically, and here is the measurement".
        """
        return [
            {
                "id": str(action.public_id),
                "action": action.action,
                "reason": action.reason,
                "automatic": action.was_automatic,
                "applied_by": action.applied_by.email if action.applied_by else None,
                "applied_at": action.applied_at,
                "reverted_at": action.reverted_at,
                "active": action.is_active,
            }
            for action in obj.actions.all().select_related("applied_by")
        ]


# --------------------------------------------------------------------------- #
# Pipeline (PRD section 44)
# --------------------------------------------------------------------------- #


class StageSerializer(serializers.ModelSerializer):
    """One column of a pipeline.

    ``kind`` and ``counts_as_qualified`` are writable and ``name`` is just a
    label, which is the whole design: nothing in this product decides what a
    stage means by reading its name, so a customer can call the won stage
    whatever they like without breaking revenue attribution.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    is_closed = serializers.BooleanField(read_only=True)

    class Meta:
        model = Stage
        fields = [
            "id",
            "name",
            "position",
            "kind",
            "counts_as_qualified",
            "win_probability",
            "description",
            "is_closed",
        ]
        read_only_fields = ["id", "is_closed"]

    def to_representation(self, instance: Stage) -> dict:
        data = super().to_representation(instance)
        data["name"] = pipeline_names.stage_name(data["name"])
        data["description"] = pipeline_names.stage_description(data["description"])
        return data


class PipelineSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    stages = StageSerializer(many=True, read_only=True)
    qualifies_anywhere = serializers.BooleanField(read_only=True)

    class Meta:
        model = Pipeline
        fields = [
            "id",
            "name",
            "description",
            "is_default",
            "is_archived",
            "stages",
            # Surfaced because a pipeline where nothing qualifies makes the
            # product's headline metric unavailable rather than zero, and a
            # screen has to be able to say which (section 8.9).
            "qualifies_anywhere",
            "created_at",
        ]
        read_only_fields = ["id", "stages", "qualifies_anywhere", "created_at"]

    def to_representation(self, instance: Pipeline) -> dict:
        data = super().to_representation(instance)
        data["name"] = pipeline_names.pipeline_name(data["name"])
        data["description"] = pipeline_names.pipeline_description(data["description"])
        return data


class StageChangeSerializer(serializers.ModelSerializer):
    """One move. ``by`` is null when a machine did it."""

    id = serializers.UUIDField(source="public_id", read_only=True)
    by_email = serializers.CharField(source="by.email", read_only=True, default=None)
    from_stage_name = serializers.CharField(source="from_stage.name", read_only=True, default=None)

    class Meta:
        model = StageChange
        fields = ["id", "from_stage_name", "to_stage_name", "by_email", "note", "at"]
        read_only_fields = fields

    def to_representation(self, instance: StageChange) -> dict:
        data = super().to_representation(instance)
        for key in ("from_stage_name", "to_stage_name"):
            if data.get(key):
                data[key] = pipeline_names.stage_name(data[key])
        return data


class OpportunitySerializer(serializers.ModelSerializer):
    """One deal.

    ``stage`` is read-only here on purpose. A move has to write history and
    stamp qualification, and a plain PATCH on a foreign key would do neither
    -- so moving is its own action on the viewset.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    stage_id = serializers.UUIDField(source="stage.public_id", read_only=True)
    stage_name = serializers.SerializerMethodField()
    stage_kind = serializers.CharField(source="stage.kind", read_only=True)
    pipeline_id = serializers.UUIDField(source="pipeline.public_id", read_only=True)
    pipeline_name = serializers.CharField(source="pipeline.name", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    person_name = serializers.CharField(source="person.full_name", read_only=True, default=None)
    person_email = serializers.CharField(source="person.email", read_only=True, default=None)
    campaign_name = serializers.CharField(source="campaign.name", read_only=True, default=None)
    conversation_id = serializers.UUIDField(
        source="conversation.public_id", read_only=True, default=None
    )
    owner_email = serializers.CharField(source="owner.email", read_only=True, default=None)
    is_open = serializers.BooleanField(read_only=True)
    is_won = serializers.BooleanField(read_only=True)
    is_lost = serializers.BooleanField(read_only=True)
    # Both, because they answer different questions: one is a historical fact
    # no later move retracts, the other is where the card sits today.
    was_ever_qualified = serializers.BooleanField(read_only=True)
    is_qualified_now = serializers.BooleanField(read_only=True)
    days_in_stage = serializers.IntegerField(read_only=True)
    open_tasks = serializers.SerializerMethodField()

    class Meta:
        model = Opportunity
        fields = [
            "id",
            "title",
            "stage_id",
            "stage_name",
            "stage_kind",
            "pipeline_id",
            "pipeline_name",
            "company_name",
            "person_name",
            "person_email",
            "source",
            "campaign_name",
            "conversation_id",
            "value_minor",
            "currency",
            "expected_close_on",
            "owner_email",
            "qualified_at",
            "closed_at",
            "close_reason",
            "last_activity_at",
            "notes",
            "is_open",
            "is_won",
            "is_lost",
            "was_ever_qualified",
            "is_qualified_now",
            "days_in_stage",
            "open_tasks",
            "created_at",
        ]
        read_only_fields = [
            field
            for field in fields
            if field not in {"title", "value_minor", "currency", "expected_close_on", "notes"}
        ]

    def get_stage_name(self, obj: Opportunity) -> str:
        return pipeline_names.stage_name(obj.stage.name)

    def get_open_tasks(self, obj: Opportunity) -> int:
        return sum(1 for task in obj.tasks.all() if task.done_at is None)

    def validate(self, attrs: dict) -> dict:
        """A figure without a currency is not an amount (ADR 0005)."""
        if "currency" in attrs:
            try:
                attrs["currency"] = normalize_currency(attrs["currency"])
            except UnsupportedCurrency as exc:
                raise serializers.ValidationError({"currency": str(exc)}) from exc
        value = attrs.get("value_minor", getattr(self.instance, "value_minor", None))
        currency = attrs.get("currency", getattr(self.instance, "currency", ""))
        if value is not None and not currency:
            raise serializers.ValidationError(
                {"currency": "A value needs a currency. 400000 is not an amount on its own."}
            )
        return attrs


class TaskSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    assignee_email = serializers.CharField(source="assignee.email", read_only=True, default=None)
    opportunity_title = serializers.CharField(
        source="opportunity.title", read_only=True, default=None
    )
    is_done = serializers.BooleanField(read_only=True)
    is_overdue = serializers.BooleanField(read_only=True)

    class Meta:
        model = Task
        fields = [
            "id",
            "title",
            "details",
            "due_on",
            "assignee_email",
            "opportunity_title",
            "done_at",
            "is_done",
            "is_overdue",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "assignee_email",
            "opportunity_title",
            "done_at",
            "is_done",
            "is_overdue",
            "created_at",
        ]


# --------------------------------------------------------------------------- #
# Meetings (PRD section 45)
# --------------------------------------------------------------------------- #


class CalendarConnectionSerializer(serializers.ModelSerializer):
    """A calendar the product can read, or admit it cannot.

    ``is_fresh`` is the field that matters: a connection that exists but has
    not synced recently cannot be used to claim somebody is free, and every
    availability surface reads it.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    user_email = serializers.CharField(source="user.email", read_only=True)
    is_usable = serializers.BooleanField(read_only=True)
    is_fresh = serializers.BooleanField(read_only=True)
    needs_app_registration = serializers.BooleanField(read_only=True)
    webhook_url = serializers.SerializerMethodField()

    class Meta:
        model = CalendarConnection
        fields = [
            "id",
            "provider",
            "status",
            "user_email",
            "calendar_name",
            "synced_at",
            "last_error",
            "is_usable",
            "is_fresh",
            "needs_app_registration",
            "webhook_url",
            "created_at",
        ]
        read_only_fields = [field for field in fields if field not in {"provider", "calendar_name"}]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_webhook_url(self, obj: CalendarConnection) -> str | None:
        """Where the provider posts bookings. Only for the ones that do."""
        from apps.meetings.models import TOKEN_PROVIDERS

        if obj.provider not in TOKEN_PROVIDERS:
            return None
        return f"/api/v1/meetings/webhooks/{obj.provider}/{obj.webhook_token}"


class BookingLinkSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    owner_email = serializers.CharField(source="owner.email", read_only=True)
    mailbox_address = serializers.CharField(
        source="mailbox.email_address", read_only=True, default=None
    )
    calendar_provider = serializers.CharField(
        source="calendar.provider", read_only=True, default=None
    )
    #: Whether the slots this link offers were checked against a diary.
    #: The single most important field here: every surface that shows
    #: availability prints a different sentence depending on it.
    checks_a_calendar = serializers.BooleanField(read_only=True)
    public_path = serializers.SerializerMethodField()

    class Meta:
        model = BookingLink
        fields = [
            "id",
            "title",
            "slug",
            "description",
            "owner_email",
            "mailbox_address",
            "calendar_provider",
            "checks_a_calendar",
            "duration_minutes",
            "buffer_minutes",
            "min_notice_hours",
            "max_days_ahead",
            "timezone_name",
            "available_days",
            "available_from",
            "available_to",
            "reminder_offsets",
            "location",
            "is_active",
            "public_path",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "owner_email",
            "mailbox_address",
            "calendar_provider",
            "checks_a_calendar",
            "public_path",
            "created_at",
        ]

    @extend_schema_field(serializers.CharField())
    def get_public_path(self, obj: BookingLink) -> str:
        return f"/book/{obj.slug}"


class MeetingSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    organizer_email = serializers.CharField(source="organizer.email", read_only=True, default=None)
    person_name = serializers.CharField(source="person.full_name", read_only=True, default=None)
    company_name = serializers.CharField(source="company.name", read_only=True, default=None)
    opportunity_id = serializers.UUIDField(
        source="opportunity.public_id", read_only=True, default=None
    )
    opportunity_title = serializers.CharField(
        source="opportunity.title", read_only=True, default=None
    )
    conversation_id = serializers.UUIDField(
        source="conversation.public_id", read_only=True, default=None
    )
    campaign_name = serializers.CharField(source="campaign.name", read_only=True, default=None)
    booking_link_title = serializers.CharField(
        source="booking_link.title", read_only=True, default=None
    )
    is_live = serializers.BooleanField(read_only=True)
    is_over = serializers.BooleanField(read_only=True)
    #: False for a meeting whose time has passed that nobody has marked.
    #: That is the honest state, and the reason `awaiting_outcome` exists.
    outcome_is_known = serializers.BooleanField(read_only=True)
    duration_minutes = serializers.IntegerField(read_only=True)
    rescheduled_to_id = serializers.UUIDField(
        source="rescheduled_to.public_id", read_only=True, default=None
    )

    class Meta:
        model = Meeting
        fields = [
            "id",
            "booking_link_title",
            "organizer_email",
            "guest_name",
            "guest_email",
            "guest_note",
            "person_name",
            "company_name",
            "opportunity_id",
            "opportunity_title",
            "conversation_id",
            "campaign_name",
            "starts_at",
            "ends_at",
            "timezone_name",
            "duration_minutes",
            "location",
            "status",
            "source",
            # Recorded when the booking was taken, because it cannot be
            # worked out later: the connection may be fresh now and was not
            # then. It is what lets a double-booking be explained.
            "calendar_was_checked",
            "outcome_set_at",
            "outcome_note",
            "outcome_is_known",
            "cancelled_at",
            "cancel_reason",
            "rescheduled_to_id",
            "is_live",
            "is_over",
            "created_at",
        ]
        read_only_fields = [field for field in fields if field not in {"location", "outcome_note"}]


class MeetingReminderSerializer(serializers.ModelSerializer):
    """One reminder owed. ``detail`` says why a blocked one was not sent."""

    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = MeetingReminder
        fields = ["id", "minutes_before", "due_at", "status", "sent_at", "detail"]
        read_only_fields = fields


# --------------------------------------------------------------------------- #
# Revenue (PRD sections 46 and 80)
# --------------------------------------------------------------------------- #


class CustomerSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    owner_email = serializers.CharField(source="owner.email", read_only=True, default=None)
    is_active = serializers.BooleanField(read_only=True)
    deals = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = [
            "id",
            "company_name",
            "status",
            "became_customer_on",
            "churned_on",
            "churn_reason",
            "owner_email",
            "notes",
            "is_active",
            "deals",
            "created_at",
        ]
        read_only_fields = [field for field in fields if field not in {"notes", "churn_reason"}]

    @extend_schema_field(serializers.IntegerField())
    def get_deals(self, obj: Customer) -> int:
        return obj.deals.count()


class DealSerializer(serializers.ModelSerializer):
    """One signed agreement.

    ``amount_minor`` is **booked**, not received. The recognised figure
    lives on the revenue events and the two are never added -- a signed
    annual contract is a commitment, not this month's takings.
    """

    id = serializers.UUIDField(source="public_id", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    customer_id = serializers.UUIDField(source="customer.public_id", read_only=True)
    opportunity_id = serializers.UUIDField(
        source="opportunity.public_id", read_only=True, default=None
    )
    opportunity_estimate_minor = serializers.IntegerField(
        source="opportunity.value_minor", read_only=True, default=None
    )
    campaign_name = serializers.CharField(
        source="opportunity.campaign.name", read_only=True, default=None
    )
    owner_email = serializers.CharField(source="owner.email", read_only=True, default=None)
    monthly_minor = serializers.IntegerField(read_only=True)
    recognised = serializers.SerializerMethodField()

    class Meta:
        model = Deal
        fields = [
            "id",
            "name",
            "kind",
            "status",
            "company_name",
            "customer_id",
            "opportunity_id",
            # Returned beside the agreed amount on purpose: an estimate and
            # an agreement are different claims, and showing both is how a
            # team learns whether their forecasting is any good.
            "opportunity_estimate_minor",
            "campaign_name",
            "amount_minor",
            "currency",
            "monthly_minor",
            "recognised",
            "signed_on",
            "starts_on",
            "ends_on",
            "term_months",
            "owner_email",
            "notes",
            "created_at",
        ]
        read_only_fields = [
            field
            for field in fields
            if field not in {"name", "status", "notes", "starts_on", "ends_on", "term_months"}
        ]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_recognised(self, obj: Deal) -> list[dict]:
        """Money actually received against this deal, per currency."""
        from collections import defaultdict

        from apps.revenue.models import RECOGNISED_KINDS

        totals: dict[str, int] = defaultdict(int)
        for event in obj.revenue.all():
            if event.kind in RECOGNISED_KINDS:
                totals[event.currency] += event.amount_minor
        return [{"currency": code, "minor": total} for code, total in sorted(totals.items())]


class RevenueEventSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)
    deal_name = serializers.CharField(source="deal.name", read_only=True)
    company_name = serializers.CharField(source="customer.company.name", read_only=True)
    is_recognised = serializers.BooleanField(read_only=True)

    class Meta:
        model = RevenueEvent
        fields = [
            "id",
            "deal_name",
            "company_name",
            "kind",
            "amount_minor",
            "currency",
            "occurred_at",
            "reference",
            "description",
            "source",
            # An invoice is a claim on somebody; cash is cash. The flag says
            # which rows a revenue figure may sum.
            "is_recognised",
            "created_at",
        ]
        read_only_fields = fields


class NeedSearchSerializer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="public_id", read_only=True)

    class Meta:
        model = NeedSearch
        fields = [
            "id",
            "kind",
            "offer",
            "place",
            "status",
            "results",
            "dropped",
            "error_message",
            "created_at",
        ]
        read_only_fields = fields


class NeedSearchRequestSerializer(serializers.Serializer):
    kind = serializers.CharField(max_length=16)
    offer = serializers.CharField(max_length=1000)
    place = serializers.CharField(max_length=120, required=False, allow_blank=True)
