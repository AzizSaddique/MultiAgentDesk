import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  CompanyIntelligenceSummary,
  DuplicateCandidate,
  IntelligenceEnrichResponse,
  IntelligenceTaxonomy,
  LeadIntelligenceReport,
} from '../types/agent';
import {
  downloadIntelligenceCsv,
  enrichLeadsIntelligence,
  fetchCompanyIntelligenceReport,
  fetchIntelligenceCompanies,
  fetchIntelligenceDuplicates,
  fetchIntelligenceTaxonomy,
  reEnrichCompanyIntelligence,
  resolveIntelligenceDuplicate,
} from '../services/api';
import {
  AlertTriangleIcon,
  BuildingIcon,
  CheckCircleIcon,
  DownloadIcon,
  ExternalLinkIcon,
  EyeIcon,
  GlobeIcon,
  RefreshCwIcon,
  SearchIcon,
  ShieldAlertIcon,
  SparklesIcon,
  XIcon,
} from './icons';

interface LeadIntelligencePanelProps {
  onNavigateToOutreach?: () => void;
  initialLeadIdsToEnrich?: string[];
  onPendingEnrichConsumed?: () => void;
}

const DEFAULT_MARKETS = ['USA', 'UK', 'Canada', 'Australia', 'Germany'];
const DEFAULT_SERVICES = [
  { key: 'ai_automation', label: 'AI Automation' },
  { key: 'custom_software', label: 'Custom Software Development' },
  { key: 'web_mobile_apps', label: 'Web & Mobile Applications' },
  { key: 'backend_cloud', label: 'Backend & Cloud Development' },
  { key: 'iot_embedded', label: 'IoT & Embedded Systems' },
  { key: 'robotics_automation', label: 'Robotics & Automation' },
];

function formatEnrichmentBanner(
  res: IntelligenceEnrichResponse,
  unitLabel: string
): { type: 'info' | 'error' | 'success'; text: string } {
  const errSummary = (res.errors || [])
    .slice(0, 2)
    .map((e) => `${e.target}: ${e.error}`)
    .join(' · ');
  const moreSuffix = (res.errors || []).length > 2 ? ` (+${res.errors.length - 2} more)` : '';

  if (res.processed_count > 0 && res.failed_count > 0) {
    return {
      type: 'info',
      text: `Partially completed: enriched ${res.processed_count} ${unitLabel}, ${res.failed_count} failed${errSummary ? ` (${errSummary}${moreSuffix})` : ''}.`,
    };
  }
  if (res.processed_count === 0 && res.failed_count > 0) {
    return {
      type: 'error',
      text: `Enrichment failed for ${res.failed_count} target(s)${errSummary ? `: ${errSummary}${moreSuffix}` : '.'}`,
    };
  }
  return {
    type: 'success',
    text: `Enriched ${res.processed_count} ${unitLabel}.`,
  };
}

export const LeadIntelligencePanel: React.FC<LeadIntelligencePanelProps> = ({
  onNavigateToOutreach,
  initialLeadIdsToEnrich,
  onPendingEnrichConsumed,
}) => {
  const isMountedRef = useRef(true);
  const inFlightBatchKeyRef = useRef<string>('');
  const lastConsumedBatchKeyRef = useRef<string>('');

  const [taxonomy, setTaxonomy] = useState<IntelligenceTaxonomy>({
    target_markets: DEFAULT_MARKETS,
    target_services: DEFAULT_SERVICES,
  });

  // Direct URL enrichment input
  const [urlInput, setUrlInput] = useState('');
  const [selectedMarkets, setSelectedMarkets] = useState<string[]>(DEFAULT_MARKETS);
  const [selectedServices, setSelectedServices] = useState<string[]>([]);
  const [isEnriching, setIsEnriching] = useState(false);
  const [bannerMsg, setBannerMsg] = useState<{ type: 'info' | 'error' | 'success'; text: string } | null>(null);

  // Company list + filters
  const [companies, setCompanies] = useState<CompanyIntelligenceSummary[]>([]);
  const [tierCounts, setTierCounts] = useState<Record<string, number>>({});
  const [isLoading, setIsLoading] = useState(false);
  const [filterCountry, setFilterCountry] = useState('');
  const [filterTier, setFilterTier] = useState('');
  const [filterService, setFilterService] = useState('');
  const [excludeCompetitors, setExcludeCompetitors] = useState(false);
  const [hasDecisionMaker, setHasDecisionMaker] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');

  // Duplicates review
  const [duplicates, setDuplicates] = useState<DuplicateCandidate[]>([]);
  const [showDuplicates, setShowDuplicates] = useState(false);

  // Active Dossier Drawer
  const [activeReport, setActiveReport] = useState<LeadIntelligenceReport | null>(null);
  const [dossierTab, setDossierTab] = useState<'overview' | 'facts' | 'opportunities' | 'report'>('overview');
  const [isReEnriching, setIsReEnriching] = useState(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const loadCompanies = useCallback(async () => {
    if (isMountedRef.current) setIsLoading(true);
    try {
      const res = await fetchIntelligenceCompanies({
        country: filterCountry || undefined,
        tier: filterTier || undefined,
        service: filterService || undefined,
        exclude_competitors: excludeCompetitors || undefined,
        has_decision_maker: hasDecisionMaker || undefined,
        search: searchQuery || undefined,
        page: 1,
        page_size: 50,
      });
      if (!isMountedRef.current) return;
      setCompanies(res.companies);
      setTierCounts(res.tier_counts || {});
    } catch (err) {
      if (!isMountedRef.current) return;
      setBannerMsg({ type: 'error', text: err instanceof Error ? err.message : 'Failed to load companies.' });
    } finally {
      if (isMountedRef.current) setIsLoading(false);
    }
  }, [filterCountry, filterTier, filterService, excludeCompetitors, hasDecisionMaker, searchQuery]);

  const loadDuplicates = useCallback(async () => {
    try {
      const res = await fetchIntelligenceDuplicates();
      if (!isMountedRef.current) return;
      setDuplicates(res.probable_duplicates || []);
    } catch {
      // non-fatal
    }
  }, []);

  // Keep fresh callback/filter refs to avoid stale closures without re-triggering effects
  const selectedMarketsRef = useRef(selectedMarkets);
  selectedMarketsRef.current = selectedMarkets;
  const selectedServicesRef = useRef(selectedServices);
  selectedServicesRef.current = selectedServices;
  const loadCompaniesRef = useRef(loadCompanies);
  loadCompaniesRef.current = loadCompanies;
  const loadDuplicatesRef = useRef(loadDuplicates);
  loadDuplicatesRef.current = loadDuplicates;
  const onPendingEnrichConsumedRef = useRef(onPendingEnrichConsumed);
  onPendingEnrichConsumedRef.current = onPendingEnrichConsumed;

  useEffect(() => {
    fetchIntelligenceTaxonomy()
      .then((t) => {
        if (isMountedRef.current) setTaxonomy(t);
      })
      .catch(() => {
        // retain defaults
      });
    loadDuplicates();
  }, [loadDuplicates]);

  useEffect(() => {
    loadCompanies();
  }, [loadCompanies]);

  useEffect(() => {
      const leadIdsBatch = Array.from(
        new Set((initialLeadIdsToEnrich || []).map((id) => (id || '').trim()).filter(Boolean))
      );
      if (leadIdsBatch.length === 0) {
        return;
      }

      const batchKey = leadIdsBatch.join(',');
      // Prevent duplicate API requests for repeated identical or already in-flight pending IDs
      if (inFlightBatchKeyRef.current === batchKey || lastConsumedBatchKeyRef.current === batchKey) {
        onPendingEnrichConsumedRef.current?.();
        return;
      }

      lastConsumedBatchKeyRef.current = batchKey;
      inFlightBatchKeyRef.current = batchKey;
      // Clear parent pending IDs cleanly without cancelling the started request
      onPendingEnrichConsumedRef.current?.();

      if (isMountedRef.current) {
        setIsEnriching(true);
        setBannerMsg({ type: 'info', text: `Enriching ${leadIdsBatch.length} discovered lead(s)...` });
      }

      enrichLeadsIntelligence({
        lead_ids: leadIdsBatch,
        target_markets: selectedMarketsRef.current,
        target_services: selectedServicesRef.current,
      })
        .then((res) => {
          if (!isMountedRef.current) return;
          setBannerMsg(formatEnrichmentBanner(res, 'company record(s)'));
          if (res.reports.length > 0) {
            setActiveReport(res.reports[0]);
            setDossierTab('overview');
          }
          loadCompaniesRef.current();
          loadDuplicatesRef.current();
        })
        .catch((err) => {
          if (!isMountedRef.current) return;
          setBannerMsg({ type: 'error', text: err instanceof Error ? err.message : 'Enrichment failed.' });
        })
        .finally(() => {
            inFlightBatchKeyRef.current = '';
            if (isMountedRef.current) {
              setIsEnriching(false);
            }
          });
    }, [initialLeadIdsToEnrich]);

  const toggleMarket = (m: string) => {
    setSelectedMarkets((prev) => (prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]));
  };

  const toggleService = (s: string) => {
    setSelectedServices((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));
  };

  const handleEnrichUrls = async () => {
    const urls = urlInput
      .split(/[\n,]+/)
      .map((u) => u.trim())
      .filter(Boolean);
    if (urls.length === 0) return;

    setIsEnriching(true);
    setBannerMsg(null);
    try {
      const res = await enrichLeadsIntelligence({
        urls,
        target_markets: selectedMarketsRef.current,
        target_services: selectedServicesRef.current,
      });
      if (!isMountedRef.current) return;
      setBannerMsg(formatEnrichmentBanner(res, 'company website(s)'));
      if (res.reports.length > 0) {
        setActiveReport(res.reports[0]);
        setDossierTab('overview');
      }
      if (res.failed_count > 0 && res.errors && res.errors.length > 0) {
        // Keep failed URLs in input for easy one-click recovery
        setUrlInput(res.errors.map((e) => e.target).join(', '));
      } else if (res.reports.length > 0) {
        setUrlInput('');
      }
      await loadCompaniesRef.current();
      await loadDuplicatesRef.current();
    } catch (err) {
      if (!isMountedRef.current) return;
      setBannerMsg({ type: 'error', text: err instanceof Error ? err.message : 'Intelligence enrichment failed.' });
    } finally {
      if (isMountedRef.current) {
        setIsEnriching(false);
      }
    }
  };

  const handleOpenDossier = async (companyId: string) => {
    try {
      const rep = await fetchCompanyIntelligenceReport(companyId);
      setActiveReport(rep);
      setDossierTab('overview');
    } catch (err) {
      setBannerMsg({ type: 'error', text: err instanceof Error ? err.message : 'Failed to load dossier.' });
    }
  };

  const handleReEnrich = async () => {
    if (!activeReport) return;
    setIsReEnriching(true);
    try {
      const updated = await reEnrichCompanyIntelligence(activeReport.company_id);
      setActiveReport(updated);
      setBannerMsg({ type: 'success', text: `Re-enriched ${updated.company.canonical_name} with fresh timestamped evidence.` });
      await loadCompanies();
    } catch (err) {
      setBannerMsg({ type: 'error', text: err instanceof Error ? err.message : 'Re-enrichment failed.' });
    } finally {
      setIsReEnriching(false);
    }
  };

  const handleResolveDuplicate = async (dup: DuplicateCandidate, action: 'merge' | 'keep_separate') => {
    try {
      await resolveIntelligenceDuplicate(dup.primary_company.id, dup.duplicate_company.id, action);
      setBannerMsg({
        type: 'success',
        text: action === 'merge' ? `Merged ${dup.duplicate_company.canonical_name} into ${dup.primary_company.canonical_name}.` : 'Marked companies as distinct.',
      });
      await loadDuplicates();
      await loadCompanies();
    } catch (err) {
      setBannerMsg({ type: 'error', text: err instanceof Error ? err.message : 'Duplicate resolution failed.' });
    }
  };

  const handleDownloadMarkdown = (report: LeadIntelligenceReport) => {
    const blob = new Blob([report.markdown_report], { type: 'text/markdown;charset=utf-8' });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `lead_intelligence_${report.company.canonical_domain}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  const serviceLabel = (key: string) =>
    taxonomy.target_services.find((s) => s.key === key)?.label || key;

  return (
    <div className="intel-panel">
      {/* 1. Target Markets, Agency Services & Direct URL Enrichment Card */}
      <div className="discovery-hero-card">
        <div className="discovery-header-row">
          <div className="discovery-title-group">
            <div className="discovery-icon-orb">
              <SparklesIcon size={20} />
            </div>
            <div className="discovery-title-text">
              <h2>
                Lead Intelligence Engine
                <span className="intel-pill-verified">Evidence-Driven · Zero Fabrication</span>
              </h2>
              <p>
                Verify company legitimacy, tech stack, decision-makers, pain points, buying signals, and explainable 100-point fit scores across USA, UK, Canada, Australia, and Germany.
              </p>
            </div>
          </div>
          <div className="intel-header-actions">
            {duplicates.length > 0 && (
              <button
                type="button"
                className="btn intel-btn-warning"
                onClick={() => setShowDuplicates((v) => !v)}
              >
                <AlertTriangleIcon size={14} /> {duplicates.length} Probable Duplicate(s)
              </button>
            )}
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => downloadIntelligenceCsv()}
              disabled={companies.length === 0}
            >
              <DownloadIcon size={14} /> Export CSV
            </button>
          </div>
        </div>

        {/* Target Markets & Agency Services Chips */}
        <div className="intel-chip-sections">
          <div className="intel-chip-group">
            <span className="intel-chip-label">Target Markets</span>
            <div className="intel-chip-row">
              {taxonomy.target_markets.map((m) => (
                <button
                  key={m}
                  type="button"
                  className={`intel-chip ${selectedMarkets.includes(m) ? 'intel-chip-active' : ''}`}
                  onClick={() => toggleMarket(m)}
                >
                  {m}
                </button>
              ))}
            </div>
          </div>

          <div className="intel-chip-group">
            <span className="intel-chip-label">Agency Service Alignment Focus</span>
            <div className="intel-chip-row">
              {taxonomy.target_services.map((s) => (
                <button
                  key={s.key}
                  type="button"
                  className={`intel-chip ${selectedServices.includes(s.key) ? 'intel-chip-active' : ''}`}
                  onClick={() => toggleService(s.key)}
                >
                  {s.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* On-Demand URL Analyzer */}
        <div className="intel-url-bar">
          <input
            type="text"
            className="intel-url-input"
            value={urlInput}
            onChange={(e) => setUrlInput(e.target.value)}
            placeholder="Enter one or more public company URLs (comma-separated, e.g. https://company.de, https://firm.co.uk)..."
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleEnrichUrls();
            }}
          />
          <button
            type="button"
            className="btn btn-primary intel-enrich-btn"
            onClick={handleEnrichUrls}
            disabled={isEnriching || !urlInput.trim()}
          >
            {isEnriching ? (
              <>
                <RefreshCwIcon size={14} className="spin-icon" /> Inspecting Public Evidence...
              </>
            ) : (
              <>
                <SearchIcon size={14} /> Run Lead Intelligence
              </>
            )}
          </button>
        </div>

        {bannerMsg && (
          <div className={`intel-banner intel-banner-${bannerMsg.type}`}>
            <span>{bannerMsg.text}</span>
            <button type="button" className="intel-icon-btn" onClick={() => setBannerMsg(null)}>
              <XIcon size={14} />
            </button>
          </div>
        )}
      </div>

      {/* Probable Duplicates Review Queue */}
      {showDuplicates && duplicates.length > 0 && (
        <div className="intel-card">
          <div className="intel-card-header">
            <h3>Probable Cross-Job Duplicate Companies (Human Confirmation Required)</h3>
            <button type="button" className="intel-icon-btn" onClick={() => setShowDuplicates(false)}>
              <XIcon size={16} />
            </button>
          </div>
          <div className="intel-dup-list">
            {duplicates.map((d) => (
              <div key={`${d.primary_company.id}-${d.duplicate_company.id}`} className="intel-dup-row">
                <div className="intel-dup-info">
                  <strong>{d.primary_company.canonical_name}</strong> ({d.primary_company.canonical_domain}) ↔{' '}
                  <strong>{d.duplicate_company.canonical_name}</strong> ({d.duplicate_company.canonical_domain})
                  <div className="intel-muted-sub">{d.match_reason} · Confidence {Math.round(d.confidence * 100)}%</div>
                </div>
                <div className="intel-dup-actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => handleResolveDuplicate(d, 'merge')}
                  >
                    Merge Canonical
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => handleResolveDuplicate(d, 'keep_separate')}
                  >
                    Keep Separate
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 2. Tier Summary & Filter Controls */}
      <div className="intel-card">
        <div className="intel-filter-bar">
          <div className="intel-tier-pills">
            <button
              type="button"
              className={`intel-tier-btn ${filterTier === '' ? 'active' : ''}`}
              onClick={() => setFilterTier('')}
            >
              All ({(tierCounts.tier_1 || 0) + (tierCounts.tier_2 || 0) + (tierCounts.tier_3 || 0) + (tierCounts.unscored || 0)})
            </button>
            <button
              type="button"
              className={`intel-tier-btn tier-1 ${filterTier === 'tier_1' ? 'active' : ''}`}
              onClick={() => setFilterTier('tier_1')}
            >
              Tier 1 ({tierCounts.tier_1 || 0})
            </button>
            <button
              type="button"
              className={`intel-tier-btn tier-2 ${filterTier === 'tier_2' ? 'active' : ''}`}
              onClick={() => setFilterTier('tier_2')}
            >
              Tier 2 ({tierCounts.tier_2 || 0})
            </button>
            <button
              type="button"
              className={`intel-tier-btn tier-3 ${filterTier === 'tier_3' ? 'active' : ''}`}
              onClick={() => setFilterTier('tier_3')}
            >
              Tier 3 ({tierCounts.tier_3 || 0})
            </button>
          </div>

          <div className="intel-filter-inputs">
            <input
              type="text"
              className="intel-filter-control"
              placeholder="Search company, domain, tech..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <select
              className="intel-filter-control"
              value={filterCountry}
              onChange={(e) => setFilterCountry(e.target.value)}
            >
              <option value="">All Markets</option>
              {taxonomy.target_markets.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
            <select
              className="intel-filter-control"
              value={filterService}
              onChange={(e) => setFilterService(e.target.value)}
            >
              <option value="">All Agency Services</option>
              {taxonomy.target_services.map((s) => (
                <option key={s.key} value={s.key}>{s.label}</option>
              ))}
            </select>
            <label className="intel-checkbox-label">
              <input
                type="checkbox"
                checked={excludeCompetitors}
                onChange={(e) => setExcludeCompetitors(e.target.checked)}
              />
              Hide Competitors
            </label>
            <label className="intel-checkbox-label">
              <input
                type="checkbox"
                checked={hasDecisionMaker}
                onChange={(e) => setHasDecisionMaker(e.target.checked)}
              />
              Has Decision-Maker
            </label>
          </div>
        </div>

        {/* 3. Ranked Canonical Companies Intelligence Table */}
        <div className="intel-table-wrap">
          {isLoading ? (
            <div className="intel-empty-state">Loading enriched companies...</div>
          ) : companies.length === 0 ? (
            <div className="intel-empty-state">
              No enriched companies yet. Enter a public company URL above or select leads from the Discovery Pipeline and click <strong>Enrich with Intelligence</strong>.
            </div>
          ) : (
            <table className="intel-table">
              <thead>
                <tr>
                  <th>Company &amp; Domain</th>
                  <th>Market &amp; Legitimacy</th>
                  <th>Fit Score &amp; Tier</th>
                  <th>Confidence</th>
                  <th>Top Service Fit</th>
                  <th>Tech &amp; Signals</th>
                  <th>Public Reach</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {companies.map((item) => {
                  const c = item.company;
                  const tier = item.qualification_tier || 'tier_3';
                  return (
                    <tr key={c.id}>
                      <td>
                        <div className="intel-co-name">
                          <BuildingIcon size={14} /> {c.canonical_name}
                          {c.is_competitor && <span className="intel-badge-competitor">Competitor</span>}
                        </div>
                        <div className="intel-muted-sub">
                          <GlobeIcon size={11} /> {c.canonical_domain}
                          {c.registration_id ? ` · ${c.registration_id}` : ''}
                        </div>
                      </td>
                      <td>
                        <div>{c.city ? `${c.city}, ` : ''}{c.country || 'Unconfirmed'}</div>
                        <div className="intel-muted-sub">
                          {c.legitimacy_status} · {c.activity_status}
                        </div>
                      </td>
                      <td>
                        <div className="intel-score-cell">
                          <span className={`intel-tier-tag ${tier}`}>
                            {item.total_score ?? '—'}/100 · {tier.replace('_', ' ').toUpperCase()}
                          </span>
                        </div>
                      </td>
                      <td>
                        <span className="intel-mono">
                          {item.confidence_score !== null && item.confidence_score !== undefined
                            ? `${Math.round(item.confidence_score * 100)}%`
                            : '—'}
                        </span>
                      </td>
                      <td>
                        <div className="intel-pill-wrap">
                          {item.recommended_services.length > 0 ? (
                            item.recommended_services.slice(0, 2).map((s) => (
                              <span key={s} className="intel-pill-inferred">{serviceLabel(s)}</span>
                            ))
                          ) : (
                            <span className="intel-muted-sub">None confirmed</span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="intel-pill-wrap">
                          {item.top_technologies.slice(0, 3).map((t) => (
                            <span key={t} className="intel-pill-tech">{t}</span>
                          ))}
                        </div>
                        <div className="intel-muted-sub">
                          {item.buying_signal_count} buying · {item.pain_point_count} inferred gaps · {item.evidence_count} facts
                        </div>
                      </td>
                      <td>
                        <div className="intel-muted-sub">
                          {item.decision_maker_count} exec(s) · {item.verified_email_count} email(s)
                        </div>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary intel-row-btn"
                          onClick={() => handleOpenDossier(c.id)}
                        >
                          <EyeIcon size={13} /> Dossier
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* 4. Slide-Over Intelligence Dossier Modal */}
      {activeReport && (
        <div className="intel-modal-backdrop" role="dialog" aria-modal="true">
          <div className="intel-dossier-modal">
            <div className="intel-dossier-header">
              <div>
                <h3>
                  {activeReport.company.canonical_name}
                  <span className={`intel-tier-tag ${activeReport.score.qualification_tier}`}>
                    {activeReport.score.total_score}/100 · {activeReport.score.qualification_tier.replace('_', ' ').toUpperCase()}
                  </span>
                </h3>
                <p className="intel-muted-sub">
                  {activeReport.company.canonical_domain} · Generated {activeReport.generated_at} · Confidence {Math.round(activeReport.score.confidence_score * 100)}%
                </p>
              </div>
              <div className="intel-dossier-top-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={handleReEnrich}
                  disabled={isReEnriching}
                >
                  <RefreshCwIcon size={13} className={isReEnriching ? 'spin-icon' : ''} /> Re-Enrich
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => handleDownloadMarkdown(activeReport)}
                >
                  <DownloadIcon size={13} /> .MD Report
                </button>
                {onNavigateToOutreach && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      setActiveReport(null);
                      onNavigateToOutreach();
                    }}
                  >
                    Review Outreach Gate
                  </button>
                )}
                <button type="button" className="intel-icon-btn" onClick={() => setActiveReport(null)}>
                  <XIcon size={18} />
                </button>
              </div>
            </div>

            <div className="intel-dossier-tabs">
              <button
                type="button"
                className={`intel-tab ${dossierTab === 'overview' ? 'active' : ''}`}
                onClick={() => setDossierTab('overview')}
              >
                Score &amp; Summary
              </button>
              <button
                type="button"
                className={`intel-tab ${dossierTab === 'facts' ? 'active' : ''}`}
                onClick={() => setDossierTab('facts')}
              >
                <CheckCircleIcon size={13} /> Verified Facts ({activeReport.verified_facts.length})
              </button>
              <button
                type="button"
                className={`intel-tab ${dossierTab === 'opportunities' ? 'active' : ''}`}
                onClick={() => setDossierTab('opportunities')}
              >
                <SparklesIcon size={13} /> Inferred Opportunities ({activeReport.inferred_opportunities.length})
              </button>
              <button
                type="button"
                className={`intel-tab ${dossierTab === 'report' ? 'active' : ''}`}
                onClick={() => setDossierTab('report')}
              >
                Markdown Report
              </button>
            </div>

            <div className="intel-dossier-body">
              {dossierTab === 'overview' && (
                <div className="intel-section-stack">
                  <div className="intel-summary-box">{activeReport.summary_text}</div>

                  {activeReport.company.registration_id && !activeReport.company.registry_verified && (
                    <div className="intel-epistemic-note inferred">
                      <strong>Registration ID ({activeReport.company.registration_id}):</strong> Registration identifier extracted from website; official registry verification not performed.
                    </div>
                  )}

                  {activeReport.score.contradictions && activeReport.score.contradictions.length > 0 && (
                    <div className="intel-penalty-box">
                      <AlertTriangleIcon size={15} />
                      <div>
                        <strong>Evidence Contradictions Detected:</strong>
                        {activeReport.score.contradictions.map((cNote, idx) => (
                          <div key={idx}>{cNote}</div>
                        ))}
                      </div>
                    </div>
                  )}

                  {activeReport.score.penalties.length > 0 && (
                    <div className="intel-penalty-box">
                      <ShieldAlertIcon size={15} />
                      <div>
                        {activeReport.score.penalties.map((p) => (
                          <div key={p.code}>
                            <strong>{p.code} ({p.points_delta})</strong>: {p.reason}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {activeReport.verified_buying_signals.length > 0 && (
                    <div>
                      <h4>Current Verified Buying Signals ({activeReport.verified_buying_signals.length})</h4>
                      <div className="intel-evidence-list">
                        {activeReport.verified_buying_signals.map((bs) => (
                          <div key={bs.id} className="intel-evidence-card">
                            <div className="intel-evidence-top">
                              <span className="intel-pill-verified">CURRENT · {bs.category}</span>
                              <strong>{bs.title}</strong>
                              <span className="intel-mono">({Math.round(bs.confidence * 100)}% conf)</span>
                            </div>
                            <div>{bs.explanation}</div>
                            <div className="intel-muted-sub">
                              Freshness: {bs.freshness_status || 'current'}
                              {bs.evidence_date ? ` · Date: ${bs.evidence_date}` : ''} · Observed {bs.observed_at}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <h4>Explainable 100-Point Breakdown (Zero Points for Missing Evidence)</h4>
                  <div className="intel-breakdown-list">
                    {activeReport.score.breakdown.map((dim) => (
                      <div key={dim.dimension} className="intel-breakdown-item">
                        <div className="intel-breakdown-row">
                          <strong>{dim.dimension}</strong>
                          <span className="intel-mono">{dim.points_awarded} / {dim.max_points} pts</span>
                        </div>
                        <div className="intel-muted-sub">{dim.rationale}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {dossierTab === 'facts' && (
                <div className="intel-section-stack">
                  <div className="intel-epistemic-note verified">
                    All entries below were directly observed from public pages with recorded URLs and timestamps.
                  </div>

                  <h4>Public Contacts &amp; Decision-Makers ({activeReport.contacts.length})</h4>
                  {activeReport.contacts.length === 0 ? (
                    <div className="intel-muted-sub">No publicly listed contacts observed (zero fabricated contacts).</div>
                  ) : (
                    <div className="intel-evidence-list">
                      {activeReport.contacts.map((c) => {
                        const contactEv = activeReport.verified_facts.find((e) => e.id === c.evidence_id);
                        const contactSource = contactEv?.source_url || c.profile_url;
                        return (
                          <div key={c.id} className="intel-evidence-card">
                            <div>
                              <span className="intel-pill-verified">{c.contact_type}</span>{' '}
                              <strong>{c.full_name || c.email || c.phone || 'Public Contact Form'}</strong>
                              {c.role_title ? ` — ${c.role_title}` : ''}
                            </div>
                            <div className="intel-muted-sub">
                              {c.email ? `Email: ${c.email} (${c.email_verification_status}; mailbox_verified: ${c.mailbox_verified ? 'true' : 'false'}) ` : ''}
                              {c.phone ? `Phone: ${c.phone} ` : ''}
                              {contactSource && (
                                <>
                                  ·{' '}
                                  <a href={contactSource} target="_blank" rel="noreferrer" className="intel-link">
                                    {contactSource} <ExternalLinkIcon size={11} />
                                  </a>{' '}
                                </>
                              )}
                              · Observed {c.observed_at}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  <h4>Current Verified Buying Signals ({activeReport.verified_buying_signals.length})</h4>
                  {activeReport.verified_buying_signals.length === 0 ? (
                    <div className="intel-muted-sub">No current verified buying signals observed.</div>
                  ) : (
                    <div className="intel-evidence-list">
                      {activeReport.verified_buying_signals.map((bs) => {
                        const citeUrl = bs.evidence_ids
                          .map((eid) => activeReport.verified_facts.find((e) => e.id === eid)?.source_url)
                          .find(Boolean);
                        return (
                          <div key={bs.id} className="intel-evidence-card">
                            <div className="intel-evidence-top">
                              <span className="intel-pill-verified">BUYING SIGNAL · {bs.freshness_status || 'current'}</span>
                              <strong>{bs.title}</strong>
                              <span className="intel-mono">({Math.round(bs.confidence * 100)}% conf)</span>
                            </div>
                            <div>{bs.explanation}</div>
                            <div className="intel-muted-sub">
                              {citeUrl && (
                                <>
                                  <a href={citeUrl} target="_blank" rel="noreferrer" className="intel-link">
                                    {citeUrl} <ExternalLinkIcon size={11} />
                                  </a>{' '}
                                  ·{' '}
                                </>
                              )}
                              {bs.evidence_date ? `Date: ${bs.evidence_date} · ` : ''}Observed {bs.observed_at}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  <h4>Detected Tech Stack ({activeReport.tech_stack.length})</h4>
                  <div className="intel-pill-wrap">
                    {activeReport.tech_stack.length === 0 ? (
                      <span className="intel-muted-sub">No deterministic tech signatures matched.</span>
                    ) : (
                      activeReport.tech_stack.map((t) => (
                        <span key={t.id} className="intel-pill-tech">
                          {t.technology}{t.version ? ` ${t.version}` : ''} ({t.category}
                          {t.evidence_strength ? ` · ${t.evidence_strength}` : ''}
                          {t.context ? ` · ${t.context}` : ''})
                        </span>
                      ))
                    )}
                  </div>

                  <h4>Atomic Verified Evidence Trail ({activeReport.verified_facts.length})</h4>
                  <div className="intel-evidence-list">
                    {activeReport.verified_facts.map((ev) => (
                      <div key={ev.id} className="intel-evidence-card">
                        <div className="intel-evidence-top">
                          <span className="intel-pill-verified">{ev.category}</span>
                          <strong>{ev.claim_key}:</strong> {ev.claim_value}
                        </div>
                        {ev.evidence_snippet && (
                          <div className="intel-snippet">{ev.evidence_snippet}</div>
                        )}
                        <div className="intel-muted-sub">
                          <a href={ev.source_url} target="_blank" rel="noreferrer" className="intel-link">
                            {ev.source_url} <ExternalLinkIcon size={11} />
                          </a>{' '}
                          · {ev.extraction_method} · {ev.observed_at}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {dossierTab === 'opportunities' && (
                <div className="intel-section-stack">
                  <div className="intel-epistemic-note inferred">
                    Entries below are <strong>Inferred Agency Opportunities</strong> derived strictly from cited verified facts — never presented as confirmed client intent. Human review is required before drafting outreach.
                  </div>
                  {activeReport.inferred_opportunities.length === 0 ? (
                    <div className="intel-muted-sub">No evidence-linked agency opportunities inferred.</div>
                  ) : (
                    <div className="intel-evidence-list">
                      {activeReport.inferred_opportunities.map((op) => (
                        <div key={op.id} className="intel-evidence-card inferred">
                          <div className="intel-evidence-top">
                            <span className="intel-pill-inferred">INFERRED · {op.signal_class}</span>
                            <strong>{op.title}</strong>
                            <span className="intel-mono">({Math.round(op.confidence * 100)}% conf)</span>
                          </div>
                          <div>{op.explanation}</div>
                          <div className="intel-muted-sub">
                            Cites {op.evidence_ids.length} verified evidence item(s) · Observed {op.observed_at}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {dossierTab === 'report' && (
                <pre className="intel-markdown-pre">{activeReport.markdown_report}</pre>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

