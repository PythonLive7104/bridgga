"""v1 URL routing.

Resource ids in paths are always UUID ``public_id`` values.

Routes carry **no trailing slash**. Next.js normalises a trailing slash away
before it applies a rewrite, so slash-terminated DRF routes end in a redirect
loop behind the proxy: Next forwards ``/api/v1/me``, Django's ``APPEND_SLASH``
answers ``301 -> /api/v1/me/``, and Next strips it again. Dropping the slash
also matches allauth's headless routes, so the whole API surface is consistent.
"""

from __future__ import annotations

from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.api.v1 import views

router = DefaultRouter(trailing_slash=False)
router.register("organizations", views.OrganizationViewSet, basename="organization")
router.register("workspaces", views.WorkspaceViewSet, basename="workspace")
router.register("members", views.MembershipViewSet, basename="membership")
router.register("invitations", views.InvitationViewSet, basename="invitation")
router.register("audit-logs", views.AuditLogViewSet, basename="auditlog")
router.register("billing/credits", views.CreditLedgerViewSet, basename="creditentry")
router.register("intelligence/snapshots", views.WebsiteSnapshotViewSet, basename="websitesnapshot")
router.register("intelligence/icps", views.ICPViewSet, basename="icp")
router.register("intelligence/countries", views.CountryProfileViewSet, basename="countryprofile")
router.register(
    "intelligence/markets", views.MarketRecommendationViewSet, basename="marketrecommendation"
)
router.register("leads/imports", views.ImportJobViewSet, basename="importjob")
router.register("leads/discovery", views.DiscoveryViewSet, basename="discoveryrun")
router.register("leads/needs", views.NeedSearchViewSet, basename="needsearch")
router.register("prospects", views.ProspectViewSet, basename="prospect")
router.register("signals", views.SignalViewSet, basename="leadsignal")
router.register("saved-searches", views.SavedSearchViewSet, basename="savedsearch")
router.register("compliance/suppressions", views.SuppressionViewSet, basename="suppressionentry")
router.register("compliance/policies", views.RegionalPolicyViewSet, basename="regionalpolicy")
router.register("compliance/abuse-findings", views.AbuseFindingViewSet, basename="abusefinding")
router.register("messaging/mailboxes", views.MailboxViewSet, basename="mailboxconnection")
router.register("campaigns", views.CampaignViewSet, basename="campaign")
router.register("campaign-messages", views.CampaignMessageViewSet, basename="campaignmessage")
router.register("campaigns-segments", views.SegmentViewSet, basename="segment")
router.register("campaigns-offers", views.OfferViewSet, basename="offer")
router.register("conversations", views.ConversationViewSet, basename="conversation")
router.register("pipelines", views.PipelineViewSet, basename="pipeline")
router.register("opportunities", views.OpportunityViewSet, basename="opportunity")
router.register("tasks", views.TaskViewSet, basename="task")
router.register("meetings/links", views.BookingLinkViewSet, basename="bookinglink")
router.register(
    "meetings/calendars", views.CalendarConnectionViewSet, basename="calendarconnection"
)
router.register("meetings", views.MeetingViewSet, basename="meeting")
router.register("customers", views.CustomerViewSet, basename="customer")
router.register("deals", views.DealViewSet, basename="deal")

WEBHOOK_PATHS = [
    # Public and unauthenticated by necessity: a provider cannot hold a
    # session. The signature in apps.messaging.webhooks is what authenticates
    # a request, and the token identifies which mailbox it is for.
    path(
        "webhooks/<str:provider>/<str:token>",
        views.ProviderWebhookView.as_view(),
        name="provider-webhook",
    ),
    # Separate path from the delivery webhook above: a provider posts
    # delivery events and forwarded replies to different URLs, and reading a
    # reply out of a bounce payload would be guesswork.
    # Section 46's question in one request: which campaigns are generating
    # money. Not a viewset, because the answer is one table whose parts
    # only mean anything read together.
    path("revenue/report", views.RevenueReportView.as_view(), name="revenue-report"),
    # Section 116's dashboard, section 47's metric list, and one metric over
    # time. Not viewsets: each answer is one ordered payload whose parts only
    # mean anything read together.
    # Gate U: a workspace has to be able to see the cap that can refuse
    # its work, and somebody with billing rights has to be able to raise it.
    path("billing/ai-budget", views.AIBudgetView.as_view(), name="ai-budget"),
    # Sections 121 and 122: take your data with you, or have it removed.
    path("data/exports", views.DataExportListView.as_view(), name="data-exports"),
    path(
        "data/exports/<uuid:public_id>/download",
        views.DataExportDownloadView.as_view(),
        name="data-export-download",
    ),
    path("data/deletion", views.OrganizationDeletionView.as_view(), name="data-deletion"),
    path("account/deletion", views.AccountDeletionView.as_view(), name="account-deletion"),
    # Section 48: the growth advisor. GET reads the saved report, POST builds one.
    path("advisor/report", views.AdvisorReportView.as_view(), name="advisor-report"),
    # Section 73. Per person: every row is addressed to whoever is asking.
    path("notifications", views.NotificationListView.as_view(), name="notifications"),
    path(
        "notifications/read-all",
        views.NotificationReadView.as_view(),
        name="notifications-read-all",
    ),
    path(
        "notifications/preferences",
        views.NotificationPreferencesView.as_view(),
        name="notification-preferences",
    ),
    path(
        "notifications/<uuid:public_id>/read",
        views.NotificationReadView.as_view(),
        name="notification-read",
    ),
    path("analytics/dashboard", views.DashboardView.as_view(), name="analytics-dashboard"),
    path("analytics/metrics", views.MetricsView.as_view(), name="analytics-metrics"),
    path("analytics/series", views.MetricSeriesView.as_view(), name="analytics-series"),
    # A booking pushed by Calendly or Cal.com. Its own path for the same
    # reason the delivery and reply webhooks have separate ones: reading a
    # booking out of a bounce payload would be guesswork.
    path(
        "meetings/webhooks/<str:provider>/<str:token>",
        views.MeetingWebhookView.as_view(),
        name="meeting-webhook",
    ),
    # The booking page a stranger opens. Unauthenticated by necessity --
    # the whole point is a link somebody who has never heard of this
    # product can follow.
    path(
        "meetings/book/<slug:slug>",
        views.PublicBookingView.as_view(),
        name="public-booking",
    ),
    path(
        "inbound/<str:provider>/<str:token>",
        views.InboundWebhookView.as_view(),
        name="inbound-webhook",
    ),
]

CAMPAIGN_PLANNER_PATHS = [
    # Two steps on purpose (PRD section 37): the first drafts and creates
    # nothing, the second accepts an edited plan into a draft campaign.
    path("campaigns/plan", views.CampaignPlannerView.as_view(), name="campaign-plan"),
    path(
        "campaigns/plan/accept",
        views.CampaignPlanAcceptView.as_view(),
        name="campaign-plan-accept",
    ),
]

urlpatterns = [
    path("me", views.MeView.as_view(), name="me"),
    # Before the router for the same reason as the invitation route below:
    # otherwise "plan" is matched as a campaign's public_id.
    *CAMPAIGN_PLANNER_PATHS,
    *WEBHOOK_PATHS,
    # Declared before the router so "accept" is not matched as a public_id.
    path(
        "invitations/accept",
        views.InvitationAcceptView.as_view(),
        name="invitation-accept",
    ),
    # A singleton: an organization has exactly one understanding of itself, so
    # the action routes sit beside it rather than under a collection id.
    path("intelligence/websites", views.WebsiteListView.as_view(), name="websites"),
    path(
        "intelligence/websites/<uuid:website_id>",
        views.WebsiteDetailView.as_view(),
        name="website-detail",
    ),
    path(
        "intelligence/company-profile",
        views.CompanyProfileView.as_view(),
        name="company-profile",
    ),
    path(
        "intelligence/company-profile/analyze",
        views.CompanyProfileAnalyzeView.as_view(),
        name="company-profile-analyze",
    ),
    path(
        "intelligence/company-profile/reset",
        views.CompanyProfileResetView.as_view(),
        name="company-profile-reset",
    ),
    path(
        "intelligence/company-profile/confirm",
        views.CompanyProfileConfirmView.as_view(),
        name="company-profile-confirm",
    ),
    # Free tools (PRD section 17). Open to anyone, throttled by IP, and the
    # same endpoint serves the in-product feature for a signed-in caller.
    path("tools/website-audit", views.WebsiteAuditView.as_view(), name="website-audit"),
    path(
        "tools/website-audit/<uuid:public_id>",
        views.WebsiteAuditDetailView.as_view(),
        name="website-audit-detail",
    ),
    # A singleton: one scoring weighting per organization (PRD section 32).
    path("scoring/profile", views.ScoringProfileView.as_view(), name="scoring-profile"),
    # Where a customer has got to in the section 25 path. Derived from the
    # records, so it cannot go stale.
    # Reached from an email client by somebody who is not signed in. The
    # signed token is the whole of the authorisation (PRD section 63).
    path("unsubscribe/<str:token>", views.UnsubscribeView.as_view(), name="unsubscribe"),
    # Reply to a job post as a freelancer (spends money; nothing is sent).
    path("freelancer/pitch", views.FreelancerPitchView.as_view(), name="freelancer-pitch"),
    # What the AI sales agent is doing and what it may do (PRD section 41).
    path("agent/overview", views.AgentOverviewView.as_view(), name="agent-overview"),
    # Open: the pricing page reads the same rows billing charges from.
    path("public/plans", views.PublicPlansView.as_view(), name="public-plans"),
    # Connecting Gmail and Microsoft 365. The callback is open: the signed,
    # single-use state is its authorisation (PRD section 39).
    path("messaging/oauth", views.MailboxOAuthStartView.as_view(), name="mailbox-oauth"),
    path(
        "messaging/oauth/callback",
        views.MailboxOAuthCallbackView.as_view(),
        name="mailbox-oauth-callback",
    ),
    # Reads public DNS only, so it needs no mailbox and holds no
    # credential (PRD section 39).
    path("messaging/domain-check", views.DomainCheckView.as_view(), name="domain-check"),
    path("onboarding", views.OnboardingView.as_view(), name="onboarding"),
    path("billing/subscription", views.SubscriptionView.as_view(), name="subscription"),
    # Section 67: paying. The webhook is public and signed; the rest need billing rights.
    path("billing/overview", views.BillingOverviewView.as_view(), name="billing-overview"),
    path("billing/change-plan", views.BillingChangePlanView.as_view(), name="billing-change-plan"),
    path("billing/cancel", views.BillingCancelView.as_view(), name="billing-cancel"),
    path("billing/profile", views.BillingProfileView.as_view(), name="billing-profile"),
    path(
        "billing/webhooks/bachs", views.BillingWebhookView.as_view(), name="billing-webhook-bachs"
    ),
    path("billing/balance", views.CreditBalanceView.as_view(), name="credit-balance"),
    *router.urls,
]
