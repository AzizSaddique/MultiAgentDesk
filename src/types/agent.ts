export type AgentStatus = 'active' | 'configured' | 'disabled' | 'coming-soon';

export interface AgentStage {
  id: number;
  title: string;
  description: string;
  status: 'pending' | 'ready' | 'locked';
}

export interface AgentModel {
  id: string;
  name: string;
  badge: string;
  category: string;
  description: string;
  status: AgentStatus;
  version: string;
  stages: AgentStage[];
  capabilities: string[];
}

export interface EnvironmentPrerequisite {
  name: string;
  version: string;
  status: 'verified' | 'action-required' | 'optional';
  details: string;
}

export interface LeadRecord {
  id: string;
  company_name: string;
  contact_name: string;
  contact_role: string;
  email: string;
  website: string;
  industry: string;
  location: string;
  source_note: string;
  created_at: string;
  source_url?: string;
  description?: string;
  verified_fields?: string[];
  is_live?: boolean;
}

export interface ResearchRequest {
  topic: string;
  industry: string;
  location: string;
  max_results?: number;
  mode?: 'demo' | 'live';
  urls?: string[];
  follow_links?: boolean;
  max_pages_per_domain?: number;
}

export interface CrawlDiagnostic {
  url: string;
  status: string;
  reason: string;
}

export interface ResearchResponse {
  topic: string;
  industry: string;
  location: string;
  provider: string;
  is_demo: boolean;
  disclaimer: string;
  total_results: number;
  leads: LeadRecord[];
  pages_crawled?: number;
  diagnostics?: CrawlDiagnostic[];
}

export interface AIProviderInfo {
  id: string;
  name: string;
  description: string;
  requires_key: boolean;
  is_available: boolean;
}

export interface AIProviderConfig {
  provider_type: 'template' | 'ollama' | 'openai';
  model_name?: string;
  api_base?: string;
  api_key?: string;
}

export interface OutreachDraft {
  id: string;
  lead_id: string;
  company_name: string;
  recipient_name: string;
  recipient_role: string;
  recipient_email: string;
  has_verified_email: boolean;
  subject: string;
  body: string;
  status: 'drafted' | 'approved' | 'rejected' | 'sent';
  created_at: string;
  updated_at?: string | null;
  source_url: string;
  grounding_notes: string;
  verified_facts_used: string[];
  discovery_source?: string;
  discovery_query?: string;
  relevance_explanation?: string;
  flagged_for_manual_review?: boolean;
  manual_review_reason?: string | null;
}

export interface OutreachDraftRequest {
  leads: LeadRecord[];
  service_offering: string;
  tone?: 'professional' | 'consultative' | 'concise';
  sender_name?: string;
  sender_company?: string;
  ai_config?: AIProviderConfig;
}

export interface OutreachDraftResponse {
  drafts: OutreachDraft[];
  total: number;
  verified_email_count: number;
  missing_email_count: number;
  provider_used: string;
}

export interface SendOutreachRequest {
  draft_id: string;
  approved: boolean;
  recipient_email: string;
  subject: string;
  body: string;
  has_verified_email?: boolean;
}

export interface DispatchStatusInfo {
  mode: 'simulation' | 'smtp' | 'resend';
  is_live: boolean;
  display_name: string;
  from_email: string;
  is_configured: boolean;
  notice: string;
}

export interface ProvidersResponse {
  providers: AIProviderInfo[];
  dispatch?: DispatchStatusInfo;
}

export interface SendOutreachResponse {
  draft_id: string;
  status: string;
  recipient_email: string;
  message: string;
  dispatched_at: string;
  is_simulated?: boolean;
  provider?: string;
}

export interface OutreachHistoryItem {
  id: string;
  draft_id?: string | null;
  recipient_email: string;
  recipient_name?: string | null;
  company_name?: string | null;
  subject: string;
  body_snippet?: string | null;
  source_url?: string | null;
  status: 'simulated' | 'sent' | 'failed' | 'drafted' | string;
  provider_mode?: string | null;
  dispatched_at: string;
  error_message?: string | null;
  is_simulated: boolean;
  delivery_metadata?: Record<string, any> | null;
}

export interface OutreachHistoryResponse {
  items: OutreachHistoryItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  status_counts: Record<string, number>;
}

export interface HistoryFilterParams {
  status?: string;
  query?: string;
  start_date?: string;
  end_date?: string;
  page?: number;
  page_size?: number;
}

export interface DiscoveryPlan {
  original_prompt: string;
  industry: string;
  location_region?: string | null;
  location_city?: string | null;
  location_country?: string | null;
  keywords: string[];
  target_lead_count: number;
  company_size_criteria?: string | null;
  service_criteria?: string | null;
  desired_contact_info: string[];
  search_language: string;
  max_crawl_depth: number;
  max_pages_per_domain: number;
  is_ambiguous: boolean;
  clarification_question?: string | null;
}

export interface DiscoveryPlanRequest {
  prompt: string;
  ai_config?: AIProviderConfig;
}

export interface DiscoveryJobCreateRequest {
  plan: DiscoveryPlan;
  search_provider?: string;
  ai_config?: AIProviderConfig;
}

export interface DiscoveredLeadRecord {
  id: string;
  job_id: string;
  company_name: string;
  website: string;
  industry?: string;
  city?: string;
  country?: string;
  services_description?: string;
  email?: string;
  email_verification_status:
    | 'publicly_listed'
    | 'syntax_valid'
    | 'domain_valid'
    | 'mailbox_unverified'
    | 'verified_by_provider'
    | 'needs_review'
    | 'not_found'
    | 'invalid'
    | 'verified_public'
    | 'found_unverified';
  phone?: string;
  phone_verification_status:
    | 'publicly_listed'
    | 'syntax_valid'
    | 'verified_by_provider'
    | 'needs_review'
    | 'not_found'
    | 'verified_public'
    | 'unverified';
  source_urls: string[];
  discovery_source: string;
  discovery_query: string;
  discovered_at: string;
  relevance_score: number;
  relevance_explanation: string;
  research_status: 'completed' | 'skipped' | 'failed';
  failure_reason?: string | null;
  verified_fields: string[];
  is_live: boolean;
  company_id?: string | null;
  intelligence_score?: number | null;
  qualification_tier?: 'tier_1' | 'tier_2' | 'tier_3' | null;
}

export interface DiscoveryJob {
  id: string;
  prompt: string;
  status: 'pending' | 'running' | 'completed' | 'cancelled' | 'failed';
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
  provider_used: string;
  total_target: number;
  discovered_count: number;
  verified_email_count: number;
  duplicate_count: number;
  skipped_count: number;
  failed_count: number;
  progress_percent: number;
  current_stage?: string;
  plan_json?: string;
  error_message?: string | null;
}

export interface DiscoveryJobResponse {
  job: DiscoveryJob;
  leads: DiscoveredLeadRecord[];
}

export interface DiscoveredLeadsResponse {
  leads: DiscoveredLeadRecord[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  verification_counts: Record<string, number>;
}

export interface SearchProviderInfo {
  id: string;
  name: string;
  description: string;
  is_configured: boolean;
  requires_key: boolean;
  notice: string;
}

export interface SearchProvidersResponse {
  providers: SearchProviderInfo[];
}

export interface TransferToOutreachRequest {
  job_id: string;
  lead_ids: string[];
  service_offering?: string;
  tone?: 'professional' | 'consultative' | 'concise';
  sender_name?: string;
  sender_company?: string;
  ai_config?: AIProviderConfig;
  prevent_duplicates?: boolean;
}

export interface LeadTransferResponse extends OutreachDraftResponse {
  created_count: number;
  skipped_count: number;
  failed_count: number;
  messages: string[];
}

export interface UpdateDraftRequest {
  subject?: string;
  body?: string;
  recipient_name?: string;
}

export interface DiscardDraftRequest {
  reason?: string;
}

export interface OutreachDraftsListResponse {
  drafts: OutreachDraft[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  counts_by_status: Record<string, number>;
}

// ==============================================================================
// Phase A.3 — Lead Intelligence Engine Types
// ==============================================================================

export interface IntelligenceTaxonomy {
  target_markets: string[];
  target_services: Array<{ key: string; label: string }>;
}

export interface EvidenceItem {
  id: string;
  company_id: string;
  lead_id?: string | null;
  claim_kind: 'verified_fact' | 'crawl_diagnostic';
  category: string;
  claim_key: string;
  claim_value: string;
  evidence_snippet?: string;
  source_url: string;
  extraction_method: string;
  confidence: number;
  observed_at: string;
}

export interface CompanyEntity {
  id: string;
  canonical_domain: string;
  canonical_name: string;
  normalized_name: string;
  legal_name?: string | null;
  registration_id?: string | null;
  registration_id_status?: 'none' | 'extracted_unverified' | 'registry_verified';
  country?: string | null;
  city?: string | null;
  website_url: string;
  business_model?: string | null;
  entity_classification?: 'buyer' | 'agency' | 'technology_vendor' | 'consultancy' | 'unknown';
  is_competitor: boolean;
  website_accessible?: boolean;
  business_presence_observed?: boolean;
  legal_identity_extracted?: boolean;
  registry_verified?: boolean;
  legitimacy_status:
    | 'registry_verified'
    | 'legal_identity_extracted'
    | 'business_presence_observed'
    | 'website_accessible_only'
    | 'parked'
    | 'suspicious'
    | 'unknown'
    | 'unverified';
  activity_status: 'active' | 'low_activity' | 'stale_or_dormant' | 'unreachable' | 'unknown';
  first_seen_at: string;
  last_enriched_at?: string | null;
  merged_into_company_id?: string | null;
}

export interface WebsiteSnapshot {
  id: string;
  company_id: string;
  requested_url: string;
  final_url?: string | null;
  http_status?: number | null;
  https_enforced: boolean;
  tls_valid?: boolean | null;
  ttfb_ms?: number | null;
  payload_kb?: number | null;
  pages_inspected: number;
  robots_txt_status?: string | null;
  copyright_year?: number | null;
  latest_content_date?: string | null;
  is_parked: boolean;
  has_mobile_viewport?: boolean | null;
  has_contact_form?: boolean | null;
  has_customer_portal?: boolean | null;
  has_booking_widget?: boolean | null;
  observed_at: string;
}

export interface TechStackDetection {
  id: string;
  company_id: string;
  technology: string;
  category: string;
  version?: string | null;
  confidence: number;
  detection_method?: string;
  context?: 'first_party' | 'third_party_integration' | 'third_party_link';
  evidence_strength?: 'confirmed' | 'fingerprint' | 'weak_cue';
  evidence_id: string;
  observed_at: string;
}

export interface PublicContact {
  id: string;
  company_id: string;
  full_name?: string | null;
  role_title?: string | null;
  contact_type: 'decision_maker' | 'employee' | 'functional' | 'contact_form';
  email?: string | null;
  email_verification_status: string;
  email_syntax_valid?: boolean | null;
  domain_mx_exists?: boolean | null;
  mailbox_verified?: boolean;
  mx_lookup_note?: string | null;
  mx_valid?: boolean | null;
  phone?: string | null;
  phone_e164_preview?: string | null;
  phone_verification_status: string;
  profile_url?: string | null;
  evidence_id: string;
  observed_at: string;
}

export interface LeadSignal {
  id: string;
  company_id: string;
  signal_class: 'pain_point' | 'buying_signal' | 'service_fit';
  claim_kind: 'verified_fact' | 'inferred_opportunity';
  category: string;
  title: string;
  explanation: string;
  confidence: number;
  freshness_status?: 'current' | 'stale' | 'historical' | 'undated';
  evidence_date?: string | null;
  evidence_ids: string[];
  observed_at: string;
}

export interface ScoreDimensionBreakdown {
  dimension: string;
  points_awarded: number;
  max_points: number;
  rationale: string;
  evidence_ids: string[];
}

export interface ScorePenalty {
  code: string;
  points_delta: number;
  reason: string;
  evidence_ids: string[];
}

export interface ExplainableLeadScore {
  id: string;
  company_id: string;
  lead_id?: string | null;
  total_score: number;
  confidence_score: number;
  qualification_tier: 'tier_1' | 'tier_2' | 'tier_3';
  recommended_services: string[];
  breakdown: ScoreDimensionBreakdown[];
  penalties: ScorePenalty[];
  contradictions?: string[];
  scoring_version: string;
  scored_at: string;
}

export interface LeadIntelligenceReport {
  id: string;
  company_id: string;
  lead_id?: string | null;
  report_version: string;
  generated_at: string;
  summary_text: string;
  company: CompanyEntity;
  score: ExplainableLeadScore;
  snapshot?: WebsiteSnapshot | null;
  verified_facts: EvidenceItem[];
  tech_stack: TechStackDetection[];
  contacts: PublicContact[];
  verified_buying_signals: LeadSignal[];
  inferred_opportunities: LeadSignal[];
  source_urls: string[];
  markdown_report: string;
}

export interface IntelligenceEnrichRequest {
  lead_ids?: string[];
  urls?: string[];
  target_markets?: string[];
  target_services?: string[];
  max_pages_per_domain?: number;
}

export interface IntelligenceEnrichResponse {
  status: string;
  processed_count: number;
  failed_count: number;
  reports: LeadIntelligenceReport[];
  errors: Array<{ target: string; error: string }>;
}

export interface CompanyIntelligenceSummary {
  company: CompanyEntity;
  total_score?: number | null;
  confidence_score?: number | null;
  qualification_tier?: 'tier_1' | 'tier_2' | 'tier_3' | null;
  recommended_services: string[];
  top_technologies: string[];
  decision_maker_count: number;
  verified_email_count: number;
  buying_signal_count: number;
  pain_point_count: number;
  evidence_count: number;
  linked_lead_ids: string[];
}

export interface CompaniesListResponse {
  companies: CompanyIntelligenceSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  tier_counts: Record<string, number>;
}

export interface DuplicateCandidate {
  primary_company: CompanyEntity;
  duplicate_company: CompanyEntity;
  match_reason: string;
  confidence: number;
}

export interface DuplicatesReviewResponse {
  probable_duplicates: DuplicateCandidate[];
  total: number;
}
