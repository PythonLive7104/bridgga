/**
 * Hand-written mirrors of the API payloads used by the app shell.
 *
 * Everything beyond these is generated from the backend's OpenAPI schema via
 * `npm run api:generate`, so the two cannot drift. These few are written out
 * because the app shell needs them before the generator has run on a fresh
 * checkout.
 */

export interface User {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  locale: string;
  timezone: string;
  date_joined: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  country: string;
  default_currency: string;
  timezone: string;
  website: string;
  created_at: string;
}

export type Role = "owner" | "admin" | "manager" | "sales_rep" | "viewer";

export interface MembershipSummary {
  organization: Organization;
  role: Role;
  capabilities: string[];
}

export interface Me {
  user: User;
  memberships: MembershipSummary[];
  active_organization: Organization | null;
  active_role: Role | null;
  active_capabilities: string[];
}

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  is_default: boolean;
  country: string;
  timezone: string;
  created_at: string;
}

export type ProfileStatus = "draft" | "analyzing" | "ready" | "confirmed" | "failed";

export interface WebsiteSnapshotSummary {
  id: string;
  requested_url: string;
  final_url: string;
  status: string;
  status_code: number | null;
  error_reason: string;
  title: string;
  fetched_at: string | null;
}

export interface EvidenceItem {
  claim: string;
  source_type: string;
  source_url: string;
  quote: string;
  retrieved_at: string | null;
  confidence: string;
}

/** Per-field provenance: was it edited, and what did the agent say? */
export interface FieldMeta {
  edited: boolean;
  ai_value: string | string[] | null;
}

export interface CompanyProfile {
  id: string;
  website: string;
  company_name: string;
  one_line_summary: string;
  industry: string;
  business_model: string;
  value_proposition: string;
  pricing_summary: string;
  products: string[];
  target_customers: string[];
  use_cases: string[];
  pain_points_solved: string[];
  geographies: string[];
  buyer_personas: string[];
  competitors: string[];
  /** Written by the customer, never by an analysis. */
  seller_kind: "business" | "freelancer";
  freelancer_services: string[];
  freelancer_rate_note: string;
  freelancer_availability: string;
  freelancer_proof: { result: string; link: string }[];
  evidence: EvidenceItem[];
  unknowns: string[];
  confidence: string;
  status: ProfileStatus;
  analysis_error: string;
  prompt_pin: string;
  last_analyzed_at: string | null;
  confirmed_at: string | null;
  edited_fields: string[];
  sources: WebsiteSnapshotSummary[];
  fields_meta: Record<string, FieldMeta>;
  created_at: string;
  updated_at: string;
}

/** The fields the agent writes, and therefore the editable surface. */
export type CompanyProfileField =
  | "company_name"
  | "one_line_summary"
  | "industry"
  | "business_model"
  | "value_proposition"
  | "pricing_summary"
  | "products"
  | "target_customers"
  | "use_cases"
  | "pain_points_solved"
  | "geographies"
  | "buyer_personas"
  | "competitors";

/** The closed signal vocabulary (PRD section 33). Mirrors apps.ai.schemas.SignalType. */
export const SIGNAL_TYPES = [
  "funding",
  "hiring",
  "expansion",
  "acquisition",
  "new_office",
  "leadership_change",
  "new_pages",
  "product_launch",
  "pricing_change",
  "technology_change",
  "website_change",
  "advertising",
  "content_growth",
  "social_activity",
  "procurement",
  "other",
] as const;

export type SignalType = (typeof SIGNAL_TYPES)[number];

export interface PainSignal {
  type: SignalType;
  description: string;
  why_it_matters?: string;
}

export type ICPStatus = "draft" | "generating" | "ready" | "active" | "failed";

export interface ICP {
  id: string;
  name: string;
  industries: string[];
  countries: string[];
  employee_range: string;
  business_size: string;
  business_models: string[];
  technologies: string[];
  growth_stage: string;
  job_titles: string[];
  departments: string[];
  seniority: string[];
  responsibilities: string[];
  pain_signals: PainSignal[];
  rationale: string;
  evidence: EvidenceItem[];
  confidence: string;
  status: ICPStatus;
  generation_error: string;
  prompt_pin: string;
  is_active: boolean;
  edited_fields: string[];
  fields_meta: Record<string, FieldMeta>;
  created_at: string;
  updated_at: string;
}

export type ICPField =
  | "name"
  | "industries"
  | "countries"
  | "employee_range"
  | "business_size"
  | "business_models"
  | "technologies"
  | "growth_stage"
  | "job_titles"
  | "departments"
  | "seniority"
  | "responsibilities"
  | "pain_signals"
  | "rationale";

export interface CountryProfile {
  id: string;
  code: string;
  name: string;
  region: string;
  currency: string;
  languages: string[];
  timezones: string[];
  major_industries: string[];
  business_hubs: string[];
  channels: string[];
  communication_notes: string;
  data_protection_law: string;
  regulatory_notes: string;
  is_launch_market: boolean;
}

export type MarketFit = "high" | "medium_high" | "medium" | "low";

export interface MarketRecommendation {
  id: string;
  country: CountryProfile;
  fit: MarketFit;
  fit_label: string;
  score: number;
  rank: number;
  reasoning: string;
  /** Short verdict per PRD section 28 factor. */
  factors: Record<string, string>;
  recommended_channels: string[];
  cautions: string[];
  is_selected: boolean;
  prompt_pin: string;
  created_at: string;
  updated_at: string;
}

export interface ProspectContact {
  id: string;
  name: string;
  job_title: string;
  email: string;
  email_status: string;
  contactable: boolean;
}

/** One piece of support for a claim (PRD section 58). */
export interface SignalEvidence {
  claim: string;
  source_type: string;
  source_url: string;
  quote: string;
  retrieved_at: string | null;
  confidence: string;
  /** Present on score evidence; empty when the evidence is not from a signal. */
  signal_type?: string;
  strength?: number | null;
  icp_pain?: string;
}

/** The compact form shown on a prospect row. */
export interface ProspectSignal {
  id: string;
  signal_type: string;
  title: string;
  occurred_at: string | null;
  detected_at: string;
  expires_at: string;
  strength: number;
  decayed_strength: number;
  confidence: string;
  source: string;
  source_url: string;
  evidence_count: number;
}

/** A buying signal in full (PRD section 33). */
export interface LeadSignal {
  id: string;
  company: string;
  company_name: string;
  company_domain: string;
  signal_type: string;
  title: string;
  description: string;
  detector: string;
  strength: number;
  decayed_strength: number;
  freshness: number;
  confidence: string;
  occurred_at: string | null;
  detected_at: string;
  last_seen_at: string | null;
  expires_at: string;
  age_days: number;
  is_active: boolean;
  is_dismissed: boolean;
  dismiss_reason: string;
  source: string;
  source_url: string;
  evidence: SignalEvidence[];
}

export interface SignalSummary {
  types: { value: string; count: number }[];
  total: number;
}

export interface ProspectLead {
  id: string;
  status: string;
  score: number;
  /** Named by the server so the label and the badge colour cannot disagree. */
  band: string;
  /** How much of the weighting could actually be assessed (PRD section 119). */
  confidence: number | null;
  scored_at: string | null;
  owner: string | null;
  last_activity_at: string | null;
}

/** One of the section 32 components, as judged for one prospect. */
export interface ScoreComponentResult {
  component: string;
  label: string;
  weight: number;
  /** What it counted for once unassessable components were dropped. */
  effective_weight: number;
  value: number | null;
  points: number | null;
  available: boolean;
  reason: string;
  evidence: SignalEvidence[];
  detail: Record<string, unknown>;
}

/** The section 119 explainability payload for an opportunity score. */
export interface ScoreExplanation {
  recommendation: string;
  band: string;
  score: number;
  confidence: number;
  coverage: number;
  reason: string;
  evidence: SignalEvidence[];
  components: ScoreComponentResult[];
  not_assessed: { component: string; label: string; reason: string }[];
  assumptions: {
    weights: Record<string, number>;
    icp: { id: string; name: string } | null;
    selected_markets: string[];
    company_record_is_stale: boolean;
    editable_at: Record<string, string>;
  };
  scored_at: string;
  company?: { id: string; name: string };
  lead?: string | null;
  stored_score?: number | null;
}

export interface ScoringComponentWeight {
  component: string;
  label: string;
  weight: number;
  default: number;
}

export interface ScoringProfile {
  id: string;
  weights: Record<string, number>;
  components: ScoringComponentWeight[];
  is_customised: boolean;
  notes: string;
  updated_by_email: string | null;
  updated_at: string;
}

/** The section 35 explanation, as it appears on a prospect row. */
export interface ProspectReason {
  sentence: string;
  confidence: string;
  evidence_count: number;
  /** Why no sentence: set when the agent wrote one that failed verification. */
  rejected: string;
}

export interface PersonalizationPoint {
  point: string;
  why_it_lands: string;
  source_quote: string;
}

/** The sales brief for one prospect (PRD section 34). */
export interface ProspectResearch {
  id: string;
  company: string;
  company_name: string;
  icp_name: string | null;
  summary: string;
  why_they_may_buy: string[];
  likely_pain: string[];
  possible_use_case: string;
  suggested_approach: string;
  personalization_points: PersonalizationPoint[];
  decision_maker_titles: string[];
  reason_sentence: string;
  reason_observation: string;
  reason_implication: string;
  reason_evidence: SignalEvidence[];
  reason_confidence: string;
  reason_rejected: string;
  has_reason: boolean;
  evidence: SignalEvidence[];
  unknowns: string[];
  confidence: string;
  status: string;
  research_error: string;
  prompt_pin: string;
  researched_at: string | null;
  score_at_research: number | null;
  source_signal_count: number;
  edited_fields: string[];
  fields_meta: Record<string, { edited: boolean; ai_value: unknown }>;
}

/** One row of the prospect table (PRD section 117). */
export interface Prospect {
  id: string;
  name: string;
  domain: string;
  website: string;
  country: string;
  city: string;
  industry: string;
  employee_range: string;
  description: string;
  status: string;
  source: string;
  last_verified_at: string | null;
  is_stale: boolean;
  contact: ProspectContact | null;
  signals: ProspectSignal[];
  lead: ProspectLead | null;
  reason: ProspectReason | null;
}

export interface ProspectFacets {
  countries: { value: string; count: number }[];
  industries: { value: string; count: number }[];
  employee_ranges: { value: string; count: number }[];
  search_backend: string;
}

export interface SavedSearch {
  id: string;
  name: string;
  description: string;
  filters: Record<string, unknown>;
  is_shared: boolean;
  created_by_email: string | null;
  last_run_at: string | null;
  last_result_count: number;
  created_at: string;
}

/** One measured check from the website audit (PRD section 49). */
export interface WebsiteAuditCheck {
  id: string;
  dimension: string;
  passed: boolean;
  weight: number;
  detail: string;
  /** Populated only on a failure: what to do about it. */
  fix: string;
}

export interface WebsiteAuditRecommendation {
  title: string;
  detail: string;
  dimension: string;
  impact: string;
  effort: string;
}

export interface WebsiteAuditObservation {
  label: string;
  value: string;
  note: string;
}

export interface WebsiteAudit {
  id: string;
  url: string;
  final_url: string;
  domain: string;
  status: string;
  error_reason: string;
  overall_score: number;
  band: string;
  scores: Record<string, number>;
  checks: WebsiteAuditCheck[];
  failed_checks: WebsiteAuditCheck[];
  performance: WebsiteAuditObservation[];
  recommendations: WebsiteAuditRecommendation[];
  notes: Record<string, string>;
  what_they_sell: string;
  who_its_for: string;
  confidence: string;
  /** False when only the measured half ran; three dimensions are then absent. */
  judged: boolean;
  page_title: string;
  page_description: string;
  fetched_at: string | null;
  created_at: string;
}

/** One step of the section 25 path, as the server derives it. */
export interface OnboardingStep {
  key: string;
  label: string;
  /** done | current | todo | running | failed */
  state: string;
  detail: string;
}

export interface OnboardingState {
  steps: OnboardingStep[];
  current: string;
  complete: boolean;
  completed_at: string | null;
  /** The order is the server's to own, so the client never hardcodes it. */
  order: string[];
}

// --------------------------------------------------------------------------
// Campaigns (PRD section 36)
// --------------------------------------------------------------------------

export type CampaignStatus =
  "draft" | "scheduled" | "running" | "paused" | "completed" | "stopped";

export type ApprovalMode = "manual" | "review_first" | "automatic";

export type PersonalizeMode = "none" | "first_step" | "every_step";

export interface CampaignVariant {
  id: string;
  label: string;
  subject: string;
  body: string;
  is_active: boolean;
  problems: string[];
}

export interface SequenceStep {
  id: string;
  position: number;
  name: string;
  delay_days: number;
  delay_hours: number;
  subject: string;
  body: string;
  variants: CampaignVariant[];
  problems: string[];
}

export interface Campaign {
  id: string;
  name: string;
  status: CampaignStatus;
  channel: "email" | "whatsapp";
  icp_id: string | null;
  countries: string[];
  industries: string[];
  mailbox_ids: string[];
  approval_mode: ApprovalMode;
  review_first_count: number;
  personalize_mode: PersonalizeMode;
  daily_cap: number;
  stop_on_reply: boolean;
  starts_at: string | null;
  ends_at: string | null;
  steps: SequenceStep[];
  enrolled: number;
  problems: string[];
  can_launch: boolean;
  launched_at: string | null;
  launched_by_email: string | null;
  stopped_at: string | null;
  stop_reason: string;
  created_at: string;
}

/**
 * One thing to know before launching.
 *
 * `severity` is the whole point. `blocking` means the launch is refused by
 * the server, and the only way past it is to change the facts the note
 * describes -- there is no override, because the risk is not the customer's
 * alone. `warning` means it will probably go worse than expected, which is
 * their call to make.
 */
export interface PreLaunchNote {
  code: string;
  severity: "blocking" | "warning";
  message: string;
  count: number;
  fix: string;
}

export interface PreLaunchSample {
  to: string;
  subject: string;
  body: string;
  personalized: boolean;
  note: string;
  variant: string;
}

export interface PreLaunchPanel {
  audience: number;
  active: number;
  steps: number;
  /** The upper bound: `stop_on_reply` means the real number is lower. */
  max_messages: number;
  daily_capacity: number;
  days_to_first_pass: number;
  estimated_ai_cost_micro_usd: number;
  personalize_mode: PersonalizeMode;
  personalized_steps: number;
  notes: PreLaunchNote[];
  samples: PreLaunchSample[];
  can_launch: boolean;
}

export interface CampaignEnrollment {
  id: string;
  person_name: string;
  person_email: string;
  company_name: string | null;
  mailbox: string;
  segment_name: string | null;
  offer_name: string | null;
  status: string;
  last_position: number;
  enrolled_at: string;
  finished_at: string | null;
  stop_reason: string;
}

export interface CampaignMessage {
  id: string;
  to_address: string;
  subject: string;
  body: string;
  status: "awaiting_approval" | "planned" | "sent" | "failed" | "blocked" | "skipped";
  scheduled_for: string;
  step_position: number;
  variant_label: string | null;
  offer_name: string | null;
  segment_name: string | null;
  personalized: boolean;
  personalization_note: string;
  window_note: string;
  attempted_at: string | null;
  sent_at: string | null;
  error: string;
  blocked_reason: string;
  skip_reason: string;
}

export interface CampaignSegment {
  id: string;
  name: string;
  description: string;
  criteria: Record<string, unknown>;
  created_at: string;
}

export interface CampaignOffer {
  id: string;
  name: string;
  description: string;
  is_active: boolean;
  created_at: string;
}

// --------------------------------------------------------------------------
// Conversations and the unified inbox (PRD section 43)
// --------------------------------------------------------------------------

export type ConversationState =
  "awaiting_reply" | "needs_response" | "responded" | "closed";

export type MatchStrategy =
  "in_reply_to" | "references" | "subject_and_sender" | "sender_only" | "unmatched";

/**
 * Section 42's twelve labels. A reading of what somebody wrote, and nothing
 * more: the backend acts on facts and never on a label, so this drives how
 * the inbox is sorted and filtered and changes nothing else. See
 * docs/adr/0020.
 */
export type ReplyCategory =
  | "interested"
  | "meeting_request"
  | "question"
  | "objection"
  | "not_interested"
  | "unsubscribe"
  | "wrong_person"
  | "out_of_office"
  | "referral"
  | "spam"
  | "angry"
  | "unclear";

export type NextAction =
  | "reply"
  | "answer_question"
  | "propose_time"
  | "reroute"
  | "wait"
  | "close"
  | "needs_a_human";

export interface ConversationLatest {
  from_address: string;
  preview: string;
  is_human: boolean;
  auto_reply_kind: string;
  received_at: string;
  /** This message's own label, which is not always the thread's. */
  category: ReplyCategory | "";
  category_confidence: string;
  /**
   * False means nobody has looked yet; true with an empty `category` means
   * the attempt failed. Two different facts, and a screen that showed them
   * the same way would hide a stuck queue for a week.
   */
  classification_attempted: boolean;
}

export interface Conversation {
  id: string;
  person_name: string | null;
  person_email: string | null;
  company_name: string | null;
  campaign_name: string | null;
  mailbox: string;
  subject: string;
  state: ConversationState;
  matched_by: MatchStrategy | "";
  inbound_count: number;
  human_inbound_count: number;
  has_human_reply: boolean;
  first_sent_at: string | null;
  last_inbound_at: string | null;
  last_outbound_at: string | null;
  closed_at: string | null;
  owner_email: string | null;
  /** The label on this thread's newest classified reply (section 42). */
  latest_category: ReplyCategory | "";
  latest_category_at: string | null;
  latest: ConversationLatest | null;
  /** Section 43's panel. Written by an explicit POST, never by a page view. */
  ai_summary: string;
  ai_what_they_want: string;
  ai_sentiment: string;
  ai_next_action: NextAction | "";
  ai_next_action_why: string;
  /**
   * A draft for a person to read, edit and send themselves. Nothing in this
   * product sends it: section 8.4 keeps the human in the loop and section 41
   * puts autonomous replying behind an approved knowledge base and an audit
   * trail, which is Phase 7.
   */
  ai_draft_reply: string;
  /** Why there is no draft, when one was written and refused. */
  ai_draft_rejected: string;
  ai_commitments_avoided: string[];
  ai_unknowns: string[];
  ai_confidence: string;
  ai_briefed_at: string | null;
  brief_is_current: boolean;
  created_at: string;
}

export interface ThreadEntry {
  direction: "in" | "out";
  at: string;
  subject: string;
  text: string;
  is_human: boolean;
  auto_reply_kind: string;
  personalized: boolean;
  /**
   * Empty on everything we sent. A label is a reading of what somebody else
   * wrote, and putting one on our own message would be marking our own
   * homework.
   */
  category: ReplyCategory | "";
  category_confidence: string;
  category_reasoning: string;
}

/** What `POST /conversations/{id}/classify` returns. */
export interface ClassifiedReply {
  id: string;
  received_at: string;
  category: ReplyCategory;
  confidence: string;
  reasoning: string;
  suggested_next_step: string;
  /** `model`, or `auto_reply` / `empty` when the answer was free. */
  decided_by: string;
}

export interface ClassifyResult {
  classified: ClassifiedReply[];
  latest_category: ReplyCategory | "";
  latest_category_at: string | null;
  /**
   * Addresses suppressed because the classifier read a request to stop that
   * the deterministic detector did not match. Named rather than silent: a
   * suppression a model decided on is something an operator must be able to
   * see happening.
   */
  suppressed: string[];
  problems: string[];
}

/**
 * Section 43's CRM stage, which section 44's pipeline now supplies.
 *
 * `in_pipeline: false` means nobody has opened an opportunity with this
 * person -- a state somebody can act on, and deliberately different from the
 * old `stage: null` that meant the feature did not exist yet.
 *
 * The lead score is here too and is a different claim: the score is what the
 * product thinks of the prospect, the stage is what the salesperson decided.
 */
export interface ConversationCrm {
  in_pipeline: boolean;
  stage: string | null;
  stage_kind?: StageKind;
  pipeline: string | null;
  opportunity_id: string | null;
  is_qualified: boolean;
  was_ever_qualified?: boolean;
  is_open?: boolean;
  owner: string | null;
  stage_source: string;
  lead_status: string | null;
  opportunity_score: number | null;
  score_band: string | null;
  score_confidence: number | null;
}

export interface ConversationBrief {
  summary: string;
  what_they_want: string;
  sentiment: string;
  next_action: NextAction;
  why: string;
  draft_reply: string;
  commitments_avoided: string[];
  unknowns: string[];
  confidence: string;
}

export interface ConversationThread {
  conversation: Conversation;
  thread: ThreadEntry[];
  crm: ConversationCrm;
  brief: ConversationBrief | null;
  brief_is_current: boolean;
  draft_refused: string;
  briefed_at: string | null;
}

// --------------------------------------------------------------------------
// Pipeline (PRD section 44)
// --------------------------------------------------------------------------

/**
 * What arriving in a stage means for the deal.
 *
 * Nothing in this app decides what a stage means by reading its name -- a
 * customer renaming "Won" to "Signed" must not break anything -- so every
 * check goes through `kind` or `counts_as_qualified`. See docs/adr/0021.
 */
export type StageKind = "open" | "won" | "lost";

export type OpportunitySource = "reply" | "manual" | "import" | "referral";

export interface Stage {
  id: string;
  name: string;
  position: number;
  kind: StageKind;
  /** Whether reaching here makes the deal a qualified opportunity (§8.8). */
  counts_as_qualified: boolean;
  /** The team's own estimate, 0-100. Null where they have not set one. */
  win_probability: number | null;
  description: string;
  is_closed: boolean;
}

export interface Pipeline {
  id: string;
  name: string;
  description: string;
  is_default: boolean;
  is_archived: boolean;
  stages: Stage[];
  /**
   * False when no stage is marked as qualifying, which makes the qualified
   * count unavailable rather than zero. The screen has to say which.
   */
  qualifies_anywhere: boolean;
  created_at: string;
}

export interface Opportunity {
  id: string;
  title: string;
  stage_id: string;
  stage_name: string;
  stage_kind: StageKind;
  pipeline_id: string;
  pipeline_name: string;
  company_name: string;
  person_name: string | null;
  person_email: string | null;
  source: OpportunitySource;
  campaign_name: string | null;
  conversation_id: string | null;
  /** Minor units. Null means not sized yet, which is not zero. */
  value_minor: number | null;
  currency: string;
  expected_close_on: string | null;
  owner_email: string | null;
  qualified_at: string | null;
  closed_at: string | null;
  close_reason: string;
  last_activity_at: string | null;
  notes: string;
  is_open: boolean;
  is_won: boolean;
  is_lost: boolean;
  /** Ever reached a qualifying stage. No later move retracts it. */
  was_ever_qualified: boolean;
  /** Where the card sits today. A different question from the above. */
  is_qualified_now: boolean;
  days_in_stage: number | null;
  open_tasks: number;
  created_at: string;
}

/** One currency's worth of something. Never added across currencies. */
export interface Money {
  currency: string;
  minor: number;
}

export interface BoardStage extends Stage {
  count: number;
  value: Money[];
  /** Cards with no figure. Named rather than treated as worth nothing. */
  unsized: number;
  opportunities: Opportunity[];
}

export interface Board {
  pipeline: Pick<Pipeline, "id" | "name" | "description" | "is_default"> & {
    qualifies_anywhere: boolean;
  };
  stages: BoardStage[];
  totals: {
    open: number;
    qualified: number;
    value: Money[];
    unsized: number;
    /**
     * False when nothing open carries a figure. The honest display is then
     * "no deals sized" rather than a total of zero, which reads as a
     * pipeline worth nothing.
     */
    measures_value: boolean;
  };
}

export interface StageChange {
  id: string;
  from_stage_name: string | null;
  to_stage_name: string;
  /** Null means a machine did it -- only ever the first entry. */
  by_email: string | null;
  note: string;
  at: string;
}

export interface Task {
  id: string;
  title: string;
  details: string;
  due_on: string | null;
  assignee_email: string | null;
  opportunity_title: string | null;
  done_at: string | null;
  is_done: boolean;
  is_overdue: boolean;
  created_at: string;
}

// --------------------------------------------------------------------------
// Meetings (PRD section 45)
// --------------------------------------------------------------------------

export type CalendarProviderName =
  "none" | "google" | "microsoft" | "calendly" | "calcom";

export type MeetingStatusName =
  "scheduled" | "awaiting_outcome" | "held" | "no_show" | "cancelled" | "rescheduled";

export type MeetingSourceName =
  "native" | "calendly" | "calcom" | "google" | "microsoft" | "manual";

/** What a provider can do here, and what is missing where it cannot. */
export interface CalendarCapability {
  provider: CalendarProviderName;
  label: string;
  available: boolean;
  reads_busy_times: boolean;
  sends_bookings: boolean;
  how_to_connect: string;
  /** Named specifically when `available` is false. "Coming soon" is not an
   * explanation and invites the same question every week. */
  blocked_by: string;
}

export interface CalendarConnection {
  id: string;
  provider: CalendarProviderName;
  status: "pending" | "connected" | "error" | "paused";
  user_email: string;
  calendar_name: string;
  synced_at: string | null;
  last_error: string;
  is_usable: boolean;
  /** The field that matters: a connection that exists but has not synced
   * recently cannot be used to claim somebody is free. */
  is_fresh: boolean;
  needs_app_registration: boolean;
  webhook_url: string | null;
  created_at: string;
}

export interface BookingLink {
  id: string;
  title: string;
  slug: string;
  description: string;
  owner_email: string;
  mailbox_address: string | null;
  calendar_provider: CalendarProviderName | null;
  /** Whether the slots this link offers were checked against a diary. Every
   * surface that shows availability prints a different sentence for each. */
  checks_a_calendar: boolean;
  duration_minutes: number;
  buffer_minutes: number;
  min_notice_hours: number;
  max_days_ahead: number;
  timezone_name: string;
  available_days: number[];
  available_from: string;
  available_to: string;
  reminder_offsets: number[];
  location: string;
  is_active: boolean;
  public_path: string;
  created_at: string;
}

export interface Slot {
  starts_at: string;
  ends_at: string;
  local_date: string;
  local_time: string;
}

export interface AvailabilityResult {
  slots: Slot[];
  timezone: string;
  /** True only when a fresh calendar was actually consulted. */
  verified: boolean;
  /** One sentence a screen can print without overstating anything. */
  claim: string;
  /** Only on the organiser's own view. The public page does not get this:
   * "their calendar sync is broken" is not a stranger's business. */
  unverified_because?: string;
}

export interface Meeting {
  id: string;
  booking_link_title: string | null;
  organizer_email: string | null;
  guest_name: string;
  guest_email: string;
  guest_note: string;
  person_name: string | null;
  company_name: string | null;
  opportunity_id: string | null;
  opportunity_title: string | null;
  conversation_id: string | null;
  campaign_name: string | null;
  starts_at: string;
  ends_at: string;
  timezone_name: string;
  duration_minutes: number;
  location: string;
  status: MeetingStatusName;
  source: MeetingSourceName;
  /** Recorded when the booking was taken. It cannot be worked out later,
   * and it is what lets a double-booking be explained. */
  calendar_was_checked: boolean;
  outcome_set_at: string | null;
  outcome_note: string;
  /** False for a meeting whose time has passed that nobody has marked. */
  outcome_is_known: boolean;
  cancelled_at: string | null;
  cancel_reason: string;
  rescheduled_to_id: string | null;
  is_live: boolean;
  is_over: boolean;
  created_at: string;
}

export interface MeetingReminder {
  id: string;
  minutes_before: number;
  due_at: string;
  status: "pending" | "sent" | "blocked" | "failed" | "cancelled";
  sent_at: string | null;
  /** Why a blocked one was not sent. Surfaced, never swallowed. */
  detail: string;
}

/** What the public booking page returns to a stranger. */
export interface PublicBooking {
  title: string;
  description: string;
  duration_minutes: number;
  timezone: string;
  location: string;
  slots: Slot[];
  verified: boolean;
  claim: string;
}

// --------------------------------------------------------------------------
// Revenue (PRD sections 46 and 80)
// --------------------------------------------------------------------------

export interface Customer {
  id: string;
  company_name: string;
  status: "active" | "churned";
  became_customer_on: string;
  churned_on: string | null;
  churn_reason: string;
  owner_email: string | null;
  notes: string;
  is_active: boolean;
  deals: number;
  created_at: string;
}

export interface Deal {
  id: string;
  name: string;
  kind: "new" | "renewal" | "expansion";
  status: "active" | "completed" | "cancelled";
  company_name: string;
  customer_id: string;
  opportunity_id: string | null;
  /** What somebody hoped to sell. Returned beside the agreed amount so a
   * team can see how their forecasting is doing. */
  opportunity_estimate_minor: number | null;
  campaign_name: string | null;
  /** **Booked**, not received. Never added to `recognised`. */
  amount_minor: number;
  currency: string;
  /** Null for a one-off: it is not monthly recurring revenue. */
  monthly_minor: number | null;
  /** Money that actually moved against this deal, per currency. */
  recognised: Money[];
  signed_on: string;
  starts_on: string | null;
  ends_on: string | null;
  term_months: number | null;
  owner_email: string | null;
  notes: string;
  created_at: string;
}

export interface RevenueEventRow {
  id: string;
  deal_name: string;
  company_name: string;
  kind: "payment" | "invoiced" | "refund" | "credit";
  amount_minor: number;
  currency: string;
  occurred_at: string;
  reference: string;
  description: string;
  source: string;
  /** An invoice is a claim on somebody; cash is cash. Only recognised rows
   * may be summed into a revenue figure. */
  is_recognised: boolean;
  created_at: string;
}

export interface CampaignRevenue {
  campaign_id: string;
  campaign_name: string;
  booked: Money[];
  recognised: Money[];
  deals: number;
  customers: number;
}

/**
 * What a cost figure is made of.
 *
 * `complete` is always false and is not a placeholder: the platform cannot
 * see a customer's payroll, so nothing derived from what it does see is a
 * complete cost. Any screen showing a cost number must show `caveat` too.
 */
export interface CostBasis {
  includes: string[];
  excludes: string[];
  complete: boolean;
  caveat: string;
}

export interface RevenueReport {
  /** Named so nobody reads the figures as multi-touch when they are not. */
  model: string;
  campaigns: CampaignRevenue[];
  /** Deals whose chain back to a campaign is broken. A row, not a silence. */
  unattributed: CampaignRevenue;
  /** False whenever anything is unattributed. Read this before drawing a
   * pie chart of campaign revenue. */
  accounts_for_everything: boolean;
  totals: {
    booked: Money[];
    recognised: Money[];
    customers: number;
  };
  cost: {
    platform_spend: Money[];
    /** Not CAC. It omits every cost the platform cannot see. */
    spend_per_customer: Money[];
    /** Not ROI, and in the flattering direction. Keyed by currency. */
    return_on_platform_spend: Record<string, number>;
    basis: CostBasis;
  };
  customers: { active: number; churned: number };
}

export interface DealChain {
  deal_id: string;
  campaign_id: string;
  campaign_name: string;
  opportunity_id: string;
  conversation_id: string;
  meeting_id: string;
  attributed: boolean;
  /** Empty when the chain is whole. Named rather than a bare
   * "unattributed": no opportunity is a data-entry problem, no campaign is
   * a conversation that started another way. */
  broken_at: string;
}

// --------------------------------------------------------------------------
// Analytics (PRD sections 47, 89, 116 and 118)
// --------------------------------------------------------------------------

/**
 * What a reported number may claim.
 *
 * - `measured` — counted, and the number is what it says.
 * - `caveated` — computable but incomplete in a way that matters. `note`
 *   travels with it and must be shown.
 * - `unavailable` — no source. `value` is null and `note` says why. Never
 *   render this as a zero; they are opposite claims.
 */
export type MetricState = "measured" | "caveated" | "unavailable";

export interface Metric {
  key: string;
  label: string;
  group: "acquisition" | "engagement" | "sales" | "financial";
  state: MetricState;
  /** Null whenever the state is `unavailable`. */
  value: number | null;
  /** Per currency, never summed across them. */
  amounts: Money[];
  unit: string;
  /** Required whenever the state is not `measured`. */
  note: string;
}

export interface MetricsPayload {
  metrics: Metric[];
  groups: Record<string, Metric[]>;
  /** Shown as a block: "what we cannot tell you, and why". */
  unavailable: Metric[];
  since: string | null;
  until: string | null;
  /** What the product gives instead of section 47's `proposals`, which it
   * deliberately cannot compute (stage names belong to the customer). */
  pipeline_by_stage: {
    stage: string;
    kind: string;
    counts_as_qualified: boolean;
    open: number;
  }[];
  /** A floor, not LTV: most customers have not finished. */
  revenue_per_customer_so_far: Money[];
}

export type FunnelStepState = "reached" | "not_reached" | "unmeasurable";

export interface FunnelStep {
  key: string;
  label: string;
  state: FunnelStepState;
  /** What to do to reach it. Empty once reached. */
  how: string;
  /** Why it cannot be measured, where it cannot. */
  note: string;
  /** True when back-filled from a later step rather than observed. */
  inferred: boolean;
  path: string;
}

export interface FunnelPayload {
  steps: FunnelStep[];
  reached: number;
  /** Excludes the step nobody can ever reach, so "3 of 9" is honest. */
  measurable: number;
  next: FunnelStep | null;
  complete: boolean;
}

export interface DashboardPayload {
  /** Section 116's top row, in its order. Outcomes only. */
  headline: Metric[];
  funnel: FunnelPayload;
  best_campaigns: (CampaignRevenue & { accounts_for_everything: boolean })[];
  hot_opportunities: {
    id: string;
    title: string;
    company: string;
    stage: string;
    is_qualified: boolean;
    value_minor: number | null;
    currency: string;
    last_activity_at: string | null;
  }[];
  recent_conversations: {
    id: string;
    person: string;
    company: string | null;
    state: string;
    category: string;
    last_inbound_at: string | null;
  }[];
  tasks: {
    id: string;
    title: string;
    due_on: string | null;
    is_overdue: boolean;
    opportunity: string | null;
  }[];
  unavailable: Metric[];
}

export interface MetricSeries {
  metric: string;
  /** Days with no snapshot are absent, not zero. */
  points: {
    on_date: string;
    value: number | null;
    amount_minor: number | null;
    currency: string;
  }[];
  gaps_mean: string;
}

export interface AnalyticsTile {
  key: string;
  label: string;
  value: number | null;
  amounts: Money[];
  state: MetricState;
  note: string;
}

export interface CampaignAnalytics {
  campaign_id: string;
  campaign_name: string;
  /** Outcomes. Render before `diagnostics` — the order is the contract. */
  headline: AnalyticsTile[];
  /** Volume, delivery, replies. What you need to debug, not to optimise. */
  diagnostics: AnalyticsTile[];
  unavailable: AnalyticsTile[];
}

// --------------------------------------------------------------------------
// Mailboxes (PRD section 39) and the AI budget (Gate U)
// --------------------------------------------------------------------------

export type MailboxProviderName =
  "smtp" | "gmail" | "microsoft" | "resend" | "sendgrid" | "mailgun" | "postmark" | "ses";

export type MailboxStatusName = "pending" | "connected" | "error" | "paused";

/**
 * One finding from the sending-domain check.
 *
 * `status` is the honest part: `unknown` means the lookup did not answer,
 * which is not the same as `fail`. Telling somebody their SPF is broken when
 * the DNS query timed out sends them to rewrite a record that was fine.
 *
 * `fix` is only populated for `warn` and `fail` — there is nothing to fix
 * when a record passes.
 */
export interface DomainFinding {
  id: string;
  label: string;
  status: "pass" | "warn" | "fail" | "unknown";
  detail: string;
  fix: string;
  record: string;
}

export interface DomainReport {
  domain: string;
  provider: string;
  status: string;
  /** Every blocking record is in place. */
  ready_to_send: boolean;
  findings: DomainFinding[];
}

export interface Mailbox {
  id: string;
  provider: MailboxProviderName;
  email_address: string;
  display_name: string;
  reply_to: string;
  /** `connected` only once something proved it works (3.2's rule). */
  status: MailboxStatusName;
  last_error: string;
  verified_at: string | null;
  host: string;
  port: number | null;
  use_tls: boolean;
  username: string;
  /** Write-only going up; this says whether one is stored. */
  has_secret: boolean;
  domain: string;
  daily_limit: number;
  hourly_limit: number;
  warmup_started_on: string | null;
  allowance_today: number;
  is_warming_up: boolean;
  send_window_start: string;
  send_window_end: string;
  send_days: number[];
  timezone_name: string;
  can_send_now: boolean;
  sent_total: number;
  bounced_total: number;
  complained_total: number;
  bounce_rate: number;
  complaint_rate: number;
  /** Non-empty when the numbers above say something is going wrong. */
  reputation_warning: string;
  last_sent_at: string | null;
  domain_report: Partial<DomainReport>;
  domain_checked_at: string | null;
  /** Every record the domain needs is in place. */
  domain_ready: boolean;
  has_webhook_secret: boolean;
  /** Paste this into the provider's console. */
  webhook_url: string | null;
  last_event_at: string | null;
  created_at: string;
}

export interface AIBudget {
  allowed: boolean;
  /** False means no cap at all — a different claim from a very large one. */
  capped: boolean;
  cap_minor: number | null;
  spent_minor: number;
  remaining_minor: number | null;
  used_percent: number | null;
  period_start: string | null;
  period_end: string | null;
  message: string;
  /** Spend stops within one call of the cap, not exactly at it. */
  overshoot: string;
}
