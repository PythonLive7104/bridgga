"""v1 API views."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

import structlog
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import translation
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.api.v1 import serializers as s
from apps.audit.models import AuditAction, AuditLog
from apps.audit.services import record_audit
from apps.billing.models import CreditEntry, Subscription
from apps.billing.spend import website_limit
from apps.campaigns import experiments, planner, prelaunch
from apps.campaigns import pitch as pitch_service
from apps.campaigns import services as campaign_services
from apps.campaigns.models import Campaign, Enrollment, Message, Offer, Segment
from apps.common.pagination import PageNumberPagination
from apps.common.permissions import HasCapability, RequireOrganization
from apps.common.tenancy import unscoped
from apps.common.throttling import AnonBurstThrottle
from apps.common.viewsets import TenantReadOnlyViewSet, TenantScopedViewSet
from apps.companies import search, signal_engine
from apps.companies import tasks as company_tasks
from apps.companies.models import Company, LeadSignal, SavedSearch
from apps.compliance import services as compliance_services
from apps.compliance import tokens as unsubscribe_tokens
from apps.compliance.models import (
    AbuseFinding,
    RegionalPolicy,
    SuppressionEntry,
    SuppressionReason,
)
from apps.contacts.models import Person
from apps.intelligence import (
    agents,
    audit_agents,
    icp_agents,
    market_agents,
    research_agents,
    tasks,
    websites,
)
from apps.intelligence.models import (
    ICP,
    CompanyProfile,
    CountryProfile,
    MarketRecommendation,
    ProfileStatus,
    ProspectResearch,
    WebsiteAudit,
    WebsiteSnapshot,
    active_profile,
)
from apps.leads import importing, scoring
from apps.leads import needs as need_service
from apps.leads import services as lead_services
from apps.leads import tasks as tasks_leads
from apps.leads.discovery import service as discovery_service
from apps.leads.models import DiscoveryRun, ImportJob, NeedSearch, ScoringProfile
from apps.leads.scoring_models import default_weights
from apps.meetings import services as meetings_services
from apps.meetings.models import (
    BookingLink,
    CalendarConnection,
    Meeting,
    MeetingStatus,
)
from apps.messaging import dns_checks
from apps.messaging import oauth as mail_oauth
from apps.messaging import services as messaging_services
from apps.messaging.models import Conversation, MailboxConnection
from apps.messaging.providers.base import MailboxError
from apps.organizations import onboarding as onboarding_state
from apps.organizations import services
from apps.organizations.models import Invitation, Membership, Organization, Workspace
from apps.organizations.roles import Capability, capabilities_for
from apps.pipeline.models import Opportunity, Pipeline, Stage, Task
from apps.revenue.models import Customer, Deal

logger = structlog.get_logger(__name__)


class MeView(APIView):
    """Identity and organization context for the authenticated user.

    The SPA calls this once on boot: it supplies the workspace switcher, and
    the capability list that drives which navigation items render.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses=s.MeSerializer)
    def get(self, request: Request) -> Response:
        from apps.common.tenant_resolution import resolve_tenant

        # Tolerates having no tenant: a user who has just signed up, or one
        # who belongs to several organizations and has not picked one, still
        # needs this response to render the organization chooser.
        membership = resolve_tenant(request)
        memberships = (
            Membership.all_objects.filter(user=request.user, is_active=True)
            .select_related("organization")
            .order_by("organization__name")
        )
        payload = {
            "user": request.user,
            "memberships": memberships,
            "active_organization": getattr(request, "organization", None),
            "active_role": membership.role if membership else None,
            "active_capabilities": sorted(capabilities_for(membership.role)) if membership else [],
        }
        return Response(s.MeSerializer(payload).data)

    @extend_schema(request=s.UserSerializer, responses=s.UserSerializer)
    def patch(self, request: Request) -> Response:
        serializer = s.UserSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class OrganizationViewSet(viewsets.ModelViewSet):
    """Organizations the caller belongs to.

    Not a ``TenantScopedViewSet``: the organization *is* the tenant, so the
    scope here is the caller's set of memberships rather than one active
    organization.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = s.OrganizationSerializer
    lookup_field = "public_id"
    lookup_url_kwarg = "public_id"
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self) -> Any:
        user = self.request.user
        if not user.is_authenticated:
            return Organization.objects.none()
        with unscoped():
            return Organization.objects.filter(
                organizations_membership_set__user=user,
                organizations_membership_set__is_active=True,
            ).distinct()

    def get_serializer_class(self) -> Any:
        if self.action == "create":
            return s.OrganizationCreateSerializer
        return s.OrganizationSerializer

    @extend_schema(
        request=s.OrganizationCreateSerializer, responses={201: s.OrganizationSerializer}
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = s.OrganizationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            organization = services.create_organization(
                name=data["name"],
                owner=request.user,
                country=data.get("country", ""),
                default_currency=data.get("default_currency") or "USD",
                timezone_name=data.get("timezone") or "UTC",
                website=data.get("website", ""),
                request=request,
            )
        except services.OrganizationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(s.OrganizationSerializer(organization).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer: Any) -> None:
        membership = self._require_membership(serializer.instance)
        if not membership.has_capability(Capability.ORG_MANAGE):
            self.permission_denied(self.request, message="Your role cannot edit this organization.")
        organization = serializer.save()
        record_audit(
            organization=organization,
            action=AuditAction.ORGANIZATION_UPDATED,
            actor=self.request.user,
            target=organization,
            metadata={"fields": sorted(serializer.validated_data.keys())},
            request=self.request,
        )

    def perform_destroy(self, instance: Organization) -> None:
        membership = self._require_membership(instance)
        if not membership.has_capability(Capability.ORG_DELETE):
            self.permission_denied(
                self.request, message="Only the organization owner can delete it."
            )
        # Soft stop rather than a cascade: deletion is a Phase 4 flow with a
        # grace period and integration revocation (PRD section 121).
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        record_audit(
            organization=instance,
            action=AuditAction.ORGANIZATION_DELETED,
            actor=self.request.user,
            target=instance,
            request=self.request,
        )

    def _require_membership(self, organization: Organization) -> Membership:
        membership = organization.membership_for(self.request.user)
        if membership is None:
            self.permission_denied(
                self.request, message="You are not a member of this organization."
            )
        return membership


class WorkspaceViewSet(TenantScopedViewSet):
    queryset = Workspace.objects.all()
    serializer_class = s.WorkspaceSerializer
    required_capability = Capability.WORKSPACE_VIEW
    write_capability = Capability.WORKSPACE_MANAGE
    search_fields = ["name"]
    ordering_fields = ["name", "created_at"]

    def perform_create(self, serializer: Any) -> None:
        workspace = serializer.save(organization=self.request.organization)
        record_audit(
            organization=self.request.organization,
            action=AuditAction.WORKSPACE_CREATED,
            actor=self.request.user,
            target=workspace,
            request=self.request,
        )

    def perform_destroy(self, instance: Workspace) -> None:
        if instance.is_default:
            raise ValidationError(
                {
                    "detail": (
                        "The default workspace cannot be deleted. Make another one default first."
                    )
                }
            )
        record_audit(
            organization=self.request.organization,
            action=AuditAction.WORKSPACE_DELETED,
            actor=self.request.user,
            target=instance,
            target_label=instance.name,
            request=self.request,
        )
        instance.delete()


class MembershipViewSet(
    TenantScopedViewSet,
):
    """Members of the active organization."""

    queryset = Membership.objects.all()
    serializer_class = s.MembershipSerializer
    required_capability = Capability.MEMBER_VIEW
    write_capability = Capability.MEMBER_MANAGE
    http_method_names = ["get", "patch", "delete", "head", "options"]
    search_fields = ["user__email", "user__first_name", "user__last_name"]

    def get_base_queryset(self) -> Any:
        return Membership.all_objects.select_related("user", "organization")

    @extend_schema(request=s.MembershipRoleSerializer, responses=s.MembershipSerializer)
    def partial_update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        target = self.get_object()
        serializer = s.MembershipRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = services.change_member_role(
                actor_membership=request.membership,
                target_membership=target,
                new_role=serializer.validated_data["role"],
                request=request,
            )
        except services.OrganizationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(s.MembershipSerializer(updated).data)

    def perform_destroy(self, instance: Membership) -> None:
        try:
            services.remove_member(
                actor_membership=self.request.membership,
                target_membership=instance,
                request=self.request,
            )
        except services.OrganizationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc


class InvitationViewSet(TenantScopedViewSet):
    queryset = Invitation.objects.all()
    serializer_class = s.InvitationSerializer
    required_capability = Capability.MEMBER_VIEW
    write_capability = Capability.MEMBER_INVITE
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_base_queryset(self) -> Any:
        return Invitation.all_objects.select_related("invited_by", "organization")

    @extend_schema(
        request=s.InvitationCreateSerializer,
        responses={201: OpenApiResponse(response=s.InvitationSerializer)},
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = s.InvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            invitation, raw_token = services.invite_member(
                organization=request.organization,
                inviter_membership=request.membership,
                email=serializer.validated_data["email"],
                role=serializer.validated_data["role"],
                request=request,
            )
        except services.OrganizationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        payload = s.InvitationSerializer(invitation).data
        # The raw token is returned exactly once, on creation, so the caller
        # can deliver it. It is not retrievable afterwards.
        payload["token"] = raw_token
        payload["accept_url"] = self._accept_url(raw_token)
        return Response(payload, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance: Invitation) -> None:
        from django.utils import timezone

        instance.revoked_at = timezone.now()
        instance.save(update_fields=["revoked_at", "updated_at"])

    @staticmethod
    def _accept_url(raw_token: str) -> str:
        from django.conf import settings

        return f"{settings.FRONTEND_URL}/auth/accept-invitation?token={raw_token}"


class InvitationAcceptView(APIView):
    """Redeem an invitation. Requires authentication but no active organization."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=s.InvitationAcceptSerializer, responses={200: s.MembershipSummarySerializer}
    )
    @transaction.atomic
    def post(self, request: Request) -> Response:
        serializer = s.InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            membership = services.accept_invitation(
                raw_token=serializer.validated_data["token"],
                user=request.user,
                request=request,
            )
        except services.OrganizationError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(s.MembershipSummarySerializer(membership).data)


class AuditLogViewSet(TenantReadOnlyViewSet):
    queryset = AuditLog.objects.all()
    serializer_class = s.AuditLogSerializer
    required_capability = Capability.AUDIT_VIEW
    filterset_fields = ["action", "actor_email"]
    search_fields = ["target_label", "actor_email"]


class OnboardingView(APIView):
    """Where this customer has got to (PRD section 25).

    Read-only and derived: it reads the records rather than a stored counter,
    so the answer cannot be stale and the wizard self-heals if somebody
    deletes the thing a step was about. See
    ``apps.organizations.onboarding``.

    ``POST`` records that the customer has been through the path, which is
    the one part that is a decision rather than a derivation.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ORG_VIEW
    write_capability = Capability.ORG_MANAGE

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        return Response(onboarding_state.onboarding_state(request.organization).as_dict())

    @extend_schema(request=None, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        """Finish onboarding, whether or not every step was completed.

        Deliberately not gated on all five being done. Somebody who does not
        want market recommendations should be able to leave and use the
        product; a wizard that will not let go is a wizard people learn to
        dread.
        """
        organization = onboarding_state.mark_complete(request.organization)
        return Response(onboarding_state.onboarding_state(organization).as_dict())


class MailboxViewSet(TenantScopedViewSet):
    """Connected mailboxes (PRD section 39).

    The credential is write-only in both directions: it is accepted on create
    and update, and never appears in a response. There is no "show password"
    and no round-trip edit form, because the only reason to read one back out
    of the database is to put it somewhere less safe.

    Creating a mailbox does not connect it. ``verify`` does, by opening a real
    connection and authenticating -- a mailbox marked connected because a form
    validated is a mailbox that fails at launch.
    """

    queryset = MailboxConnection.objects.all()
    serializer_class = s.MailboxSerializer
    required_capability = Capability.CAMPAIGN_VIEW
    write_capability = Capability.INTEGRATION_MANAGE
    search_fields = ["email_address", "display_name"]

    def perform_create(self, serializer: Any) -> None:
        mailbox = serializer.save(organization=self.request.organization)
        messaging_services.apply_provider_defaults(mailbox)
        mailbox.save()

        record_audit(
            organization=self.request.organization,
            action=AuditAction.INTEGRATION_CREATED,
            actor=self.request.user,
            target=mailbox,
            metadata={"provider": mailbox.provider, "address": mailbox.email_address},
            request=self.request,
        )

    @extend_schema(request=None, responses={200: s.MailboxSerializer})
    @action(detail=True, methods=["post"], url_path="verify")
    def verify(self, request: Request, **kwargs: Any) -> Response:
        """Open a real connection and authenticate.

        Runs inline rather than queued: it takes a second or two and the
        person who just pasted a credential is waiting to find out whether
        they got it right.
        """
        mailbox = messaging_services.verify_mailbox(mailbox=self.get_object())
        return Response(s.MailboxSerializer(mailbox).data)

    @extend_schema(request=None, responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def reputation(self, request: Request, **kwargs: Any) -> Response:
        """Delivery health, from real provider events (PRD section 39).

        Silent below fifty sent: one bounce in three is not a 33% bounce
        rate, and a warning on that noise is one somebody learns to ignore.
        """
        from apps.messaging import events as event_services

        return Response(event_services.reputation(self.get_object()))

    @extend_schema(request=None, responses={200: s.MailboxSerializer})
    @action(detail=True, methods=["post"], url_path="check-domain")
    def check_domain(self, request: Request, **kwargs: Any) -> Response:
        """Re-read the domain's SPF, DKIM and DMARC records."""
        mailbox = messaging_services.refresh_domain_report(mailbox=self.get_object())
        return Response(s.MailboxSerializer(mailbox).data)


class AgentOverviewView(APIView):
    """What the AI sales agent is doing and what it may do (PRD section 41).

    One read-only page of facts. The modes are not a setting stored anywhere:
    Manual and Copilot are what the inbox already does (a summary, a next step
    and a draft a person reads, edits and sends themselves), and Autopilot is
    reported as unavailable because section 41 gates it on six things and this
    says which of them exist. A switch that turned Autopilot "on" without
    them would be a promise the backend cannot keep.

    Nothing here costs money and nothing here sends.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.CONVERSATION_VIEW

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        from django.db.models import Count, Q

        from apps.messaging.conversation_models import (
            OPEN_STATES,
            Conversation,
            ConversationState,
        )

        organization = request.organization
        rows = Conversation.objects.filter(organization=organization)
        waiting = Q(state=ConversationState.NEEDS_RESPONSE)
        counts = rows.aggregate(
            open_threads=Count("id", filter=Q(state__in=OPEN_STATES)),
            needs_response=Count("id", filter=waiting),
            briefed=Count("id", filter=waiting & ~Q(ai_briefed_at=None)),
            drafts_ready=Count("id", filter=waiting & ~Q(ai_draft_reply="")),
            drafts_refused=Count("id", filter=waiting & ~Q(ai_draft_rejected="")),
            classified=Count("id", filter=~Q(latest_category="")),
        )

        queue = (
            rows.filter(waiting)
            .select_related("person", "company")
            .order_by("-last_inbound_at")[:15]
        )

        return Response(
            {
                "mode": "copilot",
                "autopilot_available": False,
                "counts": counts,
                "queue": [
                    {
                        "id": str(c.public_id),
                        "person_name": c.person.full_name,
                        "company_name": c.company.name if c.company_id else "",
                        "subject": c.subject,
                        "latest_category": c.latest_category,
                        "what_they_want": c.ai_what_they_want,
                        "next_action": c.ai_next_action,
                        "has_draft": bool(c.ai_draft_reply),
                        "draft_refused": bool(c.ai_draft_rejected),
                        "briefed": bool(c.ai_briefed_at),
                        "last_inbound_at": c.last_inbound_at,
                    }
                    for c in queue
                ],
                "autopilot_requirements": AUTOPILOT_REQUIREMENTS,
            }
        )


#: Section 41's six conditions for Autopilot, with what exists today. Written
#: out by hand and kept honest by a test: flipping one to built has to be a
#: deliberate edit, not a side effect of something nearby changing.
AUTOPILOT_REQUIREMENTS: list[dict[str, str]] = [
    {
        "key": "knowledge_base",
        "label": "Approved knowledge base",
        "status": "not_built",
        "detail": (
            "The agent has no approved set of facts about your product to answer from. "
            "Today it may only restate what is already in the thread or your company profile."
        ),
    },
    {
        "key": "communication_policy",
        "label": "Communication policy",
        "status": "not_built",
        "detail": "There is nowhere yet to set tone, length or who the agent may write to.",
    },
    {
        "key": "prohibited_topics",
        "label": "Prohibited topics",
        "status": "not_built",
        "detail": (
            "Drafts are already refused if they quote a price, offer a time, claim an "
            "attachment or promise a discount. Those rules are fixed, not yours to edit."
        ),
    },
    {
        "key": "escalation_rules",
        "label": "Escalation rules",
        "status": "not_built",
        "detail": "You cannot yet say which replies must always go to a person.",
    },
    {
        "key": "rate_limits",
        "label": "Rate limits on replies",
        "status": "not_built",
        "detail": (
            "Cold-email sending has daily limits. Replies written by the agent have none yet."
        ),
    },
    {
        "key": "audit_log",
        "label": "Audit log of agent actions",
        "status": "not_built",
        "detail": "Account changes are logged. What the agent reads and writes is not yet.",
    },
]


class FreelancerPitchView(APIView):
    """Draft a reply to a job post, from the freelancer's own details.

    A POST that spends money, so it needs the right to run campaigns. Nothing
    is stored and nothing is sent: the draft is returned to be read, changed
    and sent by the freelancer themselves.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.CAMPAIGN_MANAGE

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        result = pitch_service.draft_pitch(
            organization=request.organization, post=str(request.data.get("post", ""))
        )
        if result.pitch is None:
            raise ValidationError({"post": result.problems or ["No pitch could be written."]})
        return Response({"pitch": result.pitch.model_dump(mode="json"), "refused": result.refused})


class PublicPlansView(APIView):
    """The plans a visitor can choose between, for the pricing page (PRD section 68).

    Open, and read from the same rows billing charges from, so the price on
    the public page cannot drift from the price on the invoice. Returns only
    what a buyer is shown: not the AI budget, which is an internal control,
    and not the credit count, which buys nothing yet.
    """

    permission_classes = [AllowAny]
    authentication_classes: list[Any] = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        from apps.billing.models import Plan

        plans = Plan.objects.filter(is_public=True).order_by("sort_order", "monthly_price_minor")
        return Response(
            {
                "plans": [
                    {
                        "tier": plan.tier,
                        "name": plan.name,
                        "description": plan.description,
                        "monthly_price_minor": plan.monthly_price_minor,
                        "currency": plan.currency,
                        "max_seats": plan.max_seats,
                        "max_workspaces": plan.max_workspaces,
                        "max_websites": plan.max_websites,
                        "max_prospects_per_month": plan.max_prospects_per_month,
                        "need_searches_per_month": settings.NEED_SEARCH_MONTHLY_LIMITS.get(
                            plan.tier, 0
                        ),
                    }
                    for plan in plans
                ]
            }
        )


class MailboxOAuthStartView(APIView):
    """Begin connecting a Gmail or Microsoft 365 mailbox (PRD section 39).

    Returns the provider's sign-in URL for the SPA to send the browser to. The
    state in it carries the organization and the person, signed and single
    use, because the callback arrives from the provider with no session.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.INTEGRATION_MANAGE

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        purpose = request.query_params.get("purpose", mail_oauth.MAIL)
        if purpose not in mail_oauth.PURPOSES:
            raise ValidationError({"purpose": ["Choose mail or calendar."]})
        return Response(mail_oauth.availability(purpose))

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        provider = str(request.data.get("provider", ""))
        purpose = str(request.data.get("purpose", mail_oauth.MAIL))
        allowed = (
            {"google", "microsoft"} if purpose == mail_oauth.CALENDAR else {"gmail", "microsoft"}
        )
        if purpose not in mail_oauth.PURPOSES or provider not in allowed:
            raise ValidationError({"provider": [f"Choose one of: {', '.join(sorted(allowed))}."]})
        try:
            url = mail_oauth.start(
                provider=provider,
                organization_id=str(request.organization.public_id),
                user_id=str(request.user.public_id),
                purpose=purpose,
            )
        except MailboxError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc
        return Response({"url": url})


class MailboxOAuthCallbackView(APIView):
    """Where Google or Microsoft sends the browser back (PRD section 39).

    Open, by necessity: it is reached by a redirect with no session. The
    signed, single-use ``state`` is what authorises it, and it can only attach
    a mailbox to the organization that started the flow. Always ends in a
    redirect to the SPA, never a JSON body, because a person is looking at it.
    """

    authentication_classes: list = []
    permission_classes: list = []

    @extend_schema(exclude=True)
    def get(self, request: Request) -> Any:
        from django.http import HttpResponseRedirect

        landing = "integrations"

        def back(outcome: str, message: str = "") -> Any:
            query = urlencode({"oauth": outcome, "message": message[:200]})
            return HttpResponseRedirect(f"{settings.FRONTEND_URL}/{landing}?{query}")

        if request.query_params.get("error"):
            return back("error", "The provider did not grant access.")
        code = request.query_params.get("code", "")
        if not code:
            return back("error", "The provider sent no authorisation code.")
        try:
            state = mail_oauth.read_state(request.query_params.get("state", ""))
            organization = Organization.objects.get(public_id=state.organization_id)
            user = get_user_model().objects.filter(public_id=state.user_id).first()
            grant = mail_oauth.exchange_code(
                provider=state.provider, code=code, purpose=state.purpose
            )
            if state.purpose == mail_oauth.CALENDAR:
                landing = "meetings"
                connection = meetings_services.connect_calendar_oauth(
                    organization=organization, user=user, provider=state.provider, grant=grant
                )
                target, label, ok = (
                    connection,
                    connection.calendar_name,
                    connection.status == "connected",
                )
                failure = connection.last_error or "The calendar could not be read."
            else:
                mailbox = messaging_services.connect_oauth(
                    organization=organization, provider=state.provider, grant=grant
                )
                target, label, ok = mailbox, mailbox.email_address, mailbox.status == "connected"
                failure = mailbox.last_error or "The mailbox could not be verified."
        except (MailboxError, Organization.DoesNotExist) as exc:
            return back(
                "error", str(exc) if isinstance(exc, MailboxError) else "Unknown workspace."
            )

        record_audit(
            organization=organization,
            action=AuditAction.INTEGRATION_CREATED,
            actor=user,
            target=target,
            metadata={"provider": state.provider, "address": label, "oauth": True},
            request=request,
        )
        return back("connected", label) if ok else back("error", failure)


class DomainCheckView(APIView):
    """Check any domain's email authentication (PRD section 39).

    Separate from the mailbox so it can be used before one exists -- somebody
    deciding whether to connect a domain should be able to see what it
    publishes first. It reads public DNS and nothing else, so it needs no
    mailbox and holds no credential.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.CAMPAIGN_VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("domain", str, required=True),
            OpenApiParameter("provider", str, required=False),
        ],
        responses={200: {"type": "object"}},
    )
    def get(self, request: Request) -> Response:
        domain = (request.query_params.get("domain") or "").strip()
        if not domain:
            raise ValidationError({"domain": ["Give a domain to check."]})

        report = dns_checks.check_domain(
            domain, provider=(request.query_params.get("provider") or "").strip().lower()
        )
        return Response(report.as_dict())


class UnsubscribeView(APIView):
    """The opt-out (PRD sections 62 and 63).

    **Open, by necessity.** It is reached from an email client by somebody who
    may not have an account and certainly is not signed in. The signed token
    is the whole of the authorisation, and it names only the address that
    already received the message.

    ``GET`` describes who is about to be unsubscribed so the page can confirm
    it. ``POST`` does it, and does it on the first call: RFC 8058's one-click
    header posts here directly with no confirmation step, which is what
    mailbox providers test and what makes the Gmail unsubscribe button work.

    Both are deliberately quiet about failure. An invalid token gets the same
    answer as a valid one on POST, because a public endpoint that says "no
    such recipient" is an address-checking oracle.
    """

    # No authentication classes, which also means no CSRF enforcement, and
    # that is required rather than overlooked: RFC 8058's one-click POST comes
    # from a mailbox provider's servers and carries no cookie and no token.
    # The exposure is bounded by what the endpoint can do -- somebody holding
    # a signed token can stop mail reaching the address in it, and nothing
    # else. That is the safe direction for this particular verb.
    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(responses={200: {"type": "object"}}, auth=[])
    def get(self, request: Request, token: str) -> Response:
        payload = unsubscribe_tokens.read_token(token)
        if payload is None:
            return Response({"valid": False}, status=status.HTTP_404_NOT_FOUND)

        organization = self._organization(payload)
        address = payload["address"]
        local, _, domain = address.partition("@")
        already = False
        if organization is not None:
            from apps.compliance.guard import is_suppressed

            already = is_suppressed(organization=organization, address=address)

        return Response(
            {
                "valid": True,
                # Masked: whoever holds this link may not be the person it was
                # sent to, and the page only has to confirm the right address.
                "address": f"{local[:1]}***@{domain}" if domain else "",
                "organization": organization.name if organization else "",
                "already_unsubscribed": already,
            }
        )

    @extend_schema(request=s.UnsubscribeSerializer, responses={200: {"type": "object"}}, auth=[])
    def post(self, request: Request, token: str) -> Response:
        payload = unsubscribe_tokens.read_token(token)
        if payload is None:
            # Same shape as success. A different answer here would let anybody
            # test addresses against the signing key.
            return Response({"unsubscribed": True})

        organization = self._organization(payload)
        if organization is None:
            return Response({"unsubscribed": True})

        serializer = s.UnsubscribeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=True)

        compliance_services.suppress(
            organization=organization,
            address=payload["address"],
            reason=SuppressionReason.UNSUBSCRIBED,
            source="unsubscribe_link",
            notes=serializer.validated_data.get("reason", "")[:255],
            evidence={key: payload[key] for key in ("message", "campaign") if payload.get(key)},
        )
        return Response({"unsubscribed": True, "organization": organization.name})

    @staticmethod
    def _organization(payload: dict) -> Any:
        from apps.organizations.models import Organization

        with unscoped():
            return Organization.objects.filter(public_id=payload["organization"]).first()


class SuppressionViewSet(TenantScopedViewSet):
    """The customer's own suppression list (PRD section 63).

    Readable by anyone who can see prospects -- a rep about to write to
    somebody should be able to find out why they cannot -- and writable only
    with the compliance capability.

    Entries recording a person's own decision cannot be deleted. See
    ``SuppressionEntry.is_removable``: a button that removes an unsubscribe
    has exactly one use.
    """

    queryset = SuppressionEntry.objects.all()
    serializer_class = s.SuppressionEntrySerializer
    required_capability = Capability.PROSPECT_VIEW
    write_capability = Capability.COMPLIANCE_MANAGE
    search_fields = ["value", "notes"]

    def get_base_queryset(self) -> Any:
        return SuppressionEntry.all_objects.select_related("created_by")

    @extend_schema(
        request=s.SuppressionCreateSerializer, responses={201: s.SuppressionEntrySerializer}
    )
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = s.SuppressionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        entry = compliance_services.suppress(
            organization=request.organization,
            address=serializer.validated_data["address"],
            reason=serializer.validated_data["reason"],
            scope=serializer.validated_data["scope"],
            source="api",
            created_by=request.user,
            notes=serializer.validated_data.get("notes", ""),
        )
        record_audit(
            organization=request.organization,
            action=AuditAction.SUPPRESSION_ADDED,
            actor=request.user,
            target=entry,
            metadata={"reason": entry.reason, "scope": entry.scope},
            request=request,
        )
        return Response(s.SuppressionEntrySerializer(entry).data, status=status.HTTP_201_CREATED)

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        entry = self.get_object()
        if not compliance_services.unsuppress(entry=entry, actor=request.user):
            raise ValidationError(
                {
                    "detail": [
                        "This entry records the person's own decision and cannot be "
                        "removed. Only a manual or imported entry can."
                    ]
                }
            )
        record_audit(
            organization=request.organization,
            action=AuditAction.SUPPRESSION_REMOVED,
            actor=request.user,
            metadata={"reason": entry.reason},
            request=request,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=s.SuppressionImportSerializer, responses={200: {"type": "object"}})
    @action(detail=False, methods=["post"], url_path="import")
    def bulk_import(self, request: Request) -> Response:
        """Bring an existing list across. The first thing a switcher needs."""
        serializer = s.SuppressionImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = compliance_services.import_suppressions(
            organization=request.organization,
            addresses=serializer.validated_data["addresses"],
            created_by=request.user,
        )
        record_audit(
            organization=request.organization,
            action=AuditAction.SUPPRESSION_ADDED,
            actor=request.user,
            metadata=result,
            request=request,
        )
        return Response(result)

    @extend_schema(request=s.SuppressionCreateSerializer, responses={200: {"type": "object"}})
    @action(detail=False, methods=["post"], url_path="erase")
    def erase(self, request: Request) -> Response:
        """Honour an erasure request (PRD sections 62, 63, 120).

        Suppresses first, then redacts. The order matters: the reverse leaves
        a window in which the person is deleted and therefore unrecognised,
        which is the one outcome section 63 is written to prevent.
        """
        serializer = s.SuppressionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = compliance_services.erase(
            organization=request.organization,
            address=serializer.validated_data["address"],
            actor=request.user,
        )
        record_audit(
            organization=request.organization,
            action=AuditAction.DATA_ERASED,
            actor=request.user,
            metadata=result,
            request=request,
        )
        return Response(result)


class RegionalPolicyViewSet(viewsets.ReadOnlyModelViewSet):
    """What each market requires (PRD section 62).

    Platform reference data, like the country profiles: the rules of Nigeria
    are the same for every customer.
    """

    queryset = RegionalPolicy.objects.all()
    serializer_class = s.RegionalPolicySerializer
    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ORG_VIEW
    lookup_field = "code"
    lookup_url_kwarg = "code"


class WebsiteAuditView(APIView):
    """The website sales audit (PRD sections 49 and 17).

    **Open to anybody.** Section 17 makes this a free acquisition tool, so it
    has to work for a stranger with no account: that is the whole point of
    the feature, not an oversight in the permissions.

    What stands in for authentication:

    * the SSRF-hardened fetcher, which is what makes "we will fetch any URL
      you give us" safe to offer at all (section 109);
    * an IP-keyed throttle, since there is no organization to key on;
    * a cache window, so the same URL is not crawled and billed repeatedly;
    * a ledger entry against a members-only-in-name "public tools"
      organization, so what the free tool costs is a query rather than a
      surprise on an invoice.

    A signed-in caller gets the audit attributed to their workspace, which is
    what makes the same endpoint serve the in-product feature.
    """

    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(
        request=s.WebsiteAuditRequestSerializer,
        responses={200: s.WebsiteAuditSerializer},
        auth=[],
    )
    def post(self, request: Request) -> Response:
        serializer = s.WebsiteAuditRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = request.user if getattr(request.user, "is_authenticated", False) else None
        organization = getattr(request, "organization", None)

        audit = audit_agents.run_website_audit(
            url=serializer.validated_data["url"],
            organization=organization,
            requested_by=user,
            email=serializer.validated_data.get("email", ""),
        )
        # 200 even for a failed audit: "that site refused the connection" is
        # an answer to the question asked, not a client error on this API.
        return Response(s.WebsiteAuditSerializer(audit).data)


class WebsiteAuditDetailView(APIView):
    """One audit by its public id, which is also its share token.

    Readable by anyone holding the link. That is the access rule the free
    tool needs -- a result somebody can send to a colleague -- and the id is
    an unguessable UUID, so having the link is the whole of the permission.
    """

    authentication_classes: list = []
    permission_classes: list = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(responses={200: s.WebsiteAuditSerializer}, auth=[])
    def get(self, request: Request, public_id: str) -> Response:
        from django.shortcuts import get_object_or_404

        audit = get_object_or_404(WebsiteAudit, public_id=public_id)
        return Response(s.WebsiteAuditSerializer(audit).data)


class ScoringProfileView(APIView):
    """The section 32 weighting for this organization.

    A singleton: one weighting per organization, so it sits on its own path
    rather than under a collection id. Section 32 requires the weights to be
    configurable, and this is where.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.PROSPECT_VIEW
    write_capability = Capability.PROSPECT_MANAGE

    def get_profile(self, request: Request) -> ScoringProfile:
        with unscoped():
            profile, _ = ScoringProfile.all_objects.get_or_create(
                organization=request.organization,
                defaults={"weights": default_weights()},
            )
        return profile

    @extend_schema(responses={200: s.ScoringProfileSerializer})
    def get(self, request: Request) -> Response:
        return Response(s.ScoringProfileSerializer(self.get_profile(request)).data)

    @extend_schema(request=s.ScoringProfileSerializer, responses={200: s.ScoringProfileSerializer})
    def patch(self, request: Request) -> Response:
        profile = self.get_profile(request)
        serializer = s.ScoringProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by=request.user)

        record_audit(
            organization=request.organization,
            action=AuditAction.SCORING_WEIGHTS_CHANGED,
            actor=request.user,
            target=profile,
            metadata={"weights": profile.resolved_weights()},
            request=request,
        )

        # Every stored score was computed under the old weighting, so leaving
        # them would mean a list sorted by one set of rules and explained by
        # another.
        tasks_leads.score_organization_leads.delay(request.organization.pk)
        return Response(serializer.data)

    @extend_schema(request=None, responses={200: s.ScoringProfileSerializer})
    def delete(self, request: Request) -> Response:
        """Restore section 32's initial weighting."""
        profile = self.get_profile(request)
        profile.weights = default_weights()
        profile.updated_by = request.user
        profile.save(update_fields=["weights", "updated_by", "updated_at"])

        record_audit(
            organization=request.organization,
            action=AuditAction.SCORING_WEIGHTS_CHANGED,
            actor=request.user,
            target=profile,
            metadata={"reset": True},
            request=request,
        )
        tasks_leads.score_organization_leads.delay(request.organization.pk)
        return Response(s.ScoringProfileSerializer(profile).data)


class SubscriptionView(APIView):
    """The active organization's current subscription."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_VIEW

    @extend_schema(responses={200: s.SubscriptionSerializer})
    def get(self, request: Request) -> Response:
        subscription = (
            Subscription.objects.filter(organization=request.organization)
            .exclude(status="canceled")
            .select_related("plan")
            .first()
        )
        if subscription is None:
            return Response({"detail": "No active subscription."}, status=status.HTTP_404_NOT_FOUND)
        return Response(s.SubscriptionSerializer(subscription).data)


class CreditBalanceView(APIView):
    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_VIEW

    @extend_schema(responses={200: s.CreditBalanceSerializer})
    def get(self, request: Request) -> Response:
        balance = CreditEntry.balance_for(request.organization)
        return Response({"balance": balance})


class CreditLedgerViewSet(TenantReadOnlyViewSet):
    queryset = CreditEntry.objects.all()
    serializer_class = s.CreditEntrySerializer
    required_capability = Capability.BILLING_VIEW
    filterset_fields = ["reason", "feature"]


class CompanyProfileView(APIView):
    """The organization's own company profile (PRD section 26).

    A singleton rather than a collection: an organization has exactly one
    understanding of itself, so there is nothing to list and no id to address
    it by. ``GET`` creates the empty record on first call so the onboarding UI
    has something to render and bind a form to.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.COMPANY_PROFILE_VIEW
    write_capability = Capability.COMPANY_PROFILE_MANAGE

    @extend_schema(responses={200: s.CompanyProfileSerializer})
    def get(self, request: Request) -> Response:
        profile = agents.get_or_create_profile(organization=request.organization)
        return Response(s.CompanyProfileSerializer(profile).data)

    @extend_schema(request=s.CompanyProfileSerializer, responses={200: s.CompanyProfileSerializer})
    def patch(self, request: Request) -> Response:
        """Edit the profile. Every AI-written field is editable (PRD section 26)."""
        profile = agents.get_or_create_profile(organization=request.organization)
        serializer = s.CompanyProfileSerializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        data = dict(serializer.validated_data)
        website = data.pop("website", None)
        about_seller = {k: data.pop(k) for k in CompanyProfile.SELLER_FIELDS if k in data}
        changed = agents.apply_edits(profile=profile, data=data)

        seller_changed = [k for k, v in about_seller.items() if getattr(profile, k) != v]
        if seller_changed:
            for key, value in about_seller.items():
                setattr(profile, key, value)
            profile.save(update_fields=[*about_seller, "updated_at"])
            changed = [*changed, *seller_changed]

        if website is not None and website != profile.website:
            profile.website = website
            profile.save(update_fields=["website", "updated_at"])

        if changed:
            record_audit(
                organization=request.organization,
                action=AuditAction.COMPANY_PROFILE_UPDATED,
                actor=request.user,
                target=profile,
                # The field names, not the values: an audit log is read by
                # people who may not be entitled to the contents.
                metadata={"fields": changed},
                request=request,
            )

        profile.refresh_from_db()
        return Response(s.CompanyProfileSerializer(profile).data)


class WebsiteSerializerView(APIView):
    """Shared shape for the website endpoints."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.COMPANY_PROFILE_VIEW
    write_capability = Capability.COMPANY_PROFILE_MANAGE

    @staticmethod
    def row(profile: CompanyProfile) -> dict[str, Any]:
        return {
            "id": str(profile.public_id),
            "website": profile.website,
            "company_name": profile.company_name,
            "status": profile.status,
            "is_active": profile.is_active,
        }


class WebsiteListView(WebsiteSerializerView):
    """The workspace's websites, and adding another (PRD section 26)."""

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        agents.get_or_create_profile(organization=request.organization)
        rows = websites.list_websites(organization=request.organization)
        limit, plan_name = website_limit(organization=request.organization)
        return Response({"results": [self.row(p) for p in rows], "limit": limit, "plan": plan_name})

    @extend_schema(request=OpenApiTypes.OBJECT, responses={201: {"type": "object"}})
    def post(self, request: Request) -> Response:
        """Add a website and switch to it."""
        try:
            profile = websites.add_website(
                organization=request.organization, url=str(request.data.get("website", ""))
            )
        except websites.WebsiteError as error:
            raise ValidationError({"website": [str(error)]}) from error
        record_audit(
            organization=request.organization,
            action=AuditAction.COMPANY_PROFILE_UPDATED,
            actor=request.user,
            target=profile,
            metadata={"added_website": profile.website},
            request=request,
        )
        return Response(self.row(profile), status=status.HTTP_201_CREATED)


class WebsiteDetailView(WebsiteSerializerView):
    def _profile(self, request: Request, website_id: str) -> CompanyProfile:
        profile = CompanyProfile.objects.filter(
            organization=request.organization, public_id=website_id
        ).first()
        if profile is None:
            raise NotFound("No such website.")
        return profile

    @extend_schema(
        operation_id="intelligence_websites_activate",
        request=None,
        responses={200: {"type": "object"}},
    )
    def post(self, request: Request, website_id: str) -> Response:
        """Switch to this website."""
        profile = websites.activate(profile=self._profile(request, website_id))
        return Response(self.row(profile))

    @extend_schema(request=None, responses={204: None})
    def delete(self, request: Request, website_id: str) -> Response:
        profile = self._profile(request, website_id)
        try:
            websites.remove(profile=profile)
        except websites.WebsiteError as error:
            raise ValidationError({"detail": [str(error)]}) from error
        return Response(status=status.HTTP_204_NO_CONTENT)


class CompanyProfileAnalyzeView(APIView):
    """Run the company-understanding agent against the organization's website."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.COMPANY_PROFILE_MANAGE

    @extend_schema(
        request=s.CompanyProfileAnalyzeSerializer,
        responses={202: s.CompanyProfileSerializer},
    )
    def post(self, request: Request) -> Response:
        serializer = s.CompanyProfileAnalyzeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        website = serializer.validated_data.get("website", "")

        profile = agents.get_or_create_profile(organization=request.organization)
        if not (website or profile.website or request.organization.website):
            raise ValidationError({"website": ["Provide a website to analyse."]})

        record_audit(
            organization=request.organization,
            action=AuditAction.COMPANY_PROFILE_ANALYZED,
            actor=request.user,
            target=profile,
            metadata={"website": website or profile.website},
            request=request,
        )

        # Queued, not run inline: this crawls several pages and makes an
        # advanced-tier model call, which is far longer than a request should
        # hold open. The client polls GET for the status.
        tasks.analyze_company_website.delay(request.organization.pk, website, request.user.pk)

        profile.refresh_from_db()
        return Response(s.CompanyProfileSerializer(profile).data, status=status.HTTP_202_ACCEPTED)


class CompanyProfileResetView(APIView):
    """Restore edited fields to what the agent produced."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.COMPANY_PROFILE_MANAGE

    @extend_schema(
        request=s.CompanyProfileResetSerializer, responses={200: s.CompanyProfileSerializer}
    )
    def post(self, request: Request) -> Response:
        serializer = s.CompanyProfileResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        profile = agents.get_or_create_profile(organization=request.organization)
        restored = agents.reset_fields(profile=profile, fields=serializer.validated_data["fields"])
        if restored:
            record_audit(
                organization=request.organization,
                action=AuditAction.COMPANY_PROFILE_UPDATED,
                actor=request.user,
                target=profile,
                metadata={"reset_fields": restored},
                request=request,
            )

        profile.refresh_from_db()
        return Response(s.CompanyProfileSerializer(profile).data)


class CompanyProfileConfirmView(APIView):
    """Onboarding step 3: the customer agrees the profile describes them."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.COMPANY_PROFILE_MANAGE

    @extend_schema(request=None, responses={200: s.CompanyProfileSerializer})
    def post(self, request: Request) -> Response:
        profile = agents.get_or_create_profile(organization=request.organization)
        if profile.status not in {ProfileStatus.READY, ProfileStatus.CONFIRMED}:
            raise ValidationError({"detail": "Analyse the website before confirming the profile."})

        agents.confirm_profile(profile=profile)
        record_audit(
            organization=request.organization,
            action=AuditAction.COMPANY_PROFILE_CONFIRMED,
            actor=request.user,
            target=profile,
            request=request,
        )
        profile.refresh_from_db()
        return Response(s.CompanyProfileSerializer(profile).data)


class WebsiteSnapshotViewSet(TenantReadOnlyViewSet):
    """Raw fetches, kept so any claim can still be traced to its source."""

    queryset = WebsiteSnapshot.objects.all()
    serializer_class = s.WebsiteSnapshotSerializer
    required_capability = Capability.COMPANY_PROFILE_VIEW
    filterset_fields = ["status"]
    search_fields = ["requested_url", "title"]


class ICPViewSet(TenantScopedViewSet):
    """Ideal customer profiles (PRD section 27).

    A collection rather than a singleton, unlike the company profile: a real
    business sells to more than one kind of buyer, and each needs its own
    sizes, titles and signals. One is active at a time -- the default that
    prospect discovery and campaigns read.

    Reading sits with ``prospect.view`` because an ICP is what the prospect
    list means; editing sits with ``icp.manage``, because changing it changes
    what the whole workspace targets.
    """

    queryset = ICP.objects.all()
    serializer_class = s.ICPSerializer
    required_capability = Capability.PROSPECT_VIEW
    write_capability = Capability.ICP_MANAGE
    search_fields = ["name"]
    ordering_fields = ["name", "created_at"]

    def get_queryset(self) -> Any:
        """Only the active website's ICPs: each website sells to its own buyers."""
        queryset = super().get_queryset()
        return queryset.filter(profile=active_profile(self.request.organization))

    def perform_create(self, serializer: Any) -> None:
        serializer.save(
            organization=self.request.organization,
            profile=active_profile(self.request.organization),
        )

    def perform_update(self, serializer: Any) -> None:
        """Route edits through the service so provenance is recorded.

        Saving the serializer directly would write the fields and leave
        ``edited_fields`` untouched, and the next generation would quietly
        overwrite the customer's work.
        """
        icp = serializer.instance
        changed = icp_agents.apply_edits(icp=icp, data=dict(serializer.validated_data))
        if changed:
            record_audit(
                organization=self.request.organization,
                action=AuditAction.ICP_UPDATED,
                actor=self.request.user,
                target=icp,
                metadata={"fields": changed},
                request=self.request,
            )

    @extend_schema(request=None, responses={202: s.ICPSerializer})
    @action(detail=False, methods=["post"], url_path="generate")
    def generate(self, request: Request) -> Response:
        """Draft an ICP from the confirmed company profile."""
        if not request.membership.has_capability(Capability.ICP_MANAGE):
            self.permission_denied(request, message="Your role cannot generate an ICP.")

        icp = icp_agents.generate_icp(organization=request.organization, requested_by=request.user)
        record_audit(
            organization=request.organization,
            action=AuditAction.ICP_GENERATED,
            actor=request.user,
            target=icp,
            request=request,
        )
        return Response(s.ICPSerializer(icp).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=None, responses={200: s.ICPSerializer})
    @action(detail=True, methods=["post"], url_path="regenerate")
    def regenerate(self, request: Request, **kwargs: Any) -> Response:
        """Re-draft this ICP in place, keeping edited fields."""
        icp = self.get_object()
        if not request.membership.has_capability(Capability.ICP_MANAGE):
            self.permission_denied(request, message="Your role cannot generate an ICP.")

        icp_agents.generate_icp(
            organization=request.organization, icp=icp, requested_by=request.user
        )
        icp.refresh_from_db()
        return Response(s.ICPSerializer(icp).data)

    @extend_schema(request=s.ICPResetSerializer, responses={200: s.ICPSerializer})
    @action(detail=True, methods=["post"], url_path="reset")
    def reset(self, request: Request, **kwargs: Any) -> Response:
        """Restore edited fields to what the agent produced."""
        icp = self.get_object()
        if not request.membership.has_capability(Capability.ICP_MANAGE):
            self.permission_denied(request, message="Your role cannot edit an ICP.")

        serializer = s.ICPResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        restored = icp_agents.reset_fields(icp=icp, fields=serializer.validated_data["fields"])
        if restored:
            record_audit(
                organization=request.organization,
                action=AuditAction.ICP_UPDATED,
                actor=request.user,
                target=icp,
                metadata={"reset_fields": restored},
                request=request,
            )
        icp.refresh_from_db()
        return Response(s.ICPSerializer(icp).data)

    @extend_schema(request=None, responses={200: s.ICPSerializer})
    @action(detail=True, methods=["post"], url_path="activate")
    def activate(self, request: Request, **kwargs: Any) -> Response:
        """Make this the ICP discovery and campaigns use by default."""
        icp = self.get_object()
        if not request.membership.has_capability(Capability.ICP_MANAGE):
            self.permission_denied(request, message="Your role cannot change the active ICP.")

        icp_agents.activate(icp=icp)
        record_audit(
            organization=request.organization,
            action=AuditAction.ICP_ACTIVATED,
            actor=request.user,
            target=icp,
            target_label=icp.name,
            request=request,
        )
        icp.refresh_from_db()
        return Response(s.ICPSerializer(icp).data)


class CountryProfileViewSet(viewsets.ReadOnlyModelViewSet):
    """Seeded country intelligence (PRD section 71).

    Platform-wide rather than tenant-scoped: these are facts about a country,
    not about a customer. Readable by any authenticated user, and writable by
    nobody through the API -- they are maintained by `manage.py seed_countries`
    so that every workspace sees the same ones.
    """

    permission_classes = [IsAuthenticated]
    serializer_class = s.CountryProfileSerializer
    queryset = CountryProfile.objects.all()
    lookup_field = "code"
    lookup_url_kwarg = "code"
    filterset_fields = ["is_launch_market", "region", "currency"]
    search_fields = ["name", "code"]


class MarketRecommendationViewSet(TenantReadOnlyViewSet):
    """Which markets to sell into, and why (PRD section 28)."""

    queryset = MarketRecommendation.objects.all()
    serializer_class = s.MarketRecommendationSerializer
    required_capability = Capability.PROSPECT_VIEW
    filterset_fields = ["fit", "is_selected"]
    ordering_fields = ["rank", "score"]

    def get_base_queryset(self) -> Any:
        return MarketRecommendation.all_objects.filter(
            profile=active_profile(self.request.organization)
        ).select_related("country")

    @extend_schema(
        request=s.MarketRecommendRequestSerializer,
        responses={200: s.MarketRecommendationSerializer(many=True)},
    )
    @action(detail=False, methods=["post"], url_path="recommend")
    def recommend(self, request: Request) -> Response:
        """Rank the seeded countries for this organization's ICP."""
        if not request.membership.has_capability(Capability.ICP_MANAGE):
            self.permission_denied(request, message="Your role cannot generate recommendations.")

        serializer = s.MarketRecommendRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            rows = market_agents.recommend_markets(
                organization=request.organization,
                include_international=serializer.validated_data["include_international"],
                requested_by=request.user,
            )
        except market_agents.MarketError as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        record_audit(
            organization=request.organization,
            action=AuditAction.MARKETS_RECOMMENDED,
            actor=request.user,
            metadata={"count": len(rows)},
            request=request,
        )
        return Response(s.MarketRecommendationSerializer(rows, many=True).data)

    @extend_schema(
        request=s.MarketSelectionSerializer,
        responses={200: s.MarketRecommendationSerializer(many=True)},
    )
    @action(detail=False, methods=["post"], url_path="select")
    def select(self, request: Request) -> Response:
        """Record which markets the customer will actually work.

        The recommendation is advice; this is the decision, and prospect
        discovery reads the decision rather than the ranking.
        """
        if not request.membership.has_capability(Capability.ICP_MANAGE):
            self.permission_denied(request, message="Your role cannot choose markets.")

        serializer = s.MarketSelectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        rows = market_agents.set_selected(
            organization=request.organization, codes=serializer.validated_data["codes"]
        )
        record_audit(
            organization=request.organization,
            action=AuditAction.MARKETS_SELECTED,
            actor=request.user,
            metadata={"codes": sorted(serializer.validated_data["codes"])},
            request=request,
        )
        return Response(s.MarketRecommendationSerializer(rows, many=True).data)


class ImportJobViewSet(TenantScopedViewSet):
    """Uploading and running a prospect list (PRD sections 51, 110).

    Upload and run are separate calls on purpose. The file is parsed on
    upload only far enough to show its headers, a suggested mapping and a few
    real rows; the customer confirms that before anything is written. Guessing
    silently is how a phone column lands in the email field for four thousand
    people, and nobody finds out until the first send.
    """

    queryset = ImportJob.objects.all()
    serializer_class = s.ImportJobSerializer
    required_capability = Capability.PROSPECT_VIEW
    write_capability = Capability.PROSPECT_MANAGE
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ["get", "post", "head", "options"]

    def get_base_queryset(self) -> Any:
        return ImportJob.all_objects.select_related("source", "icp")

    @extend_schema(request=s.ImportUploadSerializer, responses={201: s.ImportJobSerializer})
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = s.ImportUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload = serializer.validated_data["file"]

        icp = None
        if serializer.validated_data.get("icp"):
            icp = ICP.objects.filter(
                organization=request.organization,
                profile=active_profile(request.organization),
                public_id=serializer.validated_data["icp"],
            ).first()

        source = lead_services.get_or_create_source(
            organization=request.organization,
            name=serializer.validated_data.get("source_name") or f"Import: {upload.name}"[:150],
            kind="import",
        )

        job = ImportJob.objects.create(
            organization=request.organization,
            file=upload,
            original_filename=(upload.name or "upload")[:255],
            content_type=(upload.content_type or "")[:100],
            size_bytes=upload.size,
            source=source,
            icp=icp,
            requested_by=request.user,
        )

        # Read the headers back from storage rather than the upload handler:
        # a large file was streamed to disk and the in-memory copy may be
        # exhausted, and this also proves the stored file is readable.
        try:
            with job.file.open("rb") as stream:
                found = importing.preview(stream, filename=job.original_filename)
        except importing.ImportFileError as exc:
            job.status = "failed"
            job.error_message = str(exc)[:500]
            job.save(update_fields=["status", "error_message", "updated_at"])
            raise ValidationError({"file": [str(exc)]}) from exc

        job.detected_headers = found["headers"]
        job.sample_rows = found["sample_rows"]
        job.column_mapping = found["suggested_mapping"]
        job.save(update_fields=["detected_headers", "sample_rows", "column_mapping", "updated_at"])

        return Response(s.ImportJobSerializer(job).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=s.ImportMappingSerializer, responses={202: s.ImportJobSerializer})
    @action(detail=True, methods=["post"], url_path="start")
    def start(self, request: Request, **kwargs: Any) -> Response:
        """Confirm the mapping and queue the run."""
        job = self.get_object()
        if not request.membership.has_capability(Capability.PROSPECT_MANAGE):
            self.permission_denied(request, message="Your role cannot import prospects.")

        if job.status not in {"pending", "ready", "failed"}:
            raise ValidationError({"detail": f"This import is already {job.status}."})

        serializer = s.ImportMappingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        job.column_mapping = serializer.validated_data["column_mapping"]
        job.status = "ready"
        job.error_message = ""
        job.save(update_fields=["column_mapping", "status", "error_message", "updated_at"])

        record_audit(
            organization=request.organization,
            action=AuditAction.LEADS_IMPORTED,
            actor=request.user,
            target=job,
            target_label=job.original_filename,
            metadata={"fields": sorted(job.column_mapping)},
            request=request,
        )

        tasks_leads.run_import_job.delay(job.pk)
        job.refresh_from_db()
        return Response(s.ImportJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=False, methods=["get"], url_path="fields")
    def fields(self, request: Request) -> Response:
        """The fields a column may be mapped to, for the mapping interface."""
        return Response(importing.CANONICAL_FIELDS)


class DiscoveryViewSet(TenantReadOnlyViewSet):
    """Finding companies the workspace does not have yet (PRD sections 29, 84).

    ``GET`` lists past runs. ``GET status`` says whether a provider is
    connected, so the screen can say "none" instead of offering a button that
    can only fail. ``POST run`` searches, and is the only write.
    """

    serializer_class = s.DiscoveryRunSerializer
    queryset = DiscoveryRun.objects.all()
    required_capability = Capability.PROSPECT_VIEW

    def get_base_queryset(self) -> Any:
        return DiscoveryRun.all_objects.select_related("icp")

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=False, methods=["get"], url_path="status")
    def provider_status(self, request: Request) -> Response:
        return Response(discovery_service.status())

    @extend_schema(request=s.DiscoveryRequestSerializer, responses={201: s.DiscoveryRunSerializer})
    @action(detail=False, methods=["post"], url_path="run")
    def run(self, request: Request) -> Response:
        if not request.membership.has_capability(Capability.PROSPECT_MANAGE):
            self.permission_denied(request, message="Your role cannot search for prospects.")
        serializer = s.DiscoveryRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        icps = ICP.objects.filter(
            organization=request.organization, profile=active_profile(request.organization)
        )
        chosen = serializer.validated_data.get("icp")
        icp = (
            icps.filter(public_id=chosen).first() if chosen else icps.filter(is_active=True).first()
        )
        if icp is None:
            raise ValidationError({"icp": ["Create or choose an ICP first."]})

        try:
            record = discovery_service.run(
                organization=request.organization,
                icp=icp,
                user=request.user,
                limit=serializer.validated_data.get("limit"),
            )
        except discovery_service.DiscoveryUnavailable as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc

        record_audit(
            organization=request.organization,
            action=AuditAction.LEADS_IMPORTED,
            actor=request.user,
            target=record,
            target_label=f"discovery:{record.provider}",
            metadata={"added": record.added, "returned": record.returned},
            request=request,
        )
        return Response(s.DiscoveryRunSerializer(record).data, status=status.HTTP_201_CREATED)


class NeedSearchViewSet(TenantReadOnlyViewSet):
    """People and businesses showing a need for what the customer sells.

    ``GET`` lists past searches, which cost nothing to read again. ``POST run``
    starts one: it spends money, so it takes the prospect-managing capability.
    It runs in the background because a web search takes about a minute.
    """

    serializer_class = s.NeedSearchSerializer
    queryset = NeedSearch.objects.all()
    required_capability = Capability.PROSPECT_VIEW

    def get_base_queryset(self) -> Any:
        return NeedSearch.all_objects.all()

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=False, methods=["get"], url_path="status")
    def plan_status(self, request: Request) -> Response:
        return Response(need_service.status(request.organization))

    @extend_schema(request=s.NeedSearchRequestSerializer, responses={202: s.NeedSearchSerializer})
    @action(detail=False, methods=["post"], url_path="run")
    def run(self, request: Request) -> Response:
        if not request.membership.has_capability(Capability.PROSPECT_MANAGE):
            self.permission_denied(request, message="Your role cannot search for prospects.")
        serializer = s.NeedSearchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            record = need_service.create(
                organization=request.organization,
                kind=serializer.validated_data["kind"],
                offer=serializer.validated_data["offer"],
                place=serializer.validated_data.get("place", ""),
                user=request.user,
            )
        except need_service.NeedSearchRefused as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc

        tasks_leads.run_need_search.delay(record.pk, translation.get_language() or "en")
        record.refresh_from_db()
        return Response(s.NeedSearchSerializer(record).data, status=status.HTTP_202_ACCEPTED)


class ProspectViewSet(TenantReadOnlyViewSet):
    """Prospect discovery (PRD sections 29, 103, 117).

    Read-only: a prospect row is assembled from a company, its contacts, its
    events and its lead, and writing to it means writing to one of those. The
    actions section 117 lists live on their own endpoints for the same reason.

    The query is kept to a fixed number of statements however many rows come
    back -- the alternative draws one page of fifty prospects with two hundred
    queries, which is the difference between the two-second target and ten.
    """

    serializer_class = s.ProspectSerializer
    queryset = Company.objects.all()
    required_capability = Capability.PROSPECT_VIEW
    # Page numbers, not cursors, and this is a correctness matter rather than
    # a preference. DRF's CursorPagination imposes its own ordering --
    # (-created_at, -id) -- on whatever queryset it is handed, because a
    # cursor is only meaningful against an ordering it controls. Applied
    # here it silently discards the relevance ranking that search.py just
    # computed, so a text search would return the newest matches rather than
    # the best ones. A ranked result set also wants a total ("31 prospects"),
    # which cursor pagination cannot give.
    pagination_class = PageNumberPagination
    # The POST actions below mutate (they queue crawls). HasCapability applies
    # this to any unsafe method, so a viewer can read prospects without being
    # able to spend the workspace's crawl budget.
    write_capability = Capability.PROSPECT_MANAGE

    @staticmethod
    def prefetched_queryset() -> Any:
        """Companies with everything a prospect row renders, in fixed queries.

        Shared with the saved-search results endpoint, so the two cannot
        diverge into one being fast and the other quietly not.
        """
        from django.db.models import Prefetch

        from apps.contacts.models import Person
        from apps.leads.models import Lead

        # Live signals, strongest first: the row shows the single best reason
        # to open it, and an expired or dismissed signal is not one.
        live_signals = LeadSignal.all_objects.active().strongest_first()
        return Company.all_objects.prefetch_related(
            Prefetch(
                "people",
                queryset=Person.all_objects.order_by("-is_decision_maker", "id"),
                to_attr="prefetched_people",
            ),
            Prefetch("signals", queryset=live_signals, to_attr="active_signals"),
            Prefetch(
                "research",
                queryset=ProspectResearch.all_objects.order_by("-researched_at", "-id"),
                to_attr="prefetched_research",
            ),
            Prefetch(
                "leads",
                queryset=Lead.all_objects.select_related("owner").order_by("-score"),
                to_attr="prefetched_leads",
            ),
        )

    def get_base_queryset(self) -> Any:
        return self.prefetched_queryset()

    def filter_queryset(self, queryset: Any) -> Any:
        filters = search.ProspectFilters.from_query_params(self.request.query_params)
        return search.search_companies(
            organization=self.request.organization, filters=filters, queryset=queryset
        )

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        response = super().list(request, *args, **kwargs)
        # Stated rather than implied: full-text ranking is available on
        # Postgres and not on SQLite, and a caller comparing results across
        # environments should be able to see which answered.
        response.data["search_backend"] = search.search_backend()
        return response

    @extend_schema(responses={200: s.LeadSignalSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="signals")
    def signals(self, request: Request, **kwargs: Any) -> Response:
        """Every signal for one prospect, including the stale ones.

        The list view shows live signals only. Here, history is the point: a
        rep deciding whether to call wants to know that this company was
        hiring for the same role six months ago too.
        """
        company = self.get_object()
        include_stale = str(request.query_params.get("include_stale", "")).lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        queryset = LeadSignal.all_objects.filter(company=company)
        if not include_stale:
            queryset = queryset.active()
        return Response(s.LeadSignalSerializer(queryset.strongest_first(), many=True).data)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"], url_path="score")
    def score(self, request: Request, **kwargs: Any) -> Response:
        """The opportunity score with its explanation (PRD sections 32, 119).

        Computed on read rather than served from the stored breakdown. It is
        pure database reads, and the alternative is showing a stale
        explanation beside a number the customer just changed the weights
        for. The stored copy on the lead is what lists and filters sort by;
        this is the answer to "why".
        """
        company = self.get_object()
        lead = (
            company.leads.select_related("icp").order_by("-score").first()
            if hasattr(company, "leads")
            else None
        )
        result = scoring.score_prospect(company, icp=lead.icp if lead else None)

        payload = result.payload()
        payload["company"] = {"id": str(company.public_id), "name": company.name}
        payload["lead"] = str(lead.public_id) if lead else None
        # Stated, because the two can differ: the stored score is what the
        # table sorted by, and if it is behind, a reader should know rather
        # than wonder why the number moved when they opened the panel.
        payload["stored_score"] = lead.score if lead else None
        return Response(payload)

    @extend_schema(request=None, responses={202: {"type": "object"}})
    @action(detail=True, methods=["post"], url_path="rescore")
    def rescore(self, request: Request, **kwargs: Any) -> Response:
        """Recompute and store this prospect's score now."""
        company = self.get_object()
        leads = list(company.leads.select_related("icp", "organization").all())
        if not leads:
            raise ValidationError(
                {"detail": ["This company is not a lead yet, so there is no score to store."]}
            )

        for lead in leads:
            scoring.score_lead(lead)

        return Response({"status": "scored", "leads": len(leads)})

    @extend_schema(request=None, responses={202: {"type": "object"}})
    @action(detail=True, methods=["post"], url_path="detect-signals")
    def detect_signals(self, request: Request, **kwargs: Any) -> Response:
        """Re-crawl this prospect's watched pages and detect against them.

        Queued, not inline: it makes several outbound fetches, which is far
        longer than a request should hold open.
        """
        company = self.get_object()
        company_tasks.refresh_company_signals.delay(company.pk)
        return Response({"status": "queued"}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        request=None,
        responses={200: s.ProspectResearchSerializer, 202: s.ProspectResearchSerializer},
    )
    @action(detail=True, methods=["get", "post", "patch"], url_path="research")
    def research(self, request: Request, **kwargs: Any) -> Response:
        """The sales brief for one prospect (PRD sections 34, 35).

        GET reads it, POST queues a fresh run, PATCH records a human's
        corrections. One route because they are three verbs on one resource,
        and a brief that lived at three paths would be three things to keep in
        step.
        """
        company = self.get_object()
        existing = list(company.research.select_related("icp").order_by("-researched_at"))

        if request.method == "GET":
            if not existing:
                return Response(
                    {"detail": "This prospect has not been researched yet."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            return Response(s.ProspectResearchSerializer(existing[0]).data)

        if request.method == "PATCH":
            if not existing:
                raise ValidationError({"detail": ["There is no brief to edit yet."]})
            brief = existing[0]
            changed = research_agents.apply_edits(research=brief, data=request.data)
            brief.refresh_from_db()
            return Response({**s.ProspectResearchSerializer(brief).data, "changed_fields": changed})

        # POST: queued, because this is an advanced-tier model call over a
        # large context and far longer than a request should be held open.
        tasks.research_prospect.delay(
            company.pk,
            existing[0].icp_id if existing else None,
            request.user.pk,
        )
        return Response({"status": "queued"}, status=status.HTTP_202_ACCEPTED)

    @extend_schema(request=s.ResearchResetSerializer, responses={200: s.ProspectResearchSerializer})
    @action(detail=True, methods=["post"], url_path="research/reset")
    def research_reset(self, request: Request, **kwargs: Any) -> Response:
        """Drop a human's edits and restore what the agent wrote."""
        company = self.get_object()
        brief = company.research.order_by("-researched_at").first()
        if brief is None:
            raise ValidationError({"detail": ["There is no brief to reset."]})

        serializer = s.ResearchResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        restored = research_agents.reset_fields(
            research=brief, fields=serializer.validated_data["fields"]
        )
        brief.refresh_from_db()
        return Response({**s.ProspectResearchSerializer(brief).data, "restored_fields": restored})

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=False, methods=["get"], url_path="facets")
    def facets(self, request: Request) -> Response:
        """The values actually present, for building the filter controls.

        Offering every country in the world when a workspace holds prospects
        in three is a filter nobody can use.
        """
        from django.db.models import Count

        base = Company.all_objects.filter(organization=request.organization).exclude(
            status__in=["duplicate", "disqualified"]
        )

        def top(field_name: str, limit: int = 30) -> list[dict]:
            return [
                {"value": row[field_name], "count": row["count"]}
                for row in base.exclude(**{field_name: ""})
                .values(field_name)
                .annotate(count=Count("id"))
                .order_by("-count")[:limit]
            ]

        return Response(
            {
                "countries": top("country"),
                "industries": top("industry"),
                "employee_ranges": top("employee_range"),
                "search_backend": search.search_backend(),
            }
        )


class SignalViewSet(TenantReadOnlyViewSet):
    """The buying-signal feed (PRD section 33).

    Read-only with one exception, ``dismiss``, because a signal is an
    observation and the only thing a person should be able to do to an
    observation is disagree with it. Editing one would destroy the evidence
    trail that makes it worth anything.
    """

    serializer_class = s.LeadSignalSerializer
    queryset = LeadSignal.objects.all()
    required_capability = Capability.PROSPECT_VIEW
    write_capability = Capability.PROSPECT_MANAGE
    # Same reason as the prospect list: the feed is ordered by strength, and
    # cursor pagination would reorder it by creation date.
    pagination_class = PageNumberPagination

    def get_base_queryset(self) -> Any:
        return LeadSignal.all_objects.select_related("company")

    def filter_queryset(self, queryset: Any) -> Any:
        params = self.request.query_params

        def flag(name: str) -> bool:
            return str(params.get(name, "")).lower() in {"1", "true", "yes", "on"}

        # Live signals by default: someone opening the feed wants the reasons
        # to call today, not an archive. The two flags are independent rather
        # than nested, so asking for dismissed signals does not also require
        # asking for expired ones -- "show me what my team rejected" is a
        # question about the detectors, and it has nothing to do with age.
        from django.utils import timezone

        if not flag("include_expired"):
            queryset = queryset.filter(expires_at__gt=timezone.now())
        if not flag("include_dismissed"):
            queryset = queryset.filter(dismissed_at__isnull=True)

        types = [
            part.strip()
            for raw in params.getlist("type")
            for part in str(raw).split(",")
            if part.strip()
        ]
        if types:
            queryset = queryset.of_type(types)

        if company := params.get("company"):
            queryset = queryset.filter(company__public_id=company)

        try:
            if days := int(params.get("days") or 0):
                queryset = queryset.detected_within(days)
        except (TypeError, ValueError):
            pass

        return queryset.strongest_first()

    @extend_schema(request=s.SignalDismissSerializer, responses={200: s.LeadSignalSerializer})
    @action(detail=True, methods=["post"], url_path="dismiss")
    def dismiss(self, request: Request, **kwargs: Any) -> Response:
        """Mark a signal as not relevant. Kept, not deleted."""
        signal = self.get_object()
        serializer = s.SignalDismissSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get("reason", "")

        signal_engine.dismiss_signal(signal=signal, user=request.user, reason=reason)
        record_audit(
            organization=request.organization,
            action=AuditAction.SIGNAL_DISMISSED,
            actor=request.user,
            target=signal,
            metadata={
                "signal_type": signal.signal_type,
                "detector": signal.detector,
                "reason": reason,
            },
            request=request,
        )
        return Response(s.LeadSignalSerializer(signal).data)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request: Request) -> Response:
        """Live signal counts by type, for the feed's filters.

        Built from what is present, like the prospect facets: offering a
        filter for a signal type nobody has is a filter that returns nothing.
        """
        from django.db.models import Count

        rows = (
            LeadSignal.all_objects.filter(organization=request.organization)
            .active()
            .values("signal_type")
            .annotate(count=Count("id"))
            .order_by("-count")
        )
        counts = [{"value": row["signal_type"], "count": row["count"]} for row in rows]
        return Response({"types": counts, "total": sum(row["count"] for row in counts)})


class SavedSearchViewSet(TenantScopedViewSet):
    """Named prospect searches (PRD section 29).

    The filters are stored, never the results: running it again should surface
    what matches today, not what matched when it was saved.
    """

    queryset = SavedSearch.objects.all()
    serializer_class = s.SavedSearchSerializer
    required_capability = Capability.PROSPECT_VIEW
    write_capability = Capability.PROSPECT_MANAGE
    search_fields = ["name"]

    def get_base_queryset(self) -> Any:
        queryset = SavedSearch.all_objects.select_related("created_by")
        user = self.request.user
        # A private search belongs to whoever made it; a shared one is the
        # team's definition of a good prospect and everyone sees it.
        #
        # The third case is one with no creator at all. `created_by` is
        # SET_NULL, so a private search outlives the person who made it, and
        # without this it would be nobody's and therefore invisible to
        # everyone -- a row that cannot be read, run or deleted. It is not
        # private to anyone any more, so the workspace keeps it.
        return queryset.filter(Q(is_shared=True) | Q(created_by=user) | Q(created_by__isnull=True))

    def perform_create(self, serializer: Any) -> None:
        serializer.save(organization=self.request.organization, created_by=self.request.user)

    @extend_schema(responses={200: s.ProspectSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="results")
    def results(self, request: Request, **kwargs: Any) -> Response:
        """Run the saved filters now."""
        from django.utils import timezone

        saved = self.get_object()
        # Unknown keys are dropped rather than raising: a saved search written
        # against an older filter set should still run, minus the part that no
        # longer exists.
        known = search.ProspectFilters.__dataclass_fields__
        filters = search.ProspectFilters(
            **{key: value for key, value in (saved.filters or {}).items() if key in known}
        )

        # Borrow the prospect view's prefetches rather than querying plainly:
        # the serializer reads contacts, events and leads off each row, and
        # without them this draws a page in two hundred queries.
        queryset = search.search_companies(
            organization=request.organization,
            filters=filters,
            queryset=ProspectViewSet.prefetched_queryset(),
        )

        saved.last_run_at = timezone.now()
        saved.last_result_count = queryset.count()
        saved.save(update_fields=["last_run_at", "last_result_count", "updated_at"])

        page = self.paginate_queryset(queryset)
        serializer = s.ProspectSerializer(page or queryset, many=True)
        return (
            self.get_paginated_response(serializer.data)
            if page is not None
            else Response(serializer.data)
        )


class SegmentViewSet(TenantScopedViewSet):
    """Named slices of an audience (PRD section 8.10)."""

    queryset = Segment.objects.all()
    serializer_class = s.SegmentSerializer
    required_capability = Capability.CAMPAIGN_VIEW
    write_capability = Capability.CAMPAIGN_MANAGE
    search_fields = ["name", "description"]


class OfferViewSet(TenantScopedViewSet):
    """Things being proposed to prospects (PRD section 8.10)."""

    queryset = Offer.objects.all()
    serializer_class = s.OfferSerializer
    required_capability = Capability.CAMPAIGN_VIEW
    write_capability = Capability.CAMPAIGN_MANAGE
    search_fields = ["name", "description"]


class CampaignViewSet(TenantScopedViewSet):
    """Campaigns and everything done to one (PRD sections 36 and 8.4).

    **Launch, pause and stop are actions, not a writable status field.** Each
    has rules and consequences -- planning messages for the whole audience,
    cancelling them, recording who approved it -- and a `PATCH {"status":
    "running"}` would be a way to start sending without any of them running.

    ``launch`` additionally needs its own capability. Section 8.4 makes
    starting a campaign a deliberate human act, and the person who may draft
    one is not necessarily the person who may send four hundred emails under
    the company's name.
    """

    queryset = Campaign.objects.all()
    serializer_class = s.CampaignSerializer
    required_capability = Capability.CAMPAIGN_VIEW
    write_capability = Capability.CAMPAIGN_MANAGE
    search_fields = ["name"]
    filterset_fields = ["status", "channel"]

    def get_queryset(self) -> Any:
        return (
            super()
            .get_queryset()
            .select_related("icp", "launched_by")
            .prefetch_related("steps__variants", "mailboxes")
        )

    def perform_create(self, serializer: Any) -> None:
        serializer.save(organization=self.request.organization, created_by=self.request.user)

    # --- the sequence ----------------------------------------------------

    @extend_schema(request=s.StepWriteSerializer, responses={201: s.SequenceStepSerializer})
    @action(detail=True, methods=["post"], url_path="steps")
    def add_step(self, request: Request, **kwargs: Any) -> Response:
        """Append a step. Position is assigned, never chosen by the caller."""
        campaign = self.get_object()
        payload = s.StepWriteSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        step = campaign_services.add_step(campaign=campaign, **payload.validated_data)
        return Response(s.SequenceStepSerializer(step).data, status=201)

    @extend_schema(request=s.VariantWriteSerializer, responses={201: s.VariantSerializer})
    @action(detail=True, methods=["post"], url_path="variants")
    def add_variant(self, request: Request, **kwargs: Any) -> Response:
        """Add a way of writing a step (section 8.10).

        Refused once messages exist for that step, because a third arm
        introduced halfway through is exposed to a different week, a different
        warmup state and a different audience remainder.
        """
        campaign = self.get_object()
        payload = s.VariantWriteSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)

        step = campaign.steps.filter(public_id=data.pop("step_id")).first()
        if step is None:
            raise ValidationError({"step_id": ["No such step on this campaign."]})

        try:
            variant = campaign_services.add_variant(step=step, **data)
        except campaign_services.CampaignError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc
        return Response(s.VariantSerializer(variant).data, status=201)

    # --- the audience ----------------------------------------------------

    @extend_schema(request=s.EnrollRequestSerializer, responses={200: {"type": "object"}})
    @action(detail=True, methods=["post"])
    def enroll(self, request: Request, **kwargs: Any) -> Response:
        """Add people, and report who could not be added.

        Returns rather than fails for a suppressed or unusable person:
        enrolling three hundred people will legitimately skip some, and that
        is a list to show rather than an error to retry.
        """
        campaign = self.get_object()
        payload = s.EnrollRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        people = list(Person.objects.filter(public_id__in=data["person_ids"]))
        segment = None
        if data.get("segment_id"):
            segment = Segment.objects.filter(public_id=data["segment_id"]).first()
            if segment is None:
                raise ValidationError({"segment_id": ["No such segment."]})
        offers = list(Offer.objects.filter(public_id__in=data.get("offer_ids") or []))

        try:
            report = campaign_services.enroll(
                campaign=campaign, people=people, segment=segment, offers=offers
            )
        except campaign_services.CampaignError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc

        return Response(report.as_dict())

    @extend_schema(responses={200: s.EnrollmentSerializer(many=True)})
    @action(detail=True, methods=["get"], url_path="enrollments")
    def enrollments(self, request: Request, **kwargs: Any) -> Response:
        campaign = self.get_object()
        rows = (
            Enrollment.objects.filter(campaign=campaign)
            .select_related("person", "company", "mailbox", "segment", "offer")
            .order_by("-enrolled_at")
        )
        page = self.paginate_queryset(rows)
        serializer = s.EnrollmentSerializer(page if page is not None else rows, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    @extend_schema(responses={200: s.CampaignMessageSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def messages(self, request: Request, **kwargs: Any) -> Response:
        campaign = self.get_object()
        rows = (
            Message.objects.filter(campaign=campaign)
            .select_related("step", "variant", "offer", "segment")
            .order_by("scheduled_for")
        )
        page = self.paginate_queryset(rows)
        serializer = s.CampaignMessageSerializer(page if page is not None else rows, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    # --- before launch (section 36) --------------------------------------

    @extend_schema(
        parameters=[OpenApiParameter("samples", bool, required=False)],
        responses={200: {"type": "object"}},
    )
    @action(detail=True, methods=["get"], url_path="pre-launch")
    def pre_launch(self, request: Request, **kwargs: Any) -> Response:
        """The five things section 36 asks for before anything is sent.

        ``samples=false`` skips writing sample messages, which cost a model
        call each. A client polling this for the audience count should pass
        it; the screen a person reads before launching should not.
        """
        campaign = self.get_object()
        with_samples = (request.query_params.get("samples") or "true").lower() not in {
            "false",
            "0",
            "no",
        }
        panel = prelaunch.build(campaign=campaign, with_samples=with_samples)
        return Response(panel.as_dict())

    # --- the lifecycle ----------------------------------------------------

    @extend_schema(request=None, responses={200: s.CampaignSerializer})
    @action(
        detail=True,
        methods=["post"],
        url_path="launch",
        permission_classes=[IsAuthenticated, RequireOrganization, HasCapability],
    )
    def launch(self, request: Request, **kwargs: Any) -> Response:
        """Start sending. A human does this (section 8.4).

        Refuses with the pre-launch panel's blocking notes rather than
        starting something that is not permitted -- the same checks that
        render the page gate the action, so the page is not advisory.
        """
        campaign = self.get_object()
        try:
            campaign = campaign_services.launch(campaign=campaign, user=request.user)
        except campaign_services.CampaignError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc

        record_audit(
            organization=self.request.organization,
            action=AuditAction.CAMPAIGN_LAUNCHED,
            actor=request.user,
            target=campaign,
            metadata={
                "status": campaign.status,
                "audience": campaign.enrollments.count(),
                "steps": campaign.steps.count(),
            },
            request=request,
        )
        return Response(self.get_serializer(campaign).data)

    def get_permissions(self) -> Any:
        """``launch`` needs its own capability.

        The person who may draft a campaign is not necessarily the person who
        may send four hundred emails under the company's name, and section 66
        gives launching its own entry in the capability list for that reason.
        """
        if self.action == "launch":
            self.required_capability = Capability.CAMPAIGN_LAUNCH
        return super().get_permissions()

    @extend_schema(request=s.CampaignActionSerializer, responses={200: s.CampaignSerializer})
    @action(detail=True, methods=["post"])
    def pause(self, request: Request, **kwargs: Any) -> Response:
        """Stop sending, keep the plan.

        Planned messages are left alone: a pause is reversible, the scheduler
        already refuses to send for a campaign that is not running, and
        deleting the plan would mean resuming has to rebuild it -- and
        anything rebuilt can come back different.
        """
        campaign = self.get_object()
        payload = s.CampaignActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        try:
            campaign = campaign_services.pause(
                campaign=campaign, reason=payload.validated_data.get("reason", "")
            )
        except campaign_services.CampaignError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc

        record_audit(
            organization=self.request.organization,
            action=AuditAction.CAMPAIGN_PAUSED,
            actor=request.user,
            target=campaign,
            metadata={"reason": payload.validated_data.get("reason", "")},
            request=request,
        )
        return Response(self.get_serializer(campaign).data)

    @extend_schema(request=s.CampaignActionSerializer, responses={200: s.CampaignSerializer})
    @action(detail=True, methods=["post"])
    def stop(self, request: Request, **kwargs: Any) -> Response:
        """End a campaign for good, and cancel what had not gone out.

        Final, unlike a pause: leaving the planned messages would mean a
        stopped campaign still had dated mail in the queue, which is the sort
        of thing that sends six months later.
        """
        campaign = self.get_object()
        payload = s.CampaignActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        campaign = campaign_services.stop(
            campaign=campaign, reason=payload.validated_data.get("reason", "")
        )

        record_audit(
            organization=self.request.organization,
            action=AuditAction.CAMPAIGN_PAUSED,
            actor=request.user,
            target=campaign,
            metadata={"stopped": True, "reason": payload.validated_data.get("reason", "")},
            request=request,
        )
        return Response(self.get_serializer(campaign).data)

    # --- arms (section 8.10) ---------------------------------------------

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def experiment(self, request: Request, **kwargs: Any) -> Response:
        """Which arm produced what, and what cannot be concluded yet.

        Reports every outcome with no source as unavailable and names the
        phase that would supply it, rather than as a zero -- a column of
        zeros reads as "nobody replied" when it means "we are not listening"
        (sections 8.8 and 8.9).
        """
        campaign = self.get_object()
        report = experiments.results(organization=self.request.organization, campaign=campaign)
        return Response(report.as_dict())

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def analytics(self, request: Request, **kwargs: Any) -> Response:
        """Section 118's eleven figures, ordered by what matters.

        ``headline`` holds qualified opportunities, revenue, customers and
        meetings. ``diagnostics`` holds audience, messages sent, delivery and
        replies -- the numbers you need to debug a campaign that is not
        working, and must not optimise for.

        The split is in the data rather than left to a stylesheet, because
        section 8.8 is explicit that the largest number on a screen is the
        one a team will chase, and a campaign view led by message volume
        trains them to send more mail.
        """
        from apps.analytics import dashboard as analytics_dashboard

        return Response(
            analytics_dashboard.for_campaign(
                organization=self.request.organization, campaign=self.get_object()
            ).as_dict()
        )


class CampaignMessageViewSet(TenantReadOnlyViewSet):
    """Planned and delivered messages, with approval (PRD section 36).

    Read-only apart from ``approve``. A message's text was written and
    verified at plan time and is what a human signed off; letting it be
    edited through the API would mean the thing approved and the thing sent
    could differ.
    """

    queryset = Message.objects.all()
    serializer_class = s.CampaignMessageSerializer
    required_capability = Capability.CAMPAIGN_VIEW
    filterset_fields = ["status", "campaign__public_id", "personalized"]
    search_fields = ["to_address", "subject"]

    def get_queryset(self) -> Any:
        return (
            super().get_queryset().select_related("step", "variant", "offer", "segment", "campaign")
        )

    @extend_schema(request=None, responses={200: s.CampaignMessageSerializer})
    @action(
        detail=True,
        methods=["post"],
        permission_classes=[IsAuthenticated, RequireOrganization, HasCapability],
    )
    def approve(self, request: Request, **kwargs: Any) -> Response:
        """Release a message for sending.

        Under ``REVIEW_FIRST``, approving the last of the few that were asked
        for releases the rest -- otherwise the mode is ``MANUAL`` wearing a
        different label, because the whole audience is planned at launch.
        """
        self.required_capability = Capability.CAMPAIGN_LAUNCH
        message = self.get_object()
        campaign_services.approve_message(message=message, user=request.user)
        message.refresh_from_db()
        return Response(self.get_serializer(message).data)


class CampaignPlannerView(APIView):
    """Draft a campaign from a sentence (PRD section 37).

    Two steps, deliberately. ``POST /campaigns/plan`` produces a plan and
    creates nothing; ``POST /campaigns/plan/accept`` turns an approved plan
    into a draft campaign. Section 37's last line is "user must approve before
    launch", and collapsing these into one call would mean the approval
    happened before anybody had read what they were approving.

    Even the second step only creates a **draft**: no mailbox, nobody
    enrolled, and 3.5's pre-launch panel still stands between it and a
    message.
    """

    permission_classes = [IsAuthenticated, RequireOrganization, HasCapability]
    required_capability = Capability.CAMPAIGN_MANAGE

    @extend_schema(
        request=s.CampaignPlanRequestSerializer,
        responses={200: {"type": "object"}},
    )
    def post(self, request: Request) -> Response:
        payload = s.CampaignPlanRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        icp = None
        if data.get("icp_id"):
            icp = ICP.objects.filter(public_id=data["icp_id"]).first()
            if icp is None:
                raise ValidationError({"icp_id": ["No such ICP."]})
        else:
            icp = ICP.objects.filter(
                is_active=True, profile=active_profile(request.organization)
            ).first()

        drafted = planner.plan(organization=request.organization, brief=data["brief"], icp=icp)
        return Response(drafted.as_dict())


class CampaignPlanAcceptView(APIView):
    """Accept a plan into a draft campaign (PRD section 37)."""

    permission_classes = [IsAuthenticated, RequireOrganization, HasCapability]
    required_capability = Capability.CAMPAIGN_MANAGE

    @extend_schema(
        request=s.CampaignPlanAcceptSerializer,
        responses={201: s.CampaignSerializer},
    )
    def post(self, request: Request) -> Response:
        from pydantic import ValidationError as PydanticError

        from apps.ai.schemas import CampaignPlan

        payload = s.CampaignPlanAcceptSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        try:
            plan = CampaignPlan.model_validate(payload.validated_data["plan"])
        except PydanticError as exc:
            # The plan has been through a human and a form by this point, so
            # it is re-validated against the same schema the model answered
            # against rather than trusted.
            raise ValidationError({"plan": [str(exc)[:400]]}) from exc

        try:
            campaign = planner.accept(
                organization=request.organization,
                plan=plan,
                user=request.user,
                name=payload.validated_data.get("name", ""),
            )
        except campaign_services.CampaignError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc

        record_audit(
            organization=request.organization,
            action=AuditAction.CAMPAIGN_CREATED,
            actor=request.user,
            target=campaign,
            metadata={"from_plan": True, "steps": campaign.steps.count()},
            request=request,
        )
        return Response(s.CampaignSerializer(campaign).data, status=201)


@method_decorator(csrf_exempt, name="dispatch")
class ProviderWebhookView(APIView):
    """Receive delivery events from an email provider (PRD sections 39, 108).

    Public by necessity -- a provider cannot hold a session -- so the
    signature is the only thing standing between this endpoint and the
    ability to suppress any email address a customer holds. A forged
    complaint removes a real prospect permanently, because ``COMPLAINED`` is
    in ``PERMANENT_REASONS``.

    **Every refusal returns the same status and the same body.** Telling a
    caller apart "no such mailbox" from "bad signature" would turn this into
    an oracle for which webhook tokens exist. The reason is logged, not
    returned.

    **A duplicate returns 200.** Providers retry anything that is not a 2xx,
    so answering an already-seen event with an error would guarantee it is
    sent again forever. The idempotency constraint has already made it
    harmless.
    """

    authentication_classes: list[Any] = []
    permission_classes: list[Any] = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(
        request={"application/json": {"type": "object"}},
        responses={200: {"type": "object"}, 400: {"type": "object"}},
        parameters=[
            OpenApiParameter("provider", str, OpenApiParameter.PATH),
            OpenApiParameter("token", str, OpenApiParameter.PATH),
        ],
    )
    def post(self, request: Request, provider: str, token: str) -> Response:
        from apps.messaging import events as event_services
        from apps.messaging import webhooks

        body = request.body or b""

        with unscoped():
            mailbox = (
                MailboxConnection.all_objects.select_related("organization")
                .filter(webhook_token=token, provider=provider)
                .first()
            )

        # One refusal for everything: an unknown token, the wrong provider for
        # that token, a missing secret, a bad signature, a stale timestamp.
        if mailbox is None:
            logger.warning("webhook_unknown_token", provider=provider)
            return self._refused()

        try:
            webhooks.verify(
                provider=provider,
                body=body,
                headers=dict(request.headers),
                secret=mailbox.get_webhook_secret(),
            )
        except webhooks.WebhookRefused as exc:
            logger.warning(
                "webhook_refused",
                provider=provider,
                mailbox=mailbox.email_address,
                reason=str(exc)[:200],
            )
            return self._refused()

        # Parsed only after the signature is checked, so nothing
        # unauthenticated reaches a parser and the thing verified is the
        # thing acted on.
        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            logger.warning("webhook_unparseable", provider=provider)
            return self._refused()

        inbound = webhooks.normalise(provider=provider, payload=payload)
        if not inbound:
            # A known provider sending an event type this product does not
            # track. Accepted, so it is not retried forever.
            return Response({"received": 0, "ignored": 1})

        with unscoped():
            report = event_services.ingest(mailbox=mailbox, events=inbound, provider=provider)
        return Response({"received": len(inbound), **report.as_dict()})

    def _refused(self) -> Response:
        return Response({"type": "webhook_refused", "detail": "Refused."}, status=400)


class ConversationViewSet(TenantScopedViewSet):
    """Threads with people (PRD sections 42 and 43).

    Read-mostly: the only writable field is ``state``, because everything
    else about a conversation is a consequence of messages arriving. A
    writable ``inbound_count`` would be a number somebody could set to
    something untrue.
    """

    queryset = Conversation.objects.all()
    serializer_class = s.ConversationSerializer
    required_capability = Capability.CONVERSATION_VIEW
    write_capability = Capability.CONVERSATION_REPLY
    search_fields = ["subject", "person__full_name", "person__email"]
    # `latest_category` is section 42's reason for existing: an inbox of two
    # hundred threads is unusable until it can be narrowed to the ones where
    # somebody asked for a meeting. Filterable on the denormalised column,
    # not on the newest reply's -- see ADR 0020 for why that column exists.
    filterset_fields = ["state", "campaign__public_id", "latest_category"]
    # Page numbers, for the same reason as the ranked prospect list.
    # CursorPagination imposes (-created_at, -id) on whatever it is handed,
    # which would sort an inbox by when each thread was *opened* rather than
    # by who replied most recently -- and "newest reply first" is the whole
    # point of an inbox. It also wants a total, which cursors cannot give.
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return (
            super()
            .get_queryset()
            .select_related("person", "company", "campaign", "mailbox", "owner")
            .prefetch_related("inbound")
        )

    @extend_schema(responses={200: s.InboundMessageSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def messages(self, request: Request, **kwargs: Any) -> Response:
        """Everything that arrived in this thread, oldest first."""
        conversation = self.get_object()
        rows = conversation.inbound.select_related("replying_to").order_by("received_at")
        return Response(s.InboundMessageSerializer(rows, many=True).data)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def thread(self, request: Request, **kwargs: Any) -> Response:
        """Both sides of the conversation, plus section 43's panel.

        One request, because every one of section 43's nine items is on the
        same screen and three round trips to draw it would be three chances
        to show a half-rendered thread.

        The stored brief is returned as-is and **not** generated here. A GET
        that spent money would bill a customer for opening an inbox, so
        writing one is an explicit POST.
        """
        from apps.messaging import briefing

        conversation = self.get_object()
        entries = briefing.thread(conversation)
        stored = briefing.stored_brief(conversation)

        return Response(
            {
                "conversation": self.get_serializer(conversation).data,
                "thread": [entry.as_dict() for entry in entries],
                # Section 43 asks for a CRM stage. There is no pipeline until
                # section 44, so this says so and names the phase rather than
                # inventing a stage from a lead status -- the nine stages in
                # section 44 are not the seven in LeadStatus.
                "crm": briefing.crm_stage(conversation),
                "brief": stored.model_dump(mode="json") if stored else None,
                "brief_is_current": conversation.brief_is_current,
                "draft_refused": conversation.ai_draft_rejected,
                "briefed_at": conversation.ai_briefed_at,
            }
        )

    @extend_schema(
        parameters=[OpenApiParameter("force", bool, required=False)],
        request=None,
        responses={200: {"type": "object"}},
    )
    @action(detail=True, methods=["post"])
    def brief(self, request: Request, **kwargs: Any) -> Response:
        """Write the summary, next action and draft reply (section 43).

        A POST because it costs money. Reuses the stored brief unless a new
        reply has arrived since it was written, or ``force`` is passed.

        **There is no endpoint that sends the draft.** It is text for a
        person to read, edit and send from their own mailbox; section 8.4
        keeps them in the loop and section 41 puts autonomous replying behind
        an approved knowledge base and an audit trail, which is Phase 7.
        """
        from apps.messaging import briefing

        conversation = self.get_object()
        force = (request.query_params.get("force") or "").lower() in {"1", "true", "yes"}
        result = briefing.brief_conversation(conversation=conversation, force=force)

        if not result.usable:
            raise ValidationError({"detail": result.problems or ["No brief could be written."]})

        conversation.refresh_from_db()
        return Response(
            {
                "brief": result.brief.model_dump(mode="json"),
                "draft_refused": result.draft_rejected,
                "briefed_at": conversation.ai_briefed_at,
            }
        )

    @extend_schema(
        parameters=[OpenApiParameter("force", bool, required=False)],
        request=None,
        responses={200: {"type": "object"}},
    )
    @action(detail=True, methods=["post"])
    def classify(self, request: Request, **kwargs: Any) -> Response:
        """Label the replies in this thread (section 42).

        Normally there is nothing to do: a reply is classified on a worker
        within seconds of arriving, and this endpoint exists for the two
        cases where that did not happen -- the provider was down when it
        arrived, or somebody disagrees with the label and wants it redone
        against the current prompt.

        A POST because it costs money, like ``brief``. ``force`` re-runs the
        classifier over every reply in the thread; without it only the
        unclassified ones are touched, because the body of a reply does not
        change and a second call bills a customer for the same sentence
        twice.

        **The label changes nothing.** It is stored, shown and sorted on.
        What acts on a reply happened when it arrived, on facts rather than
        on a reading -- see ADR 0020. The one exception is a request to be
        left alone that the deterministic detector missed, which suppresses.
        """
        from apps.messaging import classification

        conversation = self.get_object()
        force = (request.query_params.get("force") or "").lower() in {"1", "true", "yes"}

        rows = conversation.inbound.select_related("organization", "conversation", "person")
        if not force:
            rows = rows.filter(category="")

        labeled: list[dict[str, Any]] = []
        problems: list[str] = []
        suppressed: list[str] = []

        for row in rows.order_by("received_at"):
            outcome = classification.classify_reply(row=row, force=force)
            if not outcome.usable:
                problems += outcome.problems
                continue
            labeled.append(
                {
                    "id": str(row.public_id),
                    "received_at": row.received_at,
                    "category": outcome.category,
                    "confidence": str(outcome.classification.confidence),
                    "reasoning": outcome.classification.reasoning,
                    "suggested_next_step": outcome.classification.suggested_next_step,
                    "decided_by": outcome.decided_by,
                }
            )
            if outcome.suppressed:
                suppressed.append(outcome.suppressed)

        if problems and not labeled:
            raise ValidationError({"detail": problems})

        conversation.refresh_from_db()
        return Response(
            {
                "classified": labeled,
                "latest_category": conversation.latest_category,
                "latest_category_at": conversation.latest_category_at,
                # Named, because somebody suppressed by a classifier reading
                # a wording the regex missed is a thing an operator must be
                # able to see happening.
                "suppressed": suppressed,
                "problems": problems,
            }
        )

    @extend_schema(request=None, responses={200: s.ConversationSerializer})
    @action(detail=True, methods=["post"])
    def close(self, request: Request, **kwargs: Any) -> Response:
        """Mark a thread as dealt with."""
        conversation = self.get_object()
        conversation.close()
        return Response(self.get_serializer(conversation).data)


@method_decorator(csrf_exempt, name="dispatch")
class InboundWebhookView(APIView):
    """Receive a forwarded reply from a provider (PRD sections 42, 108).

    The same contract as the delivery webhook in 3.7, and for a stronger
    reason: a forged inbound message could stop a campaign, open a thread
    that never happened, or -- since the body is checked for an opt-out --
    suppress an address. So the signature is verified against the raw body
    before anything is parsed, every refusal is identical, and a mailbox
    without a stored secret refuses everything.
    """

    authentication_classes: list[Any] = []
    permission_classes: list[Any] = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(
        request={"application/json": {"type": "object"}},
        responses={200: {"type": "object"}, 400: {"type": "object"}},
        parameters=[
            OpenApiParameter("provider", str, OpenApiParameter.PATH),
            OpenApiParameter("token", str, OpenApiParameter.PATH),
        ],
    )
    def post(self, request: Request, provider: str, token: str) -> Response:
        from apps.messaging import inbound as inbound_services
        from apps.messaging import webhooks

        body = request.body or b""

        with unscoped():
            mailbox = (
                MailboxConnection.all_objects.select_related("organization")
                .filter(webhook_token=token, provider=provider)
                .first()
            )
        if mailbox is None:
            logger.warning("inbound_unknown_token", provider=provider)
            return self._refused()

        try:
            webhooks.verify(
                provider=provider,
                body=body,
                headers=dict(request.headers),
                secret=mailbox.get_webhook_secret(),
            )
        except webhooks.WebhookRefused as exc:
            logger.warning(
                "inbound_refused",
                provider=provider,
                mailbox=mailbox.email_address,
                reason=str(exc)[:200],
            )
            return self._refused()

        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            return self._refused()

        message = _inbound_from_payload(provider=provider, payload=payload)
        if message is None:
            # A payload shape this product does not read. Accepted so the
            # provider stops retrying it.
            return Response({"received": 0, "ignored": 1})

        with unscoped():
            report = inbound_services.ingest(mailbox=mailbox, messages=[message])
        return Response({"received": 1, **report.as_dict()})

    def _refused(self) -> Response:
        return Response({"type": "webhook_refused", "detail": "Refused."}, status=400)


def _inbound_from_payload(*, provider: str, payload: dict[str, Any]) -> Any:
    """One provider's inbound-parse payload as an ``Inbound``.

    Each provider names these fields differently and all of them offer the
    raw MIME message as well. The raw form is preferred where present,
    because then the same parser handles webhook and IMAP arrivals and there
    is one place for header decoding, quote stripping and auto-reply
    detection to be wrong.
    """
    from apps.messaging.inbound import Inbound
    from apps.messaging.sync import to_inbound

    raw = (
        payload.get("raw")
        or payload.get("RawEmail")
        or payload.get("body-mime")
        or payload.get("email")
    )
    if isinstance(raw, str) and "Message-ID" in raw:
        return to_inbound(raw.encode(errors="replace"), source=provider)

    message_id = str(
        payload.get("MessageID")
        or payload.get("Message-Id")
        or payload.get("message-id")
        or payload.get("message_id")
        or ""
    )
    sender = str(payload.get("From") or payload.get("sender") or payload.get("from") or "")
    if not (message_id and sender):
        return None

    headers = payload.get("headers") or payload.get("Headers") or {}
    if isinstance(headers, list):
        # Postmark sends a list of {Name, Value}.
        headers = {
            str(entry.get("Name", "")).lower(): str(entry.get("Value", ""))
            for entry in headers
            if isinstance(entry, dict)
        }

    return Inbound(
        rfc_message_id=message_id if message_id.startswith("<") else f"<{message_id}>",
        from_address=_only_address(sender),
        from_name="",
        to_address=_only_address(
            str(payload.get("To") or payload.get("recipient") or payload.get("to") or "")
        ),
        subject=str(payload.get("Subject") or payload.get("subject") or ""),
        body=str(payload.get("TextBody") or payload.get("body-plain") or payload.get("text") or ""),
        in_reply_to=str(headers.get("in-reply-to") or ""),
        references=str(headers.get("references") or ""),
        headers={str(key).lower(): str(value) for key, value in headers.items()},
        source=provider,
    )


def _only_address(value: str) -> str:
    from email.utils import getaddresses

    found = getaddresses([value or ""])
    return (found[0][1] if found else "").strip().lower()


class AbuseFindingViewSet(TenantReadOnlyViewSet):
    """What section 64 found, and what was done about it.

    Read-only apart from two actions. A finding is a measurement and a
    customer cannot edit one -- but they can dismiss a finding they believe
    is wrong, and they can undo an action a machine took, which is the thing
    that makes automating it acceptable at all.
    """

    queryset = AbuseFinding.objects.all()
    serializer_class = s.AbuseFindingSerializer
    required_capability = Capability.CAMPAIGN_VIEW
    filterset_fields = ["kind", "severity"]
    # Page numbers, for the third time and the same reason: CursorPagination
    # imposes -created_at, which would list findings by when they were first
    # seen rather than by how bad they are. "Most severe first" is the only
    # useful order for a list whose purpose is to be acted on, and a count
    # ("3 open findings") is what a customer actually reads.
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        queryset = (
            super()
            .get_queryset()
            .select_related("campaign", "mailbox")
            .prefetch_related("actions__applied_by")
        )
        if (self.request.query_params.get("open") or "").lower() in {"1", "true", "yes"}:
            queryset = queryset.filter(resolved_at__isnull=True)
        return queryset

    @extend_schema(request=s.CampaignActionSerializer, responses={200: s.AbuseFindingSerializer})
    @action(detail=True, methods=["post"])
    def dismiss(self, request: Request, **kwargs: Any) -> Response:
        """Close a finding the customer believes is wrong.

        Kept rather than deleted. A detector that keeps being dismissed on the
        same condition is a detector that is wrong, and that is only visible
        if the dismissals are still there.
        """
        self.required_capability = Capability.COMPLIANCE_MANAGE
        finding = self.get_object()
        payload = s.CampaignActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        finding.resolve(
            reason=payload.validated_data.get("reason", "") or "Dismissed by the customer.",
            by=request.user,
        )
        record_audit(
            organization=request.organization,
            action=AuditAction.COMPLIANCE_CHANGED,
            actor=request.user,
            target=finding,
            metadata={"dismissed": finding.kind},
            request=request,
        )
        return Response(self.get_serializer(finding).data)

    @extend_schema(
        parameters=[OpenApiParameter("action_id", str, required=True)],
        request=None,
        responses={200: s.AbuseFindingSerializer},
    )
    @action(detail=True, methods=["post"], url_path="revert")
    def revert(self, request: Request, **kwargs: Any) -> Response:
        """Undo an enforcement action.

        Requires a person, always. An automatic action that could also be
        reverted automatically would be a loop, and the ability to undo is
        what makes automating a pause acceptable in the first place.
        """
        from apps.compliance import abuse

        self.required_capability = Capability.COMPLIANCE_MANAGE
        finding = self.get_object()
        action_id = request.query_params.get("action_id") or ""

        target = finding.actions.filter(public_id=action_id).first() if action_id else None
        if target is None:
            raise ValidationError({"action_id": ["No such action on this finding."]})

        abuse.revert(action_row=target, user=request.user)
        record_audit(
            organization=request.organization,
            action=AuditAction.COMPLIANCE_CHANGED,
            actor=request.user,
            target=finding,
            metadata={"reverted": target.action},
            request=request,
        )
        finding.refresh_from_db()
        return Response(self.get_serializer(finding).data)


# --------------------------------------------------------------------------- #
# Pipeline (PRD section 44)
# --------------------------------------------------------------------------- #


class PipelineViewSet(TenantScopedViewSet):
    """Sales processes and their stages (PRD section 44).

    Stages are managed through actions rather than a nested writable
    serializer, because every one of them has a rule a plain write would skip:
    an insert has to shift the positions right of it, a reorder has to be
    total, and a delete has to move the work that is in the way.
    """

    queryset = Pipeline.objects.all()
    serializer_class = s.PipelineSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["name"]
    filterset_fields = ["is_default", "is_archived"]
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return super().get_queryset().prefetch_related("stages")

    def perform_create(self, serializer: Any) -> None:
        serializer.save(organization=self.request.organization, created_by=self.request.user)

    @extend_schema(request=None, responses={200: s.PipelineSerializer})
    @action(detail=False, methods=["get", "post"], url_path="default")
    def default_pipeline(self, request: Request, **kwargs: Any) -> Response:
        """The organization's default pipeline, created on first use.

        A GET that creates on a miss, which is unusual and deliberate: the
        alternative is every client having to POST a nine-stage pipeline
        before it can draw a board, and getting the default wrong. Creating
        it is idempotent and never overwrites an edited one.
        """
        from apps.pipeline.defaults import ensure_default_pipeline

        pipeline = ensure_default_pipeline(
            organization=request.organization, created_by=request.user
        )
        return Response(self.get_serializer(pipeline).data)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def board(self, request: Request, **kwargs: Any) -> Response:
        """The kanban: every stage, its cards, and what it is worth.

        One request, because the board is one screen. Totals are per
        currency and never added across them -- 400,000 NGN plus 400 USD is
        not a number (ADR 0005) -- and an unsized deal is counted separately
        rather than treated as a deal worth nothing.
        """
        from apps.pipeline import board as pipeline_board

        pipeline = self.get_object()
        mine = (request.query_params.get("mine") or "").lower() in {"1", "true", "yes"}
        include_closed = (request.query_params.get("closed") or "").lower() in {
            "1",
            "true",
            "yes",
        }

        built = pipeline_board.build(
            organization=request.organization,
            pipeline=pipeline,
            owner=request.user if mine else None,
            include_closed=include_closed,
        )
        payload = built.as_dict()
        for summary, stage in zip(built.stages, payload["stages"], strict=True):
            stage["opportunities"] = s.OpportunitySerializer(summary.opportunities, many=True).data
        return Response(payload)

    @extend_schema(request=s.StageSerializer, responses={201: s.StageSerializer})
    @action(detail=True, methods=["post"], url_path="stages")
    def add_stage(self, request: Request, **kwargs: Any) -> Response:
        from apps.pipeline import services as pipeline_services

        pipeline = self.get_object()
        serializer = s.StageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        stage = pipeline_services.add_stage(
            pipeline=pipeline,
            name=data["name"],
            kind=data.get("kind", "open"),
            counts_as_qualified=data.get("counts_as_qualified", False),
            win_probability=data.get("win_probability"),
            description=data.get("description", ""),
            position=data.get("position"),
        )
        return Response(s.StageSerializer(stage).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        # The id in the path is a Stage, not a field of the Pipeline this
        # viewset is keyed on, so it has to be declared rather than derived.
        parameters=[
            OpenApiParameter(
                "stage_id",
                str,
                location=OpenApiParameter.PATH,
                description="The stage's public id.",
            )
        ],
        request=s.StageSerializer,
        responses={200: s.StageSerializer},
    )
    @action(detail=True, methods=["patch"], url_path=r"stages/(?P<stage_id>[^/.]+)")
    def edit_stage(self, request: Request, stage_id: str = "", **kwargs: Any) -> Response:
        pipeline = self.get_object()
        stage = get_object_or_404(pipeline.stages, public_id=stage_id)
        serializer = s.StageSerializer(stage, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    @extend_schema(
        parameters=[
            OpenApiParameter("move_to", str, required=False),
            OpenApiParameter(
                "stage_id",
                str,
                location=OpenApiParameter.PATH,
                description="The stage's public id.",
            ),
        ],
        request=None,
        responses={200: {"type": "object"}},
    )
    @action(detail=True, methods=["delete"], url_path=r"stages/(?P<stage_id>[^/.]+)/remove")
    def remove_stage(self, request: Request, stage_id: str = "", **kwargs: Any) -> Response:
        """Delete a stage, moving its opportunities somewhere first.

        Refused while deals are in it and no destination was given. Deleting
        anyway would lose somebody's pipeline to a configuration change.
        """
        from apps.pipeline import services as pipeline_services

        pipeline = self.get_object()
        stage = get_object_or_404(pipeline.stages, public_id=stage_id)

        destination = None
        wanted = request.query_params.get("move_to") or ""
        if wanted:
            destination = get_object_or_404(pipeline.stages, public_id=wanted)

        try:
            moved = pipeline_services.delete_stage(
                stage=stage, move_to=destination, actor=request.user
            )
        except pipeline_services.PipelineError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response({"removed": stage.name, "moved": moved})

    @extend_schema(request=None, responses={200: s.StageSerializer(many=True)})
    @action(detail=True, methods=["post"], url_path="stages-order")
    def reorder(self, request: Request, **kwargs: Any) -> Response:
        """Set the left-to-right order. Must list every stage exactly once."""
        from apps.pipeline import services as pipeline_services

        pipeline = self.get_object()
        wanted = request.data.get("stages") or []
        try:
            ordered = pipeline_services.reorder_stages(pipeline=pipeline, stage_ids=wanted)
        except pipeline_services.PipelineError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(s.StageSerializer(ordered, many=True).data)


class OpportunityViewSet(TenantScopedViewSet):
    """Deals (PRD section 44).

    ``stage`` is not writable through PATCH. Moving one has to write history
    and stamp qualification the first time it happens, and a plain field
    write would do neither -- so ``move``, ``win`` and ``lose`` are actions.
    """

    queryset = Opportunity.objects.all()
    serializer_class = s.OpportunitySerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["title", "company__name", "person__full_name", "person__email"]
    filterset_fields = {
        "pipeline__public_id": ["exact"],
        "stage__public_id": ["exact"],
        "stage__kind": ["exact"],
        "source": ["exact"],
        "campaign__public_id": ["exact"],
        "closed_at": ["isnull"],
        "qualified_at": ["isnull"],
    }
    # Page numbers, like the inbox: the table view needs a total and a jump
    # to page four, neither of which a cursor can give.
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return (
            super()
            .get_queryset()
            .select_related("stage", "pipeline", "company", "person", "owner", "campaign")
            .prefetch_related("tasks")
        )

    def perform_create(self, serializer: Any) -> None:
        """Opening a deal by hand goes through the service, like every other.

        The service picks the pipeline, writes the first history row and
        refuses a duplicate open deal with the same person -- none of which
        a serializer save would do.
        """
        from apps.pipeline import services as pipeline_services

        company = _resolve_company(self.request)
        person = _resolve_person(self.request)
        data = serializer.validated_data

        opened = pipeline_services.open_opportunity(
            organization=self.request.organization,
            company=company,
            person=person,
            title=data.get("title", ""),
            created_by=self.request.user,
            owner=self.request.user,
            value_minor=data.get("value_minor"),
            currency=data.get("currency", ""),
            expected_close_on=data.get("expected_close_on"),
        )
        if not opened.created and opened.opportunity is not None:
            # Not an error: the caller asked for this person to be in the
            # pipeline and they are. Returning the existing card is what
            # they wanted, and the reason says why nothing new appeared.
            self._existing = opened.reason
        serializer.instance = opened.opportunity

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        response = super().create(request, *args, **kwargs)
        note = getattr(self, "_existing", "")
        if note:
            response.data = {**response.data, "already_existed": note}
            response.status_code = status.HTTP_200_OK
        return response

    @extend_schema(request=None, responses={200: s.OpportunitySerializer})
    @action(detail=True, methods=["post"])
    def move(self, request: Request, **kwargs: Any) -> Response:
        """Move a deal to a stage, writing who moved it and when."""
        from apps.pipeline import services as pipeline_services

        opportunity = self.get_object()
        wanted = request.data.get("stage") or ""
        stage = get_object_or_404(
            Stage.objects.filter(pipeline=opportunity.pipeline), public_id=wanted
        )
        try:
            moved = pipeline_services.move(
                opportunity=opportunity,
                to_stage=stage,
                actor=request.user,
                note=str(request.data.get("note") or "")[:300],
            )
        except pipeline_services.PipelineError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(self.get_serializer(moved).data)

    @extend_schema(request=None, responses={200: s.OpportunitySerializer})
    @action(detail=True, methods=["post"])
    def win(self, request: Request, **kwargs: Any) -> Response:
        return self._close(request, won=True)

    @extend_schema(request=None, responses={200: s.OpportunitySerializer})
    @action(detail=True, methods=["post"])
    def lose(self, request: Request, **kwargs: Any) -> Response:
        """Close a deal without a sale.

        The reason is asked for rather than required. A mandatory field here
        produces four hundred rows reading "n/a"; an optional one that the
        screen asks for plainly gets written most of the time, and the reason
        a deal died is the most useful sentence in a CRM.
        """
        return self._close(request, won=False)

    def _close(self, request: Request, *, won: bool) -> Response:
        from apps.pipeline import services as pipeline_services

        opportunity = self.get_object()
        try:
            closed = pipeline_services.close(
                opportunity=opportunity,
                won=won,
                reason=str(request.data.get("reason") or "")[:300],
                actor=request.user,
            )
        except pipeline_services.PipelineError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(self.get_serializer(closed).data)

    @extend_schema(request=None, responses={200: s.OpportunitySerializer})
    @action(detail=True, methods=["post"])
    def assign(self, request: Request, **kwargs: Any) -> Response:
        """Hand a deal to somebody, or to nobody."""
        from apps.pipeline import services as pipeline_services

        opportunity = self.get_object()
        email = str(request.data.get("owner") or "").strip()
        owner = None
        if email:
            membership = get_object_or_404(
                Membership.objects.filter(organization=request.organization),
                user__email__iexact=email,
            )
            owner = membership.user
        return Response(
            self.get_serializer(
                pipeline_services.reassign(opportunity=opportunity, owner=owner, actor=request.user)
            ).data
        )

    @extend_schema(responses={200: s.StageChangeSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def history(self, request: Request, **kwargs: Any) -> Response:
        """Every move, newest first. Null ``by_email`` means a machine."""
        opportunity = self.get_object()
        rows = opportunity.stage_changes.select_related("by", "from_stage").order_by("-at", "-pk")
        return Response(s.StageChangeSerializer(rows, many=True).data)

    @extend_schema(request=s.TaskSerializer, responses={201: s.TaskSerializer})
    @action(detail=True, methods=["get", "post"])
    def tasks(self, request: Request, **kwargs: Any) -> Response:
        from apps.pipeline import services as pipeline_services

        opportunity = self.get_object()
        if request.method == "GET":
            rows = opportunity.tasks.select_related("assignee").all()
            return Response(s.TaskSerializer(rows, many=True).data)

        serializer = s.TaskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        task = pipeline_services.add_task(
            organization=request.organization,
            opportunity=opportunity,
            title=serializer.validated_data["title"],
            details=serializer.validated_data.get("details", ""),
            due_on=serializer.validated_data.get("due_on"),
            created_by=request.user,
        )
        return Response(s.TaskSerializer(task).data, status=status.HTTP_201_CREATED)


class TaskViewSet(TenantScopedViewSet):
    """Things somebody said they would do (PRD section 44)."""

    queryset = Task.objects.all()
    serializer_class = s.TaskSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["title", "details"]
    filterset_fields = {
        "done_at": ["isnull"],
        "opportunity__public_id": ["exact"],
        "due_on": ["exact", "lte", "gte"],
    }
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        queryset = super().get_queryset().select_related("assignee", "opportunity")
        if (self.request.query_params.get("mine") or "").lower() in {"1", "true", "yes"}:
            queryset = queryset.filter(assignee=self.request.user)
        return queryset

    def perform_create(self, serializer: Any) -> None:
        serializer.save(
            organization=self.request.organization,
            created_by=self.request.user,
            # Defaulted rather than required: a task nobody owns is a task
            # nobody does, and writing down your own next step is the common
            # case by a long way.
            assignee=self.request.user,
        )

    @extend_schema(request=None, responses={200: s.TaskSerializer})
    @action(detail=True, methods=["post"])
    def done(self, request: Request, **kwargs: Any) -> Response:
        task = self.get_object()
        task.complete(by=request.user)
        return Response(self.get_serializer(task).data)

    @extend_schema(request=None, responses={200: s.TaskSerializer})
    @action(detail=True, methods=["post"])
    def reopen(self, request: Request, **kwargs: Any) -> Response:
        task = self.get_object()
        task.reopen()
        return Response(self.get_serializer(task).data)


def _resolve_company(request: Request) -> Any:
    from apps.companies.models import Company

    wanted = str(request.data.get("company") or "").strip()
    if not wanted:
        raise ValidationError({"company": "An opportunity needs a company."})
    return get_object_or_404(Company.objects.all(), public_id=wanted)


def _resolve_person(request: Request) -> Any:
    from apps.contacts.models import Person

    wanted = str(request.data.get("person") or "").strip()
    if not wanted:
        return None
    return get_object_or_404(Person.objects.all(), public_id=wanted)


# --------------------------------------------------------------------------- #
# Meetings (PRD section 45)
# --------------------------------------------------------------------------- #


class BookingLinkViewSet(TenantScopedViewSet):
    """Bookable meeting types (PRD section 45)."""

    queryset = BookingLink.objects.all()
    serializer_class = s.BookingLinkSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["title", "slug"]
    filterset_fields = ["is_active"]
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return super().get_queryset().select_related("owner", "mailbox", "calendar")

    def perform_create(self, serializer: Any) -> None:
        serializer.save(organization=self.request.organization, owner=self.request.user)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def availability(self, request: Request, **kwargs: Any) -> Response:
        """The slots this link would offer, and what was checked to say so.

        The organizer's view of their own link, so it also returns *why* a
        calendar was not consulted -- which the public page deliberately
        does not, since "their calendar sync is broken" is not a stranger's
        business.
        """
        from apps.meetings import availability as slots

        link = self.get_object()
        result = slots.available(link)
        return Response(
            {
                **result.as_dict(),
                "unverified_because": result.unverified_because,
            }
        )


class MeetingViewSet(TenantScopedViewSet):
    """Scheduled conversations (PRD section 45).

    ``status`` is not writable through PATCH. A clock never writes `held`,
    and neither does a field update: recording what happened is a person's
    act and goes through its own endpoint, which stamps who said so.
    """

    queryset = Meeting.objects.all()
    serializer_class = s.MeetingSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["guest_email", "guest_name", "person__full_name", "company__name"]
    filterset_fields = {
        "status": ["exact"],
        "source": ["exact"],
        "opportunity__public_id": ["exact"],
        "starts_at": ["gte", "lte"],
    }
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        queryset = (
            super()
            .get_queryset()
            .select_related(
                "booking_link", "organizer", "person", "company", "opportunity", "campaign"
            )
        )
        if (self.request.query_params.get("mine") or "").lower() in {"1", "true", "yes"}:
            queryset = queryset.filter(organizer=self.request.user)
        if (self.request.query_params.get("needs_outcome") or "").lower() in {
            "1",
            "true",
            "yes",
        }:
            queryset = queryset.filter(status=MeetingStatus.AWAITING_OUTCOME)
        return queryset

    @extend_schema(request=None, responses={200: s.MeetingSerializer})
    @action(detail=True, methods=["post"])
    def outcome(self, request: Request, **kwargs: Any) -> Response:
        """Say what happened. Held, no-show or cancelled -- never a clock.

        A no-show and a two-hour deep dive look identical to a timestamp, so
        a show rate built on the clock is fiction (section 8.9). This is the
        only way a meeting becomes `held`, and it records who said so.
        """
        from apps.meetings import services as meeting_services

        meeting = self.get_object()
        try:
            updated = meeting_services.set_outcome(
                meeting=meeting,
                status=str(request.data.get("status") or ""),
                by=request.user,
                note=str(request.data.get("note") or "")[:300],
            )
        except meeting_services.BookingError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(self.get_serializer(updated).data)

    @extend_schema(request=None, responses={200: s.MeetingSerializer})
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, **kwargs: Any) -> Response:
        """Call it off. The row stays, with the reason."""
        from apps.meetings import services as meeting_services

        meeting = self.get_object()
        updated = meeting_services.cancel(
            meeting=meeting,
            reason=str(request.data.get("reason") or "")[:300],
            by=request.user,
        )
        return Response(self.get_serializer(updated).data)

    @extend_schema(request=None, responses={200: s.MeetingSerializer})
    @action(detail=True, methods=["post"])
    def reschedule(self, request: Request, **kwargs: Any) -> Response:
        """Move it. The old row stays, pointing at the new one."""
        from django.utils.dateparse import parse_datetime

        from apps.meetings import services as meeting_services

        meeting = self.get_object()
        when = parse_datetime(str(request.data.get("starts_at") or ""))
        if when is None:
            raise ValidationError({"starts_at": "A start time is required."})

        try:
            result = meeting_services.reschedule(meeting=meeting, starts_at=when, by=request.user)
        except meeting_services.BookingError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        if not result.ok:
            raise ValidationError({"detail": result.reason})
        return Response(self.get_serializer(result.meeting).data)

    @extend_schema(responses={200: s.MeetingReminderSerializer(many=True)})
    @action(detail=True, methods=["get"])
    def reminders(self, request: Request, **kwargs: Any) -> Response:
        """What was or was not sent, and why.

        A blocked reminder is surfaced rather than swallowed: the organizer
        has to know the guest was not told, so they can send a note from
        their own mailbox.
        """
        meeting = self.get_object()
        return Response(s.MeetingReminderSerializer(meeting.reminders.all(), many=True).data)


class CalendarConnectionViewSet(TenantScopedViewSet):
    """Calendars, and the honest account of which can be connected."""

    queryset = CalendarConnection.objects.all()
    serializer_class = s.CalendarConnectionSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.INTEGRATION_MANAGE
    filterset_fields = ["provider", "status"]
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return super().get_queryset().select_related("user")

    def perform_create(self, serializer: Any) -> None:
        """Refuse a provider that cannot work, rather than storing a dud.

        Google and Microsoft need an OAuth app registration that does not
        exist. A row that can never reach `connected` would sit in the list
        looking like a setup somebody half finished.
        """
        from apps.meetings.providers import describe

        provider = serializer.validated_data.get("provider", "")
        try:
            capability = describe(provider)
        except KeyError as exc:
            raise ValidationError({"provider": f"{provider!r} is not a calendar."}) from exc
        if not capability.available:
            raise ValidationError(
                {
                    "provider": (
                        f"{capability.label} cannot be connected yet. {capability.blocked_by}"
                    )
                }
            )

        if provider in {"google", "microsoft"}:
            # Reached only by signing in: a row created here would have no
            # credential and could never read a calendar.
            raise ValidationError(
                {"provider": f"{capability.label} is connected by signing in, not by this form."}
            )

        connection = serializer.save(organization=self.request.organization, user=self.request.user)
        token = str(self.request.data.get("token") or "")
        if token:
            connection.set_secret(token)
        secret = str(self.request.data.get("webhook_secret") or "")
        if secret:
            connection.set_webhook_secret(secret)
        if token or secret:
            connection.save(update_fields=["secret_encrypted", "webhook_secret_encrypted"])

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=False, methods=["get"])
    def providers(self, request: Request, **kwargs: Any) -> Response:
        """Every provider section 45 names, and whether it can be used.

        Read by the UI instead of a hardcoded list, so an integration that
        is blocked says what is missing rather than failing on click.
        """
        from apps.meetings.providers import catalogue

        return Response({"providers": catalogue()})


class PublicBookingView(APIView):
    """The booking page, for a stranger (PRD section 45).

    Unauthenticated by necessity: the whole point is a link somebody who has
    never heard of this product can open. Throttled like the other public
    endpoints, and it returns only what a guest needs -- the title, the
    length, the slots and one honest sentence about what those slots rest on.

    It deliberately does **not** return why a calendar was unverified. "Their
    calendar sync is broken" is the organizer's business, not a stranger's.
    """

    permission_classes = [AllowAny]
    authentication_classes: list[Any] = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request, slug: str = "") -> Response:
        from apps.meetings import availability as slots

        link = self._link(slug)
        result = slots.available(link)
        return Response(
            {
                "title": link.title,
                "description": link.description,
                "duration_minutes": link.duration_minutes,
                "timezone": link.timezone_name,
                "location": link.location,
                **{key: value for key, value in result.as_dict().items() if key != "checked"},
            }
        )

    @extend_schema(request=None, responses={201: {"type": "object"}})
    def post(self, request: Request, slug: str = "") -> Response:
        """Take a booking.

        The conflict check runs again here, inside a transaction with the
        rows locked. The list the guest was looking at is stale the moment
        it is drawn, and two people can be looking at the same slot.
        """
        from django.utils.dateparse import parse_datetime

        from apps.meetings import services as meeting_services

        link = self._link(slug)
        when = parse_datetime(str(request.data.get("starts_at") or ""))
        email = str(request.data.get("email") or "").strip()
        if when is None:
            raise ValidationError({"starts_at": "Pick a time."})
        if "@" not in email:
            raise ValidationError({"email": "An email address is required."})

        result = meeting_services.book(
            link=link,
            starts_at=when,
            guest_email=email,
            guest_name=str(request.data.get("name") or "")[:200],
            guest_note=str(request.data.get("note") or ""),
            timezone_name=str(request.data.get("timezone") or ""),
        )
        if not result.ok:
            # A sentence a stranger can act on, not a status code.
            raise ValidationError({"detail": result.reason})

        meeting = result.meeting
        return Response(
            {
                "booked": True,
                "starts_at": meeting.starts_at,
                "ends_at": meeting.ends_at,
                "timezone": meeting.timezone_name,
                "location": meeting.location,
                "reference": str(meeting.public_id),
            },
            status=status.HTTP_201_CREATED,
        )

    def _link(self, slug: str) -> Any:
        from apps.common.tenancy import unscoped
        from apps.meetings.models import BookingLink as Link

        with unscoped():
            link = (
                Link.all_objects.filter(slug=slug, is_active=True)
                .select_related("organization", "owner", "calendar", "mailbox")
                .first()
            )
        if link is None:
            # Same answer for "no such link" and "switched off": a public
            # URL should not confirm which slugs exist.
            raise Http404("No such booking link.")
        return link


@method_decorator(csrf_exempt, name="dispatch")
class MeetingWebhookView(APIView):
    """Bookings pushed by Calendly or Cal.com (PRD sections 45, 108).

    Same contract as the delivery and inbound webhooks: the signature
    authenticates, the token in the path says which connection. A bad
    signature is a 401 and nothing is written.
    """

    permission_classes = [AllowAny]
    authentication_classes: list[Any] = []
    throttle_classes = [AnonBurstThrottle]

    SIGNATURE_HEADERS = (
        "HTTP_CALENDLY_WEBHOOK_SIGNATURE",
        "HTTP_X_CAL_SIGNATURE_256",
        "HTTP_X_WEBHOOK_SIGNATURE",
    )

    @extend_schema(request=None, responses={200: {"type": "object"}})
    def post(self, request: Request, provider: str = "", token: str = "") -> Response:
        from apps.common.tenancy import unscoped
        from apps.meetings import webhooks as meeting_webhooks
        from apps.meetings.models import CalendarConnection as Connection

        with unscoped():
            connection = (
                Connection.all_objects.filter(provider=provider, webhook_token=token)
                .select_related("organization", "user")
                .first()
            )
        if connection is None:
            raise Http404("Unknown webhook.")

        signature = ""
        for header in self.SIGNATURE_HEADERS:
            signature = request.META.get(header) or signature

        try:
            outcome = meeting_webhooks.handle(
                connection=connection, body=request.body, signature=signature
            )
        except meeting_webhooks.WebhookRejected as exc:
            logger.warning("meeting_webhook_rejected", provider=provider, reason=str(exc)[:120])
            return Response({"detail": "rejected"}, status=status.HTTP_401_UNAUTHORIZED)

        return Response(outcome)


# --------------------------------------------------------------------------- #
# Revenue (PRD sections 46 and 80)
# --------------------------------------------------------------------------- #


class CustomerViewSet(TenantScopedViewSet):
    """Companies that have signed at least one deal (PRD section 80)."""

    queryset = Customer.objects.all()
    serializer_class = s.CustomerSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["company__name"]
    filterset_fields = ["status"]
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return super().get_queryset().select_related("company", "owner").prefetch_related("deals")

    @extend_schema(request=None, responses={200: s.CustomerSerializer})
    @action(detail=True, methods=["post"])
    def churn(self, request: Request, **kwargs: Any) -> Response:
        """They stopped paying. The row stays, with the date and the reason.

        Deleting it would make retention unmeasurable while making the
        numbers look better, which is the combination to be most
        suspicious of.
        """
        from apps.revenue import services as revenue_services

        customer = self.get_object()
        return Response(
            self.get_serializer(
                revenue_services.churn(
                    customer=customer,
                    reason=str(request.data.get("reason") or "")[:300],
                    by=request.user,
                )
            ).data
        )

    @extend_schema(request=None, responses={200: s.CustomerSerializer})
    @action(detail=True, methods=["post"])
    def reactivate(self, request: Request, **kwargs: Any) -> Response:
        """They came back. The anniversary does not move."""
        from apps.revenue import services as revenue_services

        return Response(
            self.get_serializer(
                revenue_services.reactivate(customer=self.get_object(), by=request.user)
            ).data
        )


class DealViewSet(TenantScopedViewSet):
    """Signed agreements (PRD sections 46 and 80).

    Creating one goes through the service, which requires an amount. A deal
    defaulted from the opportunity's estimate would promote a forecast into
    a result, and the revenue report would become a report of what somebody
    once hoped.
    """

    queryset = Deal.objects.all()
    serializer_class = s.DealSerializer
    required_capability = Capability.PIPELINE_VIEW
    write_capability = Capability.PIPELINE_MANAGE
    search_fields = ["name", "company__name"]
    filterset_fields = {
        "kind": ["exact"],
        "status": ["exact"],
        "customer__public_id": ["exact"],
        "signed_on": ["gte", "lte"],
    }
    pagination_class = PageNumberPagination

    def get_queryset(self) -> Any:
        return (
            super()
            .get_queryset()
            .select_related("company", "customer", "owner", "opportunity", "opportunity__campaign")
            .prefetch_related("revenue")
        )

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        from apps.companies.models import Company
        from apps.pipeline.models import Opportunity
        from apps.revenue import services as revenue_services

        opportunity = None
        wanted = str(request.data.get("opportunity") or "").strip()
        if wanted:
            opportunity = get_object_or_404(Opportunity.objects.all(), public_id=wanted)
            company = opportunity.company
        else:
            company = get_object_or_404(
                Company.objects.all(), public_id=str(request.data.get("company") or "")
            )

        try:
            signed = revenue_services.sign(
                organization=request.organization,
                company=company,
                opportunity=opportunity,
                # Absent stays absent rather than becoming zero. Coercing
                # it here would slip past the service's own check and
                # record an agreement worth nothing, which is a different
                # thing from a free pilot somebody typed 0 for.
                amount_minor=(
                    int(request.data["amount_minor"])
                    if str(request.data.get("amount_minor") or "").strip()
                    else None
                ),
                currency=str(request.data.get("currency") or ""),
                name=str(request.data.get("name") or ""),
                kind=str(request.data.get("kind") or "new"),
                term_months=request.data.get("term_months") or None,
                owner=request.user,
                created_by=request.user,
                notes=str(request.data.get("notes") or ""),
            )
        except revenue_services.RevenueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc

        body = self.get_serializer(signed.deal).data
        if signed.reason:
            body = {**body, "already_existed": signed.reason}
        return Response(body, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: {"type": "object"}})
    @action(detail=True, methods=["get"])
    def chain(self, request: Request, **kwargs: Any) -> Response:
        """How this deal reaches a campaign, or where the chain stops.

        The break is named rather than reported as a bare "unattributed":
        no opportunity means somebody recorded a deal outside the pipeline,
        and no campaign means the conversation started another way. Only the
        first is a data-entry problem.
        """
        from apps.revenue.attribution import chain_for

        return Response(chain_for(self.get_object()).as_dict())

    @extend_schema(request=s.RevenueEventSerializer, responses={201: s.RevenueEventSerializer})
    @action(detail=True, methods=["get", "post"], url_path="revenue")
    def revenue(self, request: Request, **kwargs: Any) -> Response:
        """The ledger for one deal. Appended, never edited.

        A refund is posted as a negative amount and the database enforces
        the sign: a mistyped one would turn money going out into revenue,
        which is the error most likely to survive review because the total
        looks healthier.
        """
        from apps.revenue import services as revenue_services

        deal = self.get_object()
        if request.method == "GET":
            return Response(s.RevenueEventSerializer(deal.revenue.all(), many=True).data)

        try:
            event = revenue_services.record_revenue(
                deal=deal,
                amount_minor=int(request.data.get("amount_minor") or 0),
                kind=str(request.data.get("kind") or "payment"),
                currency=str(request.data.get("currency") or ""),
                reference=str(request.data.get("reference") or ""),
                description=str(request.data.get("description") or ""),
                source="manual",
                recorded_by=request.user,
            )
        except revenue_services.RevenueError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response(s.RevenueEventSerializer(event).data, status=status.HTTP_201_CREATED)

    @extend_schema(responses={200: s.OpportunitySerializer(many=True)})
    @action(detail=False, methods=["get"], url_path="awaiting")
    def awaiting(self, request: Request, **kwargs: Any) -> Response:
        """Won opportunities with no deal recorded yet.

        Shown as work owed rather than filled in from the estimate. A board
        that quietly turned a drag into a signed agreement would make every
        revenue figure downstream a report of what somebody hoped.
        """
        from apps.revenue import services as revenue_services

        rows = revenue_services.opportunities_awaiting_a_deal(organization=request.organization)
        return Response(s.OpportunitySerializer(rows, many=True).data)


class RevenueReportView(APIView):
    """Section 46's question: which campaigns are generating money?

    One endpoint, because the answer is one table and every part of it has
    to be read together -- the per-campaign rows mean nothing without the
    unattributed row beside them, and the cost figures mean nothing without
    the basis that says what they exclude.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ANALYTICS_VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("since", str, required=False),
            OpenApiParameter("until", str, required=False),
        ],
        responses={200: {"type": "object"}},
    )
    def get(self, request: Request) -> Response:
        from django.utils.dateparse import parse_datetime

        from apps.revenue import attribution

        since = parse_datetime(str(request.query_params.get("since") or "")) or None
        until = parse_datetime(str(request.query_params.get("until") or "")) or None

        built = attribution.report(organization=request.organization, since=since, until=until)
        return Response(
            {
                **built.as_dict(),
                "customers": attribution.customer_counts(organization=request.organization),
            }
        )


# --------------------------------------------------------------------------- #
# Analytics (PRD sections 47, 89, 116 and 118)
# --------------------------------------------------------------------------- #


class DashboardView(APIView):
    """Section 116's dashboard in one request.

    One endpoint because the page is one screen, and because its parts have
    to be read together: the headline tiles mean something different when
    the unavailable block beside them says four metrics have no source.

    The payload is **ordered**. ``headline`` holds outcomes, in section
    116's own order, and nothing else goes in it. A client that renders the
    fields in sequence cannot promote message volume above revenue, which is
    what section 8.8 forbids.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ANALYTICS_VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("since", str, required=False),
            OpenApiParameter("until", str, required=False),
        ],
        responses={200: {"type": "object"}},
    )
    def get(self, request: Request) -> Response:
        from django.utils.dateparse import parse_datetime

        from apps.analytics import dashboard

        since = parse_datetime(str(request.query_params.get("since") or "")) or None
        until = parse_datetime(str(request.query_params.get("until") or "")) or None
        built = dashboard.build(organization=request.organization, since=since, until=until)
        return Response(built.as_dict())


class MetricsView(APIView):
    """Every section 47 metric, with what each one may claim.

    Returned whole, including the ones with no source. Dropping those would
    make the screen look complete; each carries the reason it cannot be
    measured instead (section 8.9).
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ANALYTICS_VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("since", str, required=False),
            OpenApiParameter("until", str, required=False),
        ],
        responses={200: {"type": "object"}},
    )
    def get(self, request: Request) -> Response:
        from django.utils.dateparse import parse_datetime

        from apps.analytics import metrics as metrics_module

        since = parse_datetime(str(request.query_params.get("since") or "")) or None
        until = parse_datetime(str(request.query_params.get("until") or "")) or None
        collected = metrics_module.collect(
            organization=request.organization, since=since, until=until
        )
        return Response(
            {
                **collected.as_dict(),
                # The answer the product gives instead of section 47's
                # `proposals`, which it deliberately cannot compute.
                "pipeline_by_stage": metrics_module.pipeline_by_stage(
                    organization=request.organization
                ),
                # A floor, not LTV. Named separately for that reason.
                "revenue_per_customer_so_far": metrics_module.revenue_per_customer(
                    organization=request.organization
                ),
            }
        )


class MetricSeriesView(APIView):
    """One metric over time, with gaps left as gaps.

    Days with no snapshot are absent rather than zero. A missing day means
    the metric could not be measured then, and a chart that joins the line
    across it draws a trend nobody observed.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ANALYTICS_VIEW

    @extend_schema(
        parameters=[
            OpenApiParameter("metric", str, required=True),
            OpenApiParameter("days", int, required=False),
        ],
        responses={200: {"type": "object"}},
    )
    def get(self, request: Request) -> Response:
        from datetime import timedelta

        from django.utils import timezone as django_timezone

        from apps.analytics.models import series

        metric = str(request.query_params.get("metric") or "").strip()
        if not metric:
            raise ValidationError({"metric": "Name the metric you want."})

        days = min(int(request.query_params.get("days") or 30), 365)
        until = django_timezone.localdate()
        rows = series(
            organization=request.organization,
            metric=metric,
            since=until - timedelta(days=days),
            until=until,
        )
        return Response(
            {
                "metric": metric,
                "points": rows,
                # Named, so a chart knows a gap is a gap rather than
                # reaching for an interpolation.
                "gaps_mean": (
                    "A missing day is a day the metric could not be measured. "
                    "Do not join the line across it."
                ),
            }
        )


class AIBudgetView(APIView):
    """The workspace's AI budget and what it has spent (Gate U).

    ``GET`` is a view capability, because everybody whose work can be refused
    by the cap should be able to see how close it is. ``PATCH`` needs billing
    rights: raising a spending limit is a billing decision.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_VIEW
    write_capability = Capability.BILLING_MANAGE

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        from apps.billing.spend import status as spend_status

        return Response(spend_status(organization=request.organization).as_dict())

    @extend_schema(request=None, responses={200: {"type": "object"}})
    def patch(self, request: Request) -> Response:
        """Raise, lower or remove this workspace's cap.

        ``null`` removes it, which is unlimited -- not a cap of zero. The
        two are different claims and the field says which, so a value of 0
        is refused rather than silently read as one or the other.
        """
        from apps.billing.models import Subscription
        from apps.billing.spend import status as spend_status

        if "cap_minor" not in request.data:
            raise ValidationError({"cap_minor": "Give a budget in minor units, or null."})

        raw = request.data.get("cap_minor")
        if raw is None:
            wanted = None
        else:
            try:
                wanted = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValidationError(
                    {"cap_minor": "A budget is a whole number of minor units, or null."}
                ) from exc
            if wanted <= 0:
                raise ValidationError(
                    {
                        "cap_minor": (
                            "A budget of zero would stop every AI feature. Send null "
                            "to remove the cap, or a positive amount to set one."
                        )
                    }
                )

        subscription = Subscription.objects.first()
        if subscription is None:
            raise ValidationError(
                {"detail": "This workspace has no subscription to attach a budget to."}
            )
        # Null here means "no cap", which is a separate flag rather than an
        # empty override: an empty override means "use the plan's", and
        # collapsing the two is how a workspace ends up uncapped because
        # somebody meant to reset it.
        subscription.ai_cap_unlimited = wanted is None
        subscription.ai_cap_minor_override = wanted
        subscription.save(
            update_fields=[
                "ai_cap_unlimited",
                "ai_cap_minor_override",
                "updated_at",
            ]
        )

        record_audit(
            organization=request.organization,
            action="billing.ai_budget_changed",
            actor=request.user,
            target=subscription,
            metadata={"cap_minor": wanted},
            request=request,
        )
        return Response(spend_status(organization=request.organization).as_dict())


# --------------------------------------------------------------------------- #
# Notifications (PRD section 73)
# --------------------------------------------------------------------------- #


def _notification_json(row: Any) -> dict[str, Any]:
    from apps.notifications.messages import for_row

    title, body = for_row(row)
    return {
        "id": str(row.public_id),
        "kind": row.kind,
        "title": title,
        "body": body,
        "link": row.link,
        "read": row.read_at is not None,
        "created_at": row.created_at.isoformat(),
    }


class NotificationListView(APIView):
    """The signed-in person's own notifications, newest first.

    No capability is required: every row is addressed to the person asking,
    so the only thing to check is whose it is.
    """

    permission_classes = [IsAuthenticated, RequireOrganization]

    @extend_schema(
        parameters=[OpenApiParameter("unread", bool, required=False)],
        responses={200: {"type": "object"}},
    )
    def get(self, request: Request) -> Response:
        from apps.notifications.models import Notification

        # Explicit organization: tenant scoping is only switched on inside the
        # tenant viewsets, and a plain APIView that leans on it returns every
        # workspace's rows.
        mine = Notification.objects.filter(
            organization=request.organization, user=request.user, in_app=True
        )
        rows = mine
        if str(request.query_params.get("unread", "")).lower() in {"1", "true"}:
            rows = rows.filter(read_at__isnull=True)
        unread = mine.filter(read_at__isnull=True).count()
        # Newest 50. A bell is not an archive; older items stay in the table.
        return Response({"unread": unread, "results": [_notification_json(r) for r in rows[:50]]})


class NotificationReadView(APIView):
    """Mark one notification, or all of them, read."""

    permission_classes = [IsAuthenticated, RequireOrganization]

    @extend_schema(request=None, responses={200: {"type": "object"}})
    def post(self, request: Request, public_id: str | None = None) -> Response:
        from django.utils import timezone

        from apps.notifications.models import Notification

        owned = Notification.objects.filter(organization=request.organization, user=request.user)
        rows = owned.filter(read_at__isnull=True)
        if public_id is not None:
            rows = rows.filter(public_id=public_id)
        updated = rows.update(read_at=timezone.now())
        if (
            public_id is not None
            and updated == 0
            and not owned.filter(public_id=public_id).exists()
        ):
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"marked_read": updated})


class NotificationPreferencesView(APIView):
    """Which kinds this person hears about, and where."""

    permission_classes = [IsAuthenticated, RequireOrganization]

    def _current(self, request: Request) -> list[dict[str, Any]]:
        from apps.notifications.models import DEFAULT_EMAIL, Kind, NotificationPreference

        saved = {
            p.kind: p
            for p in NotificationPreference.objects.filter(
                organization=request.organization, user=request.user
            )
        }
        out = []
        for kind in Kind:
            pref = saved.get(kind.value)
            out.append(
                {
                    "kind": kind.value,
                    "label": str(kind.label),
                    "in_app": pref.in_app if pref else True,
                    "email": pref.email if pref else DEFAULT_EMAIL.get(kind.value, False),
                }
            )
        return out

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        return Response({"preferences": self._current(request)})

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def put(self, request: Request) -> Response:
        from apps.notifications.models import Kind, NotificationPreference

        items = request.data.get("preferences")
        if not isinstance(items, list):
            return Response(
                {"detail": 'Send {"preferences": [{kind, in_app, email}, ...]}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        for item in items:
            if not isinstance(item, dict) or item.get("kind") not in Kind.values:
                return Response(
                    {"detail": "Unknown notification kind."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not all(isinstance(item.get(k), bool) for k in ("in_app", "email")):
                return Response(
                    {"detail": "in_app and email must be true or false."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        for item in items:
            NotificationPreference.objects.update_or_create(
                organization=request.organization,
                user=request.user,
                kind=item["kind"],
                defaults={"in_app": item["in_app"], "email": item["email"]},
            )
        return Response({"preferences": self._current(request)})


# --------------------------------------------------------------------------- #
# Data rights (PRD sections 120-122)
# --------------------------------------------------------------------------- #


def _export_json(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.public_id),
        "status": row.status,
        "size_bytes": row.size_bytes,
        "counts": row.counts,
        "error": row.error,
        "created_at": row.created_at.isoformat(),
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "downloadable": row.status == "ready",
    }


class DataExportListView(APIView):
    """Ask for a copy of the organization's data, and see the copies that exist."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.EXPORT_CREATE

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        from apps.datarights.export import EXCLUDED
        from apps.datarights.models import DataExport

        rows = DataExport.objects.filter(organization=request.organization)[:20]
        return Response({"results": [_export_json(r) for r in rows], "not_included": EXCLUDED})

    @extend_schema(request=None, responses={202: {"type": "object"}})
    def post(self, request: Request) -> Response:
        from django.db import transaction

        from apps.datarights.models import DataExport, ExportStatus
        from apps.datarights.tasks import run_export

        # One at a time: two simultaneous exports of a large workspace is the
        # same work twice and a very large storage bill for the second.
        live = DataExport.objects.filter(
            organization=request.organization,
            status__in=[ExportStatus.QUEUED, ExportStatus.RUNNING],
        ).first()
        if live is not None:
            return Response(_export_json(live), status=status.HTTP_200_OK)

        row = DataExport.objects.create(
            organization=request.organization, requested_by=request.user
        )
        transaction.on_commit(lambda: run_export.delay(row.pk))
        row.refresh_from_db()
        return Response(_export_json(row), status=status.HTTP_202_ACCEPTED)


class DataExportDownloadView(APIView):
    """The file itself, through the API so the caller's role is checked.

    Never a public URL: an export is everything a customer has.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.EXPORT_CREATE

    @extend_schema(responses={200: OpenApiResponse(description="A ZIP file")})
    def get(self, request: Request, public_id: str):
        from django.core.files.storage import default_storage
        from django.http import FileResponse

        from apps.datarights.models import DataExport, ExportStatus

        row = DataExport.objects.filter(
            organization=request.organization, public_id=public_id
        ).first()
        if row is None or row.status != ExportStatus.READY or not row.storage_key:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return FileResponse(
            default_storage.open(row.storage_key, "rb"),
            as_attachment=True,
            filename=f"bridgga-export-{row.created_at:%Y%m%d}.zip",
            content_type="application/zip",
        )


class OrganizationDeletionView(APIView):
    """Schedule, see and cancel deleting the whole workspace.

    Anyone who can see the organization can see that a deletion is scheduled,
    because a teammate finding out on the day it happens is the worst version.
    Asking for it, or cancelling it, is the owner's.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ORG_VIEW
    write_capability = Capability.ORG_DELETE

    def _current(self, request: Request) -> dict[str, Any]:
        from apps.datarights.models import DeletionRequest, DeletionStatus

        row = DeletionRequest.objects.filter(
            organization=request.organization, status=DeletionStatus.PENDING
        ).first()
        if row is None:
            return {"scheduled": False}
        return {
            "scheduled": True,
            "execute_after": row.execute_after.isoformat(),
            "requested_by": row.requested_by_email,
        }

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        return Response(self._current(request))

    @extend_schema(request=OpenApiTypes.OBJECT, responses={202: {"type": "object"}})
    def post(self, request: Request) -> Response:
        from apps.datarights import deletion

        try:
            deletion.request_deletion(
                organization=request.organization,
                by=request.user,
                confirm_name=str(request.data.get("confirm_name", "")),
            )
        except deletion.DeletionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self._current(request), status=status.HTTP_202_ACCEPTED)

    @extend_schema(responses={200: {"type": "object"}})
    def delete(self, request: Request) -> Response:
        from apps.datarights import deletion

        deletion.cancel_deletion(organization=request.organization)
        return Response(self._current(request))


class AccountDeletionView(APIView):
    """Close the signed-in person's own login. Needs no organization."""

    permission_classes = [IsAuthenticated]

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        from django.contrib.auth import logout

        from apps.datarights import deletion

        try:
            deletion.delete_account(
                user=request.user, confirm_email=str(request.data.get("confirm_email", ""))
            )
        except deletion.DeletionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        logout(request._request)
        return Response({"deleted": True})


# --------------------------------------------------------------------------- #
# Billing (PRD sections 67-68)
# --------------------------------------------------------------------------- #


def _money(minor: int, currency: str) -> dict[str, Any]:
    return {"amount_minor": int(minor), "currency": currency}


def _payment_json(p: Any) -> dict[str, Any]:
    return {
        "id": str(p.public_id),
        "kind": p.kind,
        "status": p.status,
        "plan": p.plan.name,
        "description": p.description,
        **_money(p.amount_minor, p.currency),
        "created_at": p.created_at.isoformat(),
        "paid_at": p.paid_at.isoformat() if p.paid_at else None,
        "receipt_number": p.receipt_number,
        "failure_reason": p.failure_reason,
        # Only a payment still waiting for money has a link worth showing.
        "pay_url": p.checkout_url if p.status == "pending" else "",
    }


class BillingOverviewView(APIView):
    """Everything the billing page needs, in one read."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_VIEW

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        from django.utils import timezone

        from apps.billing import payments
        from apps.billing.models import Payment, Plan
        from apps.billing.providers.registry import payments_enabled

        organization = request.organization
        subscription = payments.current_subscription(organization)
        profile = payments.profile_for(organization)
        now = timezone.now()

        plans = []
        for plan in Plan.objects.filter(is_public=True):
            row = {
                "tier": plan.tier,
                "name": plan.name,
                "description": plan.description,
                **_money(plan.monthly_price_minor, plan.currency),
                "included_credits": plan.included_credits,
                "max_seats": plan.max_seats,
                "max_workspaces": plan.max_workspaces,
                "max_websites": plan.max_websites,
                "max_prospects_per_month": plan.max_prospects_per_month,
                "ai_monthly_cap_minor": plan.ai_monthly_cap_minor,
                "action": "unavailable",
                "due_now_minor": None,
            }
            if subscription is not None:
                current_price = subscription.plan.monthly_price_minor
                if plan.pk == subscription.plan_id:
                    row["action"] = "current"
                elif plan.monthly_price_minor > current_price:
                    row["action"] = "upgrade"
                    row["due_now_minor"] = payments.proration(
                        subscription=subscription, target=plan, now=now
                    )[0]
                else:
                    row["action"] = "downgrade"
            plans.append(row)

        sub_json = None
        if subscription is not None:
            sub_json = {
                "plan": subscription.plan.tier,
                "plan_name": subscription.plan.name,
                "status": subscription.status,
                "current_period_end": subscription.current_period_end.isoformat()
                if subscription.current_period_end
                else None,
                "cancel_at_period_end": subscription.cancel_at_period_end,
                "pending_plan": subscription.pending_plan.name
                if subscription.pending_plan
                else None,
                "grace_ends_at": subscription.grace_ends_at.isoformat()
                if subscription.grace_ends_at
                else None,
            }

        history = Payment.objects.filter(organization=organization).select_related("plan")[:24]
        return Response(
            {
                "payments_enabled": payments_enabled(),
                "subscription": sub_json,
                "card": {
                    "brand": profile.card_brand,
                    "last4": profile.card_last4,
                    "exp_month": profile.card_exp_month,
                    "exp_year": profile.card_exp_year,
                }
                if profile.card_last4
                else None,
                "profile": {
                    "legal_name": profile.legal_name,
                    "billing_email": profile.billing_email,
                    "tax_id": profile.tax_id,
                    "address": profile.address,
                    "country": profile.country,
                },
                "plans": plans,
                "payments": [_payment_json(p) for p in history],
                "notes": [
                    "Prices are in US dollars and charged by card.",
                    "Receipts are references for your records, not tax invoices for any "
                    "particular country. Tax is not calculated.",
                ],
            }
        )


class BillingChangePlanView(APIView):
    """Choose a plan: pay now to move up, or schedule a move down."""

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_MANAGE

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        from apps.billing import payments
        from apps.billing.models import Plan
        from apps.billing.providers.base import BillingNotConfigured

        plan = Plan.objects.filter(tier=str(request.data.get("plan", "")), is_public=True).first()
        if plan is None:
            return Response({"detail": "Unknown plan."}, status=status.HTTP_400_BAD_REQUEST)
        subscription = payments.current_subscription(request.organization)
        if subscription is None:
            return Response(
                {"detail": "This workspace has no subscription yet."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            if plan.monthly_price_minor < subscription.plan.monthly_price_minor:
                payments.schedule_change(subscription=subscription, target=plan)
                return Response({"scheduled": True, "takes_effect": "at the end of this period"})
            payment = payments.start_checkout(
                organization=request.organization, user=request.user, target=plan
            )
        except BillingNotConfigured as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except payments.BillingError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {
                "scheduled": False,
                "checkout_url": payment.checkout_url,
                **_money(payment.amount_minor, payment.currency),
            }
        )


class BillingCancelView(APIView):
    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_MANAGE

    @extend_schema(request=None, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        from apps.billing import payments

        subscription = payments.current_subscription(request.organization)
        if subscription is None:
            return Response({"detail": "No subscription."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            payments.cancel(subscription=subscription)
        except payments.BillingError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"cancel_at_period_end": True})

    @extend_schema(request=None, responses={200: {"type": "object"}})
    def delete(self, request: Request) -> Response:
        from apps.billing import payments

        subscription = payments.current_subscription(request.organization)
        if subscription is None:
            return Response({"detail": "No subscription."}, status=status.HTTP_400_BAD_REQUEST)
        payments.resume(subscription=subscription)
        return Response({"cancel_at_period_end": False})


class BillingProfileView(APIView):
    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.BILLING_VIEW
    write_capability = Capability.BILLING_MANAGE

    FIELDS = {"legal_name": 200, "billing_email": 254, "tax_id": 64, "address": 300, "country": 2}

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def patch(self, request: Request) -> Response:
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.core.validators import validate_email

        from apps.billing import payments

        profile = payments.profile_for(request.organization)
        changed = []
        for field, limit in self.FIELDS.items():
            if field not in request.data:
                continue
            value = str(request.data.get(field) or "").strip()
            if len(value) > limit:
                raise ValidationError({field: f"At most {limit} characters."})
            if field == "billing_email" and value:
                try:
                    validate_email(value)
                except DjangoValidationError as exc:
                    raise ValidationError({field: "Not a valid email address."}) from exc
            setattr(profile, field, value.upper() if field == "country" else value)
            changed.append(field)
        if changed:
            profile.save(update_fields=[*changed, "updated_at"])
        return Response({f: getattr(profile, f) for f in self.FIELDS})


@method_decorator(csrf_exempt, name="dispatch")
class BillingWebhookView(APIView):
    """Payment events from Bachs.

    Public by necessity, so the signature is the whole defence, and the
    refusals are all alike: nothing here says whether a header, a timestamp or
    a signature was the problem. A duplicate is answered 200 because the
    provider retries everything else.
    """

    authentication_classes: list[Any] = []
    permission_classes: list[Any] = []
    throttle_classes = [AnonBurstThrottle]

    @extend_schema(
        request={"application/json": {"type": "object"}}, responses={200: {"type": "object"}}
    )
    def post(self, request: Request) -> Response:
        from apps.billing import webhooks
        from apps.billing.providers.base import BillingNotConfigured
        from apps.billing.providers.registry import get_provider

        refusal = Response({"detail": "Rejected."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            provider = get_provider()
            event = provider.verify_webhook(
                body=request.body or b"", headers=dict(request.headers.items())
            )
        except (BillingNotConfigured, ValueError):
            return refusal
        outcome = webhooks.process(event)
        return Response({"received": True, "outcome": outcome})


# --------------------------------------------------------------------------- #
# Growth advisor (PRD section 48)
# --------------------------------------------------------------------------- #


def _advisor_json(report: Any, *, saved_copy: bool = False) -> dict[str, Any]:
    return {
        "id": str(report.public_id),
        "created_at": report.created_at.isoformat(),
        "saved_copy": saved_copy,
        "mode": report.mode,
        "summary": report.summary,
        "findings": report.findings,
        "recommendations": report.recommendations,
        "insufficient": report.insufficient,
        "not_assessed": report.not_assessed,
        "facts": report.facts,
        "ai_used": report.ai_used,
        "ai_note": report.ai_note,
    }


class AdvisorReportView(APIView):
    """'Why aren't I getting customers?' (section 48).

    ``GET`` returns the last report, if any, without computing or spending
    anything. ``POST`` builds a fresh one: findings from the workspace's own
    numbers, plus optionally a model's wording. An unchanged workspace gets
    its saved report back at no cost.
    """

    permission_classes = [RequireOrganization, HasCapability]
    required_capability = Capability.ANALYTICS_VIEW
    # Building a report can spend the workspace's AI budget, so it needs more
    # than the right to look at numbers.
    write_capability = Capability.CAMPAIGN_MANAGE

    @extend_schema(responses={200: {"type": "object"}})
    def get(self, request: Request) -> Response:
        from apps.advisor.models import AdvisorReport

        latest = AdvisorReport.objects.filter(organization=request.organization).first()
        return Response({"report": _advisor_json(latest, saved_copy=True) if latest else None})

    @extend_schema(request=OpenApiTypes.OBJECT, responses={200: {"type": "object"}})
    def post(self, request: Request) -> Response:
        from apps.advisor import agent

        report, saved_copy = agent.ask(
            organization=request.organization,
            user=request.user,
            refresh=bool(request.data.get("refresh", False)),
        )
        return Response({"report": _advisor_json(report, saved_copy=saved_copy)})
