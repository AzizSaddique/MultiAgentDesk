"""
Pydantic v2 Data Models for AgentDesk Phase A.3 Lead Intelligence Engine.

Enforces strict epistemic separation:
- Verified Facts (`claim_kind = 'verified_fact'`) carry exact `source_url`, `observed_at`,
  `evidence_snippet`, and `extraction_method`.
- Inferred Opportunities (`claim_kind = 'inferred_opportunity'`) MUST reference >= 1
  verified `evidence_id` and carry an explicit `confidence` score (0.0 - 1.0).
"""
from typing import List, Optional, Literal, Dict, Any
from pydantic import BaseModel, Field, model_validator


ClaimKind = Literal["verified_fact", "inferred_opportunity", "crawl_diagnostic"]
QualificationTier = Literal["tier_1", "tier_2", "tier_3"]
LegitimacyStatus = Literal[
    "registry_verified",
    "legal_identity_extracted",
    "business_presence_observed",
    "website_accessible_only",
    "parked",
    "suspicious",
    "unknown",
    "unverified",
]
RegistrationIdStatus = Literal["none", "extracted_unverified", "registry_verified"]
EntityClassification = Literal["buyer", "agency", "technology_vendor", "consultancy", "unknown"]
ActivityStatus = Literal["active", "low_activity", "stale_or_dormant", "unreachable", "unknown"]
ContactType = Literal["decision_maker", "employee", "functional", "contact_form"]
SignalClass = Literal["pain_point", "buying_signal", "service_fit"]
FreshnessStatus = Literal["current", "stale", "historical", "undated"]
TechContext = Literal["first_party", "third_party_integration", "third_party_link"]
TechEvidenceStrength = Literal["confirmed", "fingerprint", "weak_cue"]


class EvidenceItem(BaseModel):
    """Atomic, traceable piece of observed public evidence."""
    id: str
    company_id: str
    lead_id: Optional[str] = None
    claim_kind: Literal["verified_fact", "crawl_diagnostic"] = "verified_fact"
    category: str  # identity | availability | tls | activity | tech_stack | business_model | contact | hiring | expansion | compliance
    claim_key: str
    claim_value: str
    evidence_snippet: Optional[str] = ""
    source_url: str
    extraction_method: str  # http_header | tls_cert | html_meta | json_ld | dom_pattern | dns_mx | sitemap | redirect
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    observed_at: str


class CompanyAlias(BaseModel):
    """Alternate domain, redirect source, or historical name mapped to a canonical company."""
    id: str
    company_id: str
    alias_type: Literal["domain", "redirect_domain", "name", "legal_name"]
    alias_value: str
    source_url: Optional[str] = None
    observed_at: str


class CompanyEntity(BaseModel):
    """Canonical deduplicated B2B company record across discovery jobs."""
    id: str
    canonical_domain: str
    canonical_name: str
    normalized_name: str
    legal_name: Optional[str] = None
    registration_id: Optional[str] = None
    registration_id_status: RegistrationIdStatus = "none"
    country: Optional[str] = None
    city: Optional[str] = None
    website_url: str
    business_model: Optional[str] = None
    entity_classification: EntityClassification = "unknown"
    is_competitor: bool = False
    website_accessible: bool = False
    business_presence_observed: bool = False
    legal_identity_extracted: bool = False
    registry_verified: bool = False
    legitimacy_status: LegitimacyStatus = "unknown"
    activity_status: ActivityStatus = "unknown"
    first_seen_at: str
    last_enriched_at: Optional[str] = None
    merged_into_company_id: Optional[str] = None


class WebsiteSnapshot(BaseModel):
    """Timestamped website availability, TLS, structure, and activity telemetry."""
    id: str
    company_id: str
    requested_url: str
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    https_enforced: bool = False
    tls_valid: Optional[bool] = None
    tls_issuer: Optional[str] = None
    tls_expires_at: Optional[str] = None
    ttfb_ms: Optional[int] = None
    payload_kb: Optional[float] = None
    pages_inspected: int = 0
    robots_txt_status: Optional[str] = None
    copyright_year: Optional[int] = None
    latest_content_date: Optional[str] = None
    is_parked: bool = False
    has_mobile_viewport: Optional[bool] = None
    has_contact_form: Optional[bool] = None
    has_customer_portal: Optional[bool] = None
    has_booking_widget: Optional[bool] = None
    diagnostics: List[Dict[str, Any]] = Field(default_factory=list)
    observed_at: str


class TechStackDetection(BaseModel):
    """Deterministic technology stack fingerprint linked to an EvidenceItem."""
    id: str
    company_id: str
    technology: str
    category: str  # cms | frontend | backend | cloud_cdn | analytics | crm_marketing | ecommerce | hiring_ats | dev_platform
    version: Optional[str] = None
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    detection_method: str = "dom_pattern"
    context: TechContext = "first_party"
    evidence_strength: TechEvidenceStrength = "fingerprint"
    evidence_id: str
    observed_at: str


class PublicContact(BaseModel):
    """Publicly published business contact or executive linked to an EvidenceItem."""
    id: str
    company_id: str
    full_name: Optional[str] = None
    role_title: Optional[str] = None
    contact_type: ContactType = "functional"
    email: Optional[str] = None
    email_verification_status: str = "not_found"
    email_syntax_valid: Optional[bool] = None
    domain_mx_exists: Optional[bool] = None
    mailbox_verified: bool = False
    mx_lookup_note: Optional[str] = None
    mx_valid: Optional[bool] = None
    phone: Optional[str] = None
    phone_e164_preview: Optional[str] = None
    phone_verification_status: str = "not_found"
    profile_url: Optional[str] = None
    evidence_id: str
    observed_at: str


class LeadSignal(BaseModel):
    """
    Pain point, buying signal, or agency service-fit insight.
    Zero-fabrication guardrail: Every `inferred_opportunity` MUST reference >= 1 verified `evidence_id`.
    """
    id: str
    company_id: str
    signal_class: SignalClass
    claim_kind: Literal["verified_fact", "inferred_opportunity"]
    category: str
    title: str
    explanation: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    freshness_status: FreshnessStatus = "undated"
    evidence_date: Optional[str] = None
    evidence_ids: List[str] = Field(default_factory=list)
    observed_at: str

    @model_validator(mode="after")
    def _enforce_evidence_grounding(self) -> "LeadSignal":
        if not self.evidence_ids:
            raise ValueError(
                f"LeadSignal '{self.title}' ({self.claim_kind}) must reference at least one verified evidence_id."
            )
        return self


class ScoreDimensionBreakdown(BaseModel):
    """Single explainable scoring dimension with explicit points, rationale, and citations."""
    dimension: str
    points_awarded: int = Field(..., ge=0)
    max_points: int = Field(..., gt=0)
    rationale: str
    evidence_ids: List[str] = Field(default_factory=list)


class ScorePenalty(BaseModel):
    """Explicit score penalty or cap applied for disqualification or risk flags."""
    code: str
    points_delta: int  # Negative number or cap descriptor
    reason: str
    evidence_ids: List[str] = Field(default_factory=list)


class ExplainableLeadScore(BaseModel):
    """100-point explainable fit score + independent evidence confidence score."""
    id: str
    company_id: str
    lead_id: Optional[str] = None
    total_score: int = Field(..., ge=0, le=100)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    qualification_tier: QualificationTier
    recommended_services: List[str] = Field(default_factory=list)
    breakdown: List[ScoreDimensionBreakdown] = Field(default_factory=list)
    penalties: List[ScorePenalty] = Field(default_factory=list)
    contradictions: List[str] = Field(default_factory=list)
    scoring_version: str = "v1.1"
    scored_at: str


class LeadIntelligenceReport(BaseModel):
    """Structured, timestamped intelligence dossier separating verified facts from inferred opportunities."""
    id: str
    company_id: str
    lead_id: Optional[str] = None
    report_version: str = "v1.0"
    generated_at: str
    summary_text: str
    company: CompanyEntity
    score: ExplainableLeadScore
    snapshot: Optional[WebsiteSnapshot] = None
    verified_facts: List[EvidenceItem] = Field(default_factory=list)
    tech_stack: List[TechStackDetection] = Field(default_factory=list)
    contacts: List[PublicContact] = Field(default_factory=list)
    verified_buying_signals: List[LeadSignal] = Field(default_factory=list)
    inferred_opportunities: List[LeadSignal] = Field(default_factory=list)
    source_urls: List[str] = Field(default_factory=list)
    markdown_report: str = ""


# ==============================================================================
# API Request / Response Models for /api/intelligence/*
# ==============================================================================

class IntelligenceEnrichRequest(BaseModel):
    lead_ids: List[str] = Field(default_factory=list, max_length=25)
    urls: List[str] = Field(default_factory=list, max_length=25)
    target_markets: List[str] = Field(default_factory=list)
    target_services: List[str] = Field(default_factory=list)
    max_pages_per_domain: int = Field(default=5, ge=1, le=5)


class IntelligenceEnrichResponse(BaseModel):
    status: str
    processed_count: int
    failed_count: int
    reports: List[LeadIntelligenceReport] = Field(default_factory=list)
    errors: List[Dict[str, str]] = Field(default_factory=list)


class CompanyIntelligenceSummary(BaseModel):
    company: CompanyEntity
    total_score: Optional[int] = None
    confidence_score: Optional[float] = None
    qualification_tier: Optional[QualificationTier] = None
    recommended_services: List[str] = Field(default_factory=list)
    top_technologies: List[str] = Field(default_factory=list)
    decision_maker_count: int = 0
    verified_email_count: int = 0
    buying_signal_count: int = 0
    pain_point_count: int = 0
    evidence_count: int = 0
    linked_lead_ids: List[str] = Field(default_factory=list)


class CompaniesListResponse(BaseModel):
    companies: List[CompanyIntelligenceSummary]
    total: int
    page: int
    page_size: int
    total_pages: int
    tier_counts: Dict[str, int] = Field(default_factory=dict)


class DuplicateCandidate(BaseModel):
    primary_company: CompanyEntity
    duplicate_company: CompanyEntity
    match_reason: str
    confidence: float


class DuplicatesReviewResponse(BaseModel):
    probable_duplicates: List[DuplicateCandidate] = Field(default_factory=list)
    total: int = 0


class DuplicateResolveRequest(BaseModel):
    primary_company_id: str
    duplicate_company_id: str
    action: Literal["merge", "keep_separate"]

