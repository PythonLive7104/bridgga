"""Output schemas (PRD sections 58 and 119).

Every agent returns a Pydantic model, and the API constrains the model to it.
Two rules are enforced by the shape of these types rather than by convention:

* **A claim carries its evidence.** ``Evidence`` has a required source and a
  retrieval time. An agent that wants to assert something has to say where it
  came from, because PRD section 58 requires the platform to still produce the
  source URL and timestamp later.
* **Uncertainty is representable.** Every judgement has a ``confidence`` and
  fields are optional where the honest answer is "not stated". Without that,
  a model with nothing to go on will invent something to fill a required
  string, which is exactly the failure PRD section 57 forbids.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """Base for all agent output.

    ``extra="forbid"`` maps to ``additionalProperties: false`` in the generated
    JSON schema, which is what lets the API constrain the response exactly.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Evidence(StrictModel):
    """Where a claim came from."""

    claim: str = Field(description="The specific thing being asserted, in one sentence.")
    source_type: str = Field(
        description="What kind of source this is, e.g. website_page, careers_page, news."
    )
    source_url: str = Field(default="", description="URL the claim was read from, if any.")
    quote: str = Field(
        default="",
        max_length=500,
        description="Short verbatim excerpt supporting the claim. Empty if not quotable.",
    )
    retrieved_at: datetime | None = Field(default=None, description="When the source was fetched.")
    confidence: Confidence = Confidence.MEDIUM


class CompanyProfile(StrictModel):
    """AI understanding of a company from its website (PRD section 26).

    Every field is optional or defaulted because a thin website genuinely does
    not state most of this, and a required field is an invitation to fabricate.
    """

    company_name: str = ""
    one_line_summary: str = Field(default="", max_length=300)
    products: list[str] = Field(default_factory=list, max_length=20)
    industry: str = ""
    business_model: str = Field(
        default="", description="e.g. B2B SaaS subscription, marketplace, services retainer."
    )
    target_customers: list[str] = Field(default_factory=list, max_length=20)
    value_proposition: str = ""
    use_cases: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Concrete jobs customers use this for, as the source describes them.",
    )
    pain_points_solved: list[str] = Field(default_factory=list, max_length=20)
    pricing_summary: str = Field(default="", description="Empty if pricing is not published.")
    geographies: list[str] = Field(default_factory=list, max_length=30)
    buyer_personas: list[str] = Field(default_factory=list, max_length=15)
    competitors: list[str] = Field(default_factory=list, max_length=20)

    confidence: Confidence = Confidence.MEDIUM
    evidence: list[Evidence] = Field(default_factory=list, max_length=20)
    unknowns: list[str] = Field(
        default_factory=list,
        max_length=15,
        description="What the site did not say. Prefer listing a gap over guessing.",
    )


class BuyerProfile(StrictModel):
    job_titles: list[str] = Field(default_factory=list, max_length=15)
    departments: list[str] = Field(default_factory=list, max_length=10)
    seniority: list[str] = Field(default_factory=list, max_length=10)
    responsibilities: list[str] = Field(default_factory=list, max_length=15)


class SignalType(StrEnum):
    """The observable events the platform can actually detect (PRD section 33).

    A closed vocabulary, not free text, and that is the whole point. An ICP
    whose pain signals read "they seem to be growing" can never be matched
    against anything; one that names ``hiring`` is matched by the hiring
    detector the moment that detector exists. This enum is the join between
    what a customer says they are looking for and what the signal engine
    watches for.
    """

    # Corporate
    FUNDING = "funding"
    HIRING = "hiring"
    EXPANSION = "expansion"
    ACQUISITION = "acquisition"
    NEW_OFFICE = "new_office"
    LEADERSHIP_CHANGE = "leadership_change"
    # Website
    NEW_PAGES = "new_pages"
    PRODUCT_LAUNCH = "product_launch"
    PRICING_CHANGE = "pricing_change"
    TECHNOLOGY_CHANGE = "technology_change"
    WEBSITE_CHANGE = "website_change"
    # Marketing
    ADVERTISING = "advertising"
    CONTENT_GROWTH = "content_growth"
    SOCIAL_ACTIVITY = "social_activity"
    # Sales
    PROCUREMENT = "procurement"

    OTHER = "other"


class PainSignal(StrictModel):
    """One observable event that suggests a company needs this product."""

    type: SignalType
    description: str = Field(
        max_length=300,
        description="What specifically to look for, e.g. 'hiring fleet or logistics managers'.",
    )
    why_it_matters: str = Field(
        default="",
        max_length=300,
        description="Why this event implies a need for what the customer sells.",
    )


class InterpretedSignal(StrictModel):
    """One buying signal a model found in a change it was shown."""

    type: SignalType
    title: str = Field(
        max_length=200,
        description="What happened, in the words a salesperson would use. No preamble.",
    )
    why_it_matters: str = Field(
        default="",
        max_length=400,
        description="Why this is a reason to contact the company now.",
    )
    confidence: Confidence = Confidence.MEDIUM
    evidence: list[Evidence] = Field(
        default_factory=list,
        max_length=5,
        description="Quotes from the supplied change that support this signal.",
    )


class SignalInterpretation(StrictModel):
    """What changed on a website, characterised (PRD section 33).

    An empty ``signals`` list is the expected answer most of the time: sites
    change constantly and almost none of it is a reason to call. ``reasoning``
    is where the model says why it found nothing, which is what makes a quiet
    answer reviewable rather than indistinguishable from a failure.
    """

    signals: list[InterpretedSignal] = Field(default_factory=list, max_length=5)
    reasoning: str = Field(
        default="",
        max_length=600,
        description="Why these signals, or why none. One or two sentences.",
    )


class ICPDraft(StrictModel):
    """Generated ideal customer profile (PRD section 27)."""

    name: str = Field(default="", max_length=120)
    industries: list[str] = Field(default_factory=list, max_length=20)
    countries: list[str] = Field(default_factory=list, max_length=20)
    employee_range: str = Field(default="", description="e.g. 25-250")
    business_size: str = Field(
        default="", description="Estimated size band, e.g. SMB, mid-market, enterprise."
    )
    business_models: list[str] = Field(default_factory=list, max_length=10)
    technologies: list[str] = Field(default_factory=list, max_length=20)
    growth_stage: str = ""

    buyer: BuyerProfile = Field(default_factory=BuyerProfile)
    pain_signals: list[PainSignal] = Field(
        default_factory=list,
        max_length=20,
        description="Observable events suggesting a company needs this.",
    )

    rationale: str = Field(default="", description="Why this profile follows from the company.")
    confidence: Confidence = Confidence.MEDIUM
    evidence: list[Evidence] = Field(default_factory=list, max_length=20)


class MarketFitBand(StrEnum):
    """The bands PRD section 28 uses in its own worked example."""

    HIGH = "high"
    MEDIUM_HIGH = "medium_high"
    MEDIUM = "medium"
    LOW = "low"


class MarketFactors(StrictModel):
    """The nine factors PRD section 28 weighs, each as its own field.

    Named fields rather than a free-form mapping, for two reasons and one
    hard constraint.

    The constraint found the bug: OpenAI's structured output refuses a schema
    containing an open-ended object, so ``dict[str, str]`` is rejected at the
    API with a 400 before the model ever runs. Every test passed, because the
    stub provider does not validate schemas -- only a live call could find
    it. A free-form mapping is unusable here whatever else it has going for
    it.

    The reasons it is better anyway: the vocabulary closes, so a factor cannot
    be silently renamed or dropped between runs, and the interface can label
    each one without guessing at keys.
    """

    product_fit: str = ""
    company_density: str = ""
    industry_density: str = ""
    estimated_demand: str = ""
    competition: str = ""
    communication: str = ""
    regulatory: str = ""
    language: str = ""
    purchasing_power: str = ""


class MarketRecommendation(StrictModel):
    """One country, judged for one company (PRD section 28)."""

    country_code: str = Field(
        max_length=2, description="ISO 3166-1 alpha-2, from the supplied list only."
    )
    fit: MarketFitBand
    score: int = Field(ge=0, le=100, description="Finer ordering behind the band.")
    reasoning: str = Field(
        max_length=800,
        description="Why this country, for this company. Section 28 requires it.",
    )
    factors: MarketFactors = Field(
        default_factory=lambda: MarketFactors(),
        description="A short verdict on each of the section 28 factors.",
    )
    recommended_channels: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="From the country's own listed channels. Do not invent others.",
    )
    cautions: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="What would make this market harder. Empty if nothing stands out.",
    )


class MarketRecommendations(StrictModel):
    recommendations: list[MarketRecommendation] = Field(default_factory=list, max_length=20)
    summary: str = Field(default="", max_length=600)
    confidence: Confidence = Confidence.MEDIUM


class PersonalizationPoint(StrictModel):
    """One specific thing to mention, and the quote that justifies it.

    ``source_quote`` is required for the same reason the reason-to-contact
    carries evidence: these go straight into a message to a real buyer, and a
    detail nobody can check is a detail that can be wrong in front of them.
    """

    point: str = Field(max_length=300, description="The specific thing to reference.")
    why_it_lands: str = Field(default="", max_length=300)
    source_quote: str = Field(
        default="",
        max_length=400,
        description="Verbatim text from the supplied material that supports this point.",
    )


class ReasonToContact(StrictModel):
    """PRD section 35, as a structure rather than a sentence.

    Section 35 requires a concise explanation and then one constraint: "The
    explanation must be evidence-based." A single free-text field cannot carry
    that constraint -- a model asked for one sentence writes a fluent sentence,
    and fluency is indistinguishable from grounding once it is a string.

    Split in two, it can be enforced. ``observation`` is a claim of fact about
    the company and must be supported by ``evidence`` quoted from the supplied
    material, which the agent verifies in code. ``implication`` is the seller's
    argument, which is allowed to be an inference because it is about the
    seller's own product. The rendered sentence is the two joined, which is
    exactly the shape of section 35's own worked example.
    """

    observation: str = Field(
        max_length=300,
        description=(
            "What is observably true about this company, taken only from the "
            "supplied material. e.g. 'recently expanded into Ghana and is hiring "
            "regional sales staff'."
        ),
    )
    implication: str = Field(
        max_length=300,
        description=(
            "Why that means they may need what this customer sells. e.g. 'your "
            "sales automation product could help them manage the growing "
            "outbound team'."
        ),
    )
    evidence: list[Evidence] = Field(
        default_factory=list,
        max_length=4,
        description="Quotes from the supplied material supporting the observation.",
    )
    confidence: Confidence = Confidence.MEDIUM


class ProspectResearch(StrictModel):
    """What to know before contacting one company (PRD section 34)."""

    summary: str = Field(
        default="",
        max_length=1_500,
        description="What this company does and where it is, in a few sentences.",
    )
    why_they_may_buy: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Specific reasons this company might need what the customer sells.",
    )
    likely_pain: list[str] = Field(default_factory=list, max_length=6)
    possible_use_case: str = Field(
        default="",
        max_length=600,
        description="How this company would concretely use the customer's product.",
    )
    suggested_approach: str = Field(
        default="",
        max_length=800,
        description="How to open the conversation: angle, channel, what to lead with.",
    )
    personalization_points: list[PersonalizationPoint] = Field(default_factory=list, max_length=6)
    decision_maker_titles: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Roles worth reaching at this company, given what it does.",
    )

    reason_to_contact: ReasonToContact | None = Field(
        default=None, description="The section 35 explanation. Omit rather than invent."
    )

    confidence: Confidence = Confidence.MEDIUM
    evidence: list[Evidence] = Field(default_factory=list, max_length=12)
    unknowns: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="What a salesperson would need that the material does not say.",
    )


class AuditDimension(StrEnum):
    """The scored dimensions of PRD section 49."""

    VALUE_PROPOSITION = "value_proposition"
    ICP_CLARITY = "icp_clarity"
    CONVERSION = "conversion"
    CTA = "cta"
    TRUST = "trust"
    PRICING_CLARITY = "pricing_clarity"
    SEO = "seo"
    AEO = "aeo"


class Effort(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AuditRecommendation(StrictModel):
    """One thing to change, with enough on it to decide whether to bother.

    ``impact`` and ``effort`` together are what turn a list of suggestions
    into an order of work. A recommendation without them is a wish.
    """

    title: str = Field(max_length=120, description="The change, as an instruction.")
    detail: str = Field(
        default="",
        max_length=600,
        description="Why it matters here specifically, referring to what is on the page.",
    )
    dimension: AuditDimension
    impact: Confidence = Field(default=Confidence.MEDIUM, description="How much it would move.")
    effort: Effort = Field(default=Effort.MEDIUM, description="How much work it is.")


class WebsiteAuditJudgement(StrictModel):
    """The part of a website audit that cannot be measured (PRD section 49).

    Three scores and the recommendations. Everything else in the audit --
    SEO, AEO, calls to action, trust markers, pricing clarity -- is counted
    from the HTML by ``apps.intelligence.audit_checks`` and never asked of a
    model, because a number nobody can reproduce is a number nobody can act
    on.
    """

    what_they_sell: str = Field(
        default="",
        max_length=300,
        description="What the page communicates that this company sells, in its own terms.",
    )
    who_its_for: str = Field(
        default="",
        max_length=300,
        description="Who the page says it is for. Empty if the page does not say.",
    )

    value_proposition_score: int = Field(ge=0, le=100)
    value_proposition_note: str = Field(default="", max_length=600)
    icp_clarity_score: int = Field(ge=0, le=100)
    icp_clarity_note: str = Field(default="", max_length=600)
    conversion_score: int = Field(ge=0, le=100)
    conversion_note: str = Field(default="", max_length=600)

    recommendations: list[AuditRecommendation] = Field(default_factory=list, max_length=8)
    confidence: Confidence = Confidence.MEDIUM


class ReplyCategory(StrEnum):
    """The twelve labels in PRD section 42."""

    INTERESTED = "interested"
    MEETING_REQUEST = "meeting_request"
    QUESTION = "question"
    OBJECTION = "objection"
    NOT_INTERESTED = "not_interested"
    UNSUBSCRIBE = "unsubscribe"
    WRONG_PERSON = "wrong_person"
    OUT_OF_OFFICE = "out_of_office"
    REFERRAL = "referral"
    SPAM = "spam"
    ANGRY = "angry"
    UNCLEAR = "unclear"


class ReplyClassification(StrictModel):
    category: ReplyCategory
    confidence: Confidence
    reasoning: str = Field(default="", max_length=500)
    # Surfaced separately because an opt-out must be honoured regardless of how
    # the rest of the reply is categorised (PRD section 63).
    contains_opt_out: bool = False
    suggested_next_step: str = ""


class AdvisorNote(StrictModel):
    """Plain wording for one finding. The finding itself is not the model's to write."""

    finding_id: str = Field(description="The id of one of the findings you were given.")
    advice: str = Field(
        default="",
        max_length=400,
        description="What to do about it, specific to this business, in plain words.",
    )


class GrowthAdvice(StrictModel):
    """The model's contribution to a growth report (PRD section 48).

    Deliberately narrow. The *findings* are computed from the customer's own
    numbers by rules, so they cannot be invented. The model is asked only to
    put them into words and to say which matters most. It is not asked for
    figures, benchmarks or forecasts, and any number in its wording that is not
    in the findings causes that wording to be discarded.
    """

    summary: str = Field(
        default="",
        max_length=700,
        description="Two or three plain sentences: where the problem most likely is.",
    )
    priority: list[str] = Field(
        default_factory=list,
        description="Finding ids, most important first. Only ids you were given.",
    )
    notes: list[AdvisorNote] = Field(default_factory=list, max_length=8)


class PersonalizedMessage(StrictModel):
    """One outbound message written for one person (PRD section 38).

    **The riskiest output in the product.** Everything else an agent produces
    is shown to the customer, who can disbelieve it. This is sent to a
    stranger under the customer's name, four hundred times, and nobody reads
    all four hundred. A fluent invention here is a lie told on the customer's
    behalf to someone who will remember it.

    So the message is split into the part that makes a claim about the
    recipient and the part that talks about the seller, because only the first
    can be checked. ``opening`` is the only field permitted to assert anything
    about the prospect, and every assertion in it must be supported by
    ``grounded_in``, which the platform verifies against the material in code.
    ``body`` and ``call_to_action`` describe the seller's own offer, where the
    seller is the authority.

    ``omitted_personalization`` is the restraint valve. A prospect about whom
    nothing specific is known should receive a clearly generic message, not an
    invented observation -- so saying "nothing specific was available" is a
    correct answer, and the field exists to make it an easy one.
    """

    subject: str = Field(
        max_length=120,
        description=(
            "Subject line. Specific and lower-case-ish like a human wrote it. "
            "No 'Quick question', no company name padding, no emoji."
        ),
    )
    opening: str = Field(
        default="",
        max_length=400,
        description=(
            "One or two sentences referencing something specific and true "
            "about the recipient or their company. The ONLY field allowed to "
            "make a claim about them. Leave empty rather than writing a "
            "generic flourish."
        ),
    )
    body: str = Field(
        max_length=900,
        description=(
            "What the seller offers and why it connects to the opening. About "
            "the seller, not about the prospect."
        ),
    )
    call_to_action: str = Field(
        max_length=200,
        description=(
            "One specific, low-friction ask. A question they can answer in a "
            "line, not a demo booking."
        ),
    )
    grounded_in: list[Evidence] = Field(
        default_factory=list,
        max_length=4,
        description=(
            "Verbatim quotes from the supplied material supporting every claim "
            "in `opening`. An opening with a claim and no quote is discarded."
        ),
    )
    omitted_personalization: str = Field(
        default="",
        max_length=300,
        description=(
            "If `opening` is empty or deliberately generic, what was missing. "
            "Empty when the opening is specific and supported."
        ),
    )
    confidence: Confidence = Confidence.MEDIUM


class PlanTargeting(StrictModel):
    """Who to approach, as filters rather than as a list of companies.

    **The planner proposes criteria. The database finds the companies.**

    Section 37's wish list includes "target companies" and "decision makers",
    and a model asked for those will happily produce eight plausible company
    names and a contact at each. They come from training data: some will have
    been acquired, some renamed, some never existed, and none of them is in
    the customer's workspace. Worse, they look exactly like research.

    So this structure cannot express a company name. It expresses the filters
    the prospect search in section 29 already takes, which means the audience
    on the plan is a count from the customer's own records -- and if that
    count is zero, the honest answer is "your database has nobody matching
    this" rather than a list of strangers.
    """

    countries: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="ISO 3166-1 alpha-2 codes, e.g. NG, KE, GH.",
    )
    industries: list[str] = Field(
        default_factory=list,
        max_length=12,
        description="Industry terms as a business would describe itself.",
    )
    employee_ranges: list[str] = Field(
        default_factory=list,
        max_length=6,
        description=(
            "Only from: 1-10, 11-50, 51-200, 201-500, 501-1000, 1000+. Anything else is discarded."
        ),
    )
    technologies: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Tools a prospect would be using, where that is a signal of fit.",
    )
    job_titles: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="Roles that would own this decision. Titles, never people.",
    )
    signals: list[SignalType] = Field(
        default_factory=list,
        max_length=6,
        description="Which detectable events would make a prospect worth contacting now.",
    )
    exclusions: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Who should be left out, and in one phrase each why.",
    )


class PlannedStep(StrictModel):
    """One message in the proposed sequence."""

    position: int = Field(ge=1, le=8)
    purpose: str = Field(
        max_length=200,
        description="What this message is for, in a phrase. e.g. 'open on the hiring signal'.",
    )
    delay_days: int = Field(
        default=0,
        ge=0,
        le=60,
        description="Days to wait after the previous message. Zero for the first.",
    )
    subject: str = Field(max_length=200)
    body: str = Field(
        max_length=1200,
        description=(
            "The template a salesperson would edit. No placeholders, no "
            "merge fields -- the personalisation agent rewrites this per "
            "person and treats it as a shape to follow."
        ),
    )


class PlannedObjection(StrictModel):
    objection: str = Field(max_length=200, description="What a prospect is likely to say.")
    response: str = Field(max_length=400, description="How to answer it honestly.")


class CampaignPlan(StrictModel):
    """A campaign drafted from one sentence (PRD section 37).

    Section 37 lists ten things to generate. Most of them already exist as
    features -- the ICP builder, prospect discovery, the signal engine, the
    personalisation agent -- so this does not duplicate them. It produces the
    one thing none of them produces: a **plan**, which a human then reads,
    edits and approves into a draft campaign.

    Nothing here is created live. Section 37's own last line is "user must
    approve before launch", and a plan that enrolled anybody would have
    skipped the approval it was asked to wait for.

    ``assumptions`` is the honesty field. A one-sentence brief does not
    contain a target company size, a geography, or a buying trigger, so the
    model infers them -- and section 8.9 requires that inference be visible
    rather than presented as a finding. A plan whose assumptions list is
    empty after a vague brief is a plan that is hiding something.
    """

    name: str = Field(
        max_length=120,
        description="A short campaign name a person would recognise in a list.",
    )
    strategy: str = Field(
        max_length=800,
        description=(
            "The angle, in two or three sentences: who this is aimed at, what "
            "to lead with, and why they would care now."
        ),
    )
    offer_name: str = Field(
        default="",
        max_length=150,
        description="What is being proposed, as a short label. Empty if the brief implies none.",
    )
    offer_description: str = Field(default="", max_length=500)
    targeting: PlanTargeting
    sequence: list[PlannedStep] = Field(
        min_length=1,
        max_length=6,
        description="The messages, in order. Two or three is usually right.",
    )
    objections: list[PlannedObjection] = Field(default_factory=list, max_length=6)
    qualification_questions: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="What to establish before treating a reply as an opportunity.",
    )
    assumptions: list[str] = Field(
        default_factory=list,
        max_length=8,
        description=(
            "What you inferred rather than were told, one per line. Required "
            "whenever the brief left something out."
        ),
    )
    confidence: Confidence = Confidence.MEDIUM


class NextAction(StrEnum):
    """What to do about a thread (PRD section 43).

    A closed list, not free text, for the same reason ``SignalType`` is one:
    "follow up appropriately" cannot be sorted, filtered, counted or acted
    on, and an inbox whose next action is a sentence is an inbox of sentences.
    """

    REPLY = "reply"
    #: They asked something we cannot answer from the thread.
    ANSWER_QUESTION = "answer_question"
    #: They want a time. Booking is section 45.
    PROPOSE_TIME = "propose_time"
    #: They named somebody else, or asked to be passed on.
    REROUTE = "reroute"
    #: Nothing to do now; they said when to come back.
    WAIT = "wait"
    #: Stop. Not interested, wrong fit, or asked to be left alone.
    CLOSE = "close"
    #: A human has to look, because the thread is not clear enough to advise
    #: on. An honest answer and the one a cautious model should reach for.
    NEEDS_A_HUMAN = "needs_a_human"


class PitchFit(StrEnum):
    STRONG = "strong"
    PARTIAL = "partial"
    WEAK = "weak"


class TranslatedTemplate(StrictModel):
    """An email template put into another language, and nothing else."""

    subject: str = Field(max_length=200)
    body: str = Field(max_length=6000)


class PitchDraft(StrictModel):
    """A freelancer's reply to a job post or a call for help (freelancer setup).

    Written *for* the freelancer to read, change and send themselves -- nothing
    sends it. The dangerous part is what a cold pitch tends to contain: results
    the sender never delivered, years of experience nobody counted, a client
    they never had. So the draft is split from the evidence it claims to rest
    on. ``proof_used`` must be word-for-word results the freelancer wrote, and
    ``from_the_post`` must be words that are really in the post; both are
    checked in code, and a draft that fails either is thrown away.

    ``fit`` is the honest part. A freelancer is better served by "this is not
    for you" than by a polished pitch for work they should not take.
    """

    fit: PitchFit = Field(
        description="How well the freelancer's services match what the post asks for."
    )
    fit_reason: str = Field(
        max_length=300,
        description="One or two sentences on why, in terms of the post and the services listed.",
    )
    subject: str = Field(default="", max_length=120)
    message: str = Field(
        default="",
        max_length=1_200,
        description="The pitch. Empty when fit is weak.",
    )
    from_the_post: list[str] = Field(
        default_factory=list,
        max_length=5,
        description=(
            "Short phrases copied exactly from the post that the pitch responds to. "
            "Copy them; do not paraphrase."
        ),
    )
    proof_used: list[str] = Field(
        default_factory=list,
        max_length=4,
        description=(
            "Past results cited in the message, copied exactly as the freelancer "
            "wrote them. Empty if none was cited."
        ),
    )
    questions: list[str] = Field(
        default_factory=list,
        max_length=4,
        description="What the freelancer should find out before sending: budget, scope, timing.",
    )


class ConversationBrief(StrictModel):
    """What a thread says and what to do about it (PRD section 43).

    Section 43 asks for an AI summary, a recommended response and a next
    action. The recommended response is the dangerous one: it is a draft reply
    to a real person who is now in a conversation with this business, and a
    model writing a sales reply will reach for a price, a date, a feature or
    an attachment that nobody authorised.

    So ``draft_reply`` is split from ``commitments_avoided`` and checked in
    code. Anything that looks like a promise -- a figure, a specific time, a
    claim that something is attached -- rejects the draft and the thread is
    shown without one. A thread with no draft is a small inconvenience; a
    draft that quotes a price we do not charge is a thing the customer has to
    retract.

    ``unknowns`` carries the questions a salesperson would need answered and
    the thread does not contain. An empty list on a two-line reply means the
    model filled the gaps itself.
    """

    summary: str = Field(
        max_length=600,
        description=(
            "What has happened in this thread, in two or three sentences. "
            "What they said, not what it might mean commercially."
        ),
    )
    what_they_want: str = Field(
        default="",
        max_length=300,
        description=(
            "What this person is asking for, in their terms. Empty if the thread does not say."
        ),
    )
    sentiment: str = Field(
        default="",
        max_length=40,
        description="One word: interested, hesitant, annoyed, neutral, confused.",
    )
    next_action: NextAction
    why: str = Field(
        default="",
        max_length=300,
        description="One sentence on why that is the next action.",
    )
    draft_reply: str = Field(
        default="",
        max_length=1200,
        description=(
            "A reply a salesperson could send after reading it. No greeting "
            "and no signature -- the platform adds those. Empty when the "
            "thread needs a human rather than a draft."
        ),
    )
    commitments_avoided: list[str] = Field(
        default_factory=list,
        max_length=6,
        description=(
            "Things they asked for that you deliberately did not promise -- a "
            "price, a date, a feature. Name each one so the salesperson knows "
            "what is still open."
        ),
    )
    unknowns: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="What a salesperson would need to know that the thread does not say.",
    )
    confidence: Confidence = Confidence.MEDIUM


class NeedLead(StrictModel):
    """One person or business showing a need, with the words that show it.

    ``quote`` and the dates are checked against the page in code.
    """

    who: str = Field(max_length=200)
    place: str = Field(max_length=120)
    need: str = Field(max_length=400)
    quote: str = Field(max_length=300)
    date_posted: str = Field(max_length=20)
    closing_date: str = Field(max_length=20)
    url: str = Field(max_length=600)
    how_to_reach: str = Field(max_length=300)
    message: str = Field(max_length=700)


class NeedLeads(StrictModel):
    leads: list[NeedLead] = Field(default_factory=list, max_length=15)
