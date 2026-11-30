import {
  LeadRecord,
  ResearchRequest,
  ResearchResponse,
  OutreachDraftRequest,
  OutreachDraftResponse,
  OutreachDraft,
  SendOutreachRequest,
  SendOutreachResponse,
  ProvidersResponse,
  OutreachHistoryResponse,
  HistoryFilterParams,
  DiscoveryPlan,
  DiscoveryJob,
  DiscoveryJobResponse,
  DiscoveredLeadsResponse,
  SearchProvidersResponse,
  AIProviderConfig,
  LeadTransferResponse,
  UpdateDraftRequest,
  OutreachDraftsListResponse,
  IntelligenceTaxonomy,
  IntelligenceEnrichRequest,
  IntelligenceEnrichResponse,
  CompaniesListResponse,
  LeadIntelligenceReport,
  DuplicatesReviewResponse,
} from '../types/agent';

export interface HealthResponse {
  status: string;
  service: string;
  version?: string;
  provider?: string;
  demo_mode?: boolean;
}

export const BACKEND_BASE_URL = 'http://127.0.0.1:8000';

let cachedSessionToken: string | null = null;

/**
 * Retrieves the local FastAPI session authentication token.
 * 1. Checks memory cache.
 * 2. Attempts Tauri v2 IPC command `get_session_token`.
 * 3. In Vite dev mode, queries the dev middleware endpoint `/__agentdesk_auth_token`.
 * 4. Checks window.__AGENTDESK_TOKEN__ fallback.
 */
export async function getSessionToken(): Promise<string | null> {
  if (cachedSessionToken) {
    return cachedSessionToken;
  }

  // 1. Try Tauri v2 IPC command
  try {
    const { invoke } = await import('@tauri-apps/api/core');
    const token = await invoke<string>('get_session_token');
    if (token && typeof token === 'string' && token.trim().length > 0) {
      cachedSessionToken = token.trim();
      return cachedSessionToken;
    }
  } catch {
    // Non-Tauri environment or command unavailable
  }

  // 2. Try Vite dev server middleware
  try {
    const res = await fetch('/__agentdesk_auth_token');
    if (res.ok) {
      const data = await res.json();
      if (data?.token && typeof data.token === 'string' && data.token.trim().length > 0) {
        cachedSessionToken = data.token.trim();
        return cachedSessionToken;
      }
    }
  } catch {
    // Vite dev server token endpoint unavailable
  }

  // 3. Injected global fallback
  if (typeof window !== 'undefined' && (window as unknown as { __AGENTDESK_TOKEN__?: string }).__AGENTDESK_TOKEN__) {
    cachedSessionToken = (window as unknown as { __AGENTDESK_TOKEN__?: string }).__AGENTDESK_TOKEN__ || null;
    return cachedSessionToken;
  }

  return null;
}

/**
 * Manually sets or resets the local session authentication token (useful for tests and initialization).
 */
export function setSessionToken(token: string | null): void {
  cachedSessionToken = token;
}

/**
 * Authenticated fetch helper for backend API requests.
 * Automatically injects the Authorization: Bearer <token> header.
 */
export async function authFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const token = await getSessionToken();
  const headers = new Headers(init?.headers || {});
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  return fetch(input, {
    ...init,
    headers,
  });
}

export async function fetchHealth(timeoutMs: number = 2500): Promise<HealthResponse> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${BACKEND_BASE_URL}/health`, {
      method: 'GET',
      headers: {
        'Accept': 'application/json',
      },
      signal: controller.signal,
    });

    if (!response.ok) {
      throw new Error(`Health check returned status ${response.status}`);
    }

    const data: HealthResponse = await response.json();
    return data;
  } finally {
    clearTimeout(timeoutId);
  }
}

/**
 * Execute lead research request via FastAPI backend.
 */
export async function searchLeads(request: ResearchRequest, timeoutMs: number = 15000): Promise<ResearchResponse> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await authFetch(`${BACKEND_BASE_URL}/api/research/leads`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
      body: JSON.stringify(request),
      signal: controller.signal,
    });

    if (!response.ok) {
      let errorDetail = `Backend error (${response.status})`;
      try {
        const errorJson = await response.json();
        if (errorJson.detail) {
          if (typeof errorJson.detail === 'string') {
            errorDetail = errorJson.detail;
          } else if (Array.isArray(errorJson.detail)) {
            errorDetail = errorJson.detail.map((d: any) => d.msg || JSON.stringify(d)).join(', ');
          }
        }
      } catch {
        // Fallback to text status
      }
      throw new Error(errorDetail);
    }

    const data: ResearchResponse = await response.json();
    return data;
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error('Research request timed out after 15 seconds.');
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

/**
 * Serializes and triggers browser/desktop CSV download for the provided lead records.
 * Uses FastAPI /api/research/export-csv with client-side fallback.
 */
export async function downloadLeadsCsv(leads: LeadRecord[]): Promise<void> {
  if (!leads || leads.length === 0) {
    throw new Error('No lead records to export.');
  }

  let csvContent = '';

  try {
    const response = await authFetch(`${BACKEND_BASE_URL}/api/research/export-csv`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ leads }),
    });

    if (response.ok) {
      csvContent = await response.text();
    } else {
      throw new Error(`Export API returned status ${response.status}`);
    }
  } catch {
    // Client-side RFC 4180 CSV generation fallback
    const headers = [
      'ID',
      'Company Name',
      'Contact Name',
      'Contact Role',
      'Email',
      'Website',
      'Industry',
      'Location',
      'Source URL',
      'Description',
      'Verified Fields',
      'Source Note',
      'Created At',
    ];
    const escapeCsv = (val: string) => `"${(val || '').replace(/"/g, '""')}"`;
    const rows = leads.map((lead) =>
      [
        escapeCsv(lead.id),
        escapeCsv(lead.company_name),
        escapeCsv(lead.contact_name),
        escapeCsv(lead.contact_role),
        escapeCsv(lead.email),
        escapeCsv(lead.website),
        escapeCsv(lead.industry),
        escapeCsv(lead.location),
        escapeCsv(lead.source_url || ''),
        escapeCsv(lead.description || ''),
        escapeCsv(lead.verified_fields ? lead.verified_fields.join(', ') : ''),
        escapeCsv(lead.source_note),
        escapeCsv(lead.created_at),
      ].join(',')
    );
    csvContent = [headers.join(','), ...rows].join('\r\n');
  }

  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `agentdesk_leads_${Date.now()}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

/**
 * Fetch available AI drafting providers and configuration options.
 */
export async function fetchAIProviders(): Promise<ProvidersResponse> {
  try {
    const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/providers`, {
      method: 'GET',
      headers: {
        'Accept': 'application/json',
      },
    });
    if (!response.ok) {
      throw new Error(`Failed to fetch AI providers (${response.status})`);
    }
    return await response.json();
  } catch (err) {
    // Fallback to built-in provider if offline
    return {
      providers: [
        {
          id: 'template',
          name: 'Built-in Grounded Drafter',
          description: 'Deterministic, zero-leakage drafter using strictly verified public metadata. Fast & offline-ready.',
          requires_key: false,
          is_available: true,
        },
      ],
      dispatch: {
        mode: 'simulation',
        is_live: false,
        display_name: 'Simulation Mode (Safe Offline)',
        from_email: 'simulation@agentdesk.local',
        is_configured: true,
        notice: 'Simulation mode: No real emails are delivered.',
      },
    };
  }
}

/**
 * Request AI-powered personalized outreach drafting for selected leads.
 */
export async function draftOutreach(
  request: OutreachDraftRequest,
  timeoutMs: number = 30000
): Promise<OutreachDraftResponse> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/draft`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
      body: JSON.stringify(request),
      signal: controller.signal,
    });

    if (!response.ok) {
      let errorDetail = `Outreach drafting error (${response.status})`;
      try {
        const errorJson = await response.json();
        if (errorJson.detail) {
          errorDetail = typeof errorJson.detail === 'string'
            ? errorJson.detail
            : JSON.stringify(errorJson.detail);
        }
      } catch {
        // Fallback to status text
      }
      throw new Error(errorDetail);
    }

    return await response.json();
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error('Outreach drafting request timed out after 30 seconds.');
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

/**
 * Dispatches outreach email through the human approval safety gate.
 * Requires approved === true and a genuine verified recipient email.
 */
export async function sendOutreach(request: SendOutreachRequest): Promise<SendOutreachResponse> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/send`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    },
    body: JSON.stringify(request),
  });

  if (!response.ok) {
    let errorDetail = `Outreach dispatch failed (${response.status})`;
    try {
      const errorJson = await response.json();
      if (errorJson.detail) {
        errorDetail = typeof errorJson.detail === 'string'
          ? errorJson.detail
          : JSON.stringify(errorJson.detail);
      }
    } catch {
      // Fallback
    }
    throw new Error(errorDetail);
  }

  return await response.json();
}

/**
 * Fetches outreach history with filtering, searching, and pagination.
 */
export async function fetchOutreachHistory(
  params: HistoryFilterParams = {},
  timeoutMs: number = 10000
): Promise<OutreachHistoryResponse> {
  const queryParts: string[] = [];
  if (params.status) queryParts.push(`status=${encodeURIComponent(params.status)}`);
  if (params.query) queryParts.push(`query=${encodeURIComponent(params.query)}`);
  if (params.start_date) queryParts.push(`start_date=${encodeURIComponent(params.start_date)}`);
  if (params.end_date) queryParts.push(`end_date=${encodeURIComponent(params.end_date)}`);
  if (params.page !== undefined) queryParts.push(`page=${params.page}`);
  if (params.page_size !== undefined) queryParts.push(`page_size=${params.page_size}`);

  const queryString = queryParts.length > 0 ? `?${queryParts.join('&')}` : '';
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/history${queryString}`, {
      method: 'GET',
      headers: {
        'Accept': 'application/json',
      },
      signal: controller.signal,
    });

    if (!response.ok) {
      let detail = `Failed to fetch outreach history (${response.status})`;
      try {
        const errorJson = await response.json();
        if (errorJson.detail) detail = String(errorJson.detail);
      } catch {
        // use fallback
      }
      throw new Error(detail);
    }

    return await response.json();
  } catch (err: unknown) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error('History request timed out after 10 seconds.');
    }
    throw err;
  } finally {
    clearTimeout(timeoutId);
  }
}

/**
 * Downloads outreach history as CSV, passing any active search/filter parameters.
 */
export async function downloadHistoryCsv(params: HistoryFilterParams = {}): Promise<void> {
  const queryParts: string[] = [];
  if (params.status) queryParts.push(`status=${encodeURIComponent(params.status)}`);
  if (params.query) queryParts.push(`query=${encodeURIComponent(params.query)}`);
  if (params.start_date) queryParts.push(`start_date=${encodeURIComponent(params.start_date)}`);
  if (params.end_date) queryParts.push(`end_date=${encodeURIComponent(params.end_date)}`);

  const queryString = queryParts.length > 0 ? `?${queryParts.join('&')}` : '';

  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/history/export-csv${queryString}`, {
    method: 'GET',
    headers: {
      'Accept': 'text/csv',
    },
  });

  if (!response.ok) {
    let detail = `Failed to export history CSV (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  const csvContent = await response.text();
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `outreach_history_${Date.now()}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

/**
 * Parses natural-language prompt into structured DiscoveryPlan with clarification check.
 */
export async function generateDiscoveryPlan(
  prompt: string,
  aiConfig?: AIProviderConfig
): Promise<DiscoveryPlan> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/discovery/plan`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    },
    body: JSON.stringify({ prompt, ai_config: aiConfig }),
  });

  if (!response.ok) {
    let detail = `Failed to generate discovery plan (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Fetches availability and configuration status of supported search sources.
 */
export async function fetchSearchProviders(): Promise<SearchProvidersResponse> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/discovery/providers`, {
    method: 'GET',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    throw new Error(`Failed to fetch search providers (${response.status})`);
  }

  return await response.json();
}

/**
 * Creates and starts a background discovery job.
 */
export async function createDiscoveryJob(
  plan: DiscoveryPlan,
  searchProvider: string = 'auto',
  aiConfig?: AIProviderConfig
): Promise<DiscoveryJob> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/discovery/jobs`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    },
    body: JSON.stringify({
      plan,
      search_provider: searchProvider,
      ai_config: aiConfig,
    }),
  });

  if (!response.ok) {
    let detail = `Failed to start discovery job (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Retrieves the current status, progress telemetry, and recent leads of a discovery job.
 */
export async function fetchDiscoveryJob(jobId: string): Promise<DiscoveryJobResponse> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/discovery/jobs/${encodeURIComponent(jobId)}`, {
    method: 'GET',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    throw new Error(`Failed to fetch discovery job (${response.status})`);
  }

  return await response.json();
}

/**
 * Cooperatively cancels a running discovery job.
 */
export async function cancelDiscoveryJob(jobId: string): Promise<DiscoveryJob> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/discovery/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: 'POST',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    throw new Error(`Failed to cancel discovery job (${response.status})`);
  }

  return await response.json();
}

/**
 * Fetches paginated, searchable, and filtered leads discovered by a job.
 */
export async function fetchDiscoveredLeads(
  jobId: string,
  params: {
    page?: number;
    pageSize?: number;
    search?: string;
    country?: string;
    city?: string;
    category?: string;
    emailStatus?: string;
    sortBy?: string;
    sortOrder?: string;
  } = {}
): Promise<DiscoveredLeadsResponse> {
  const queryParts: string[] = [];
  if (params.page) queryParts.push(`page=${params.page}`);
  if (params.pageSize) queryParts.push(`page_size=${params.pageSize}`);
  if (params.search) queryParts.push(`search=${encodeURIComponent(params.search)}`);
  if (params.country) queryParts.push(`country=${encodeURIComponent(params.country)}`);
  if (params.city) queryParts.push(`city=${encodeURIComponent(params.city)}`);
  if (params.category) queryParts.push(`category=${encodeURIComponent(params.category)}`);
  if (params.emailStatus) queryParts.push(`email_status=${encodeURIComponent(params.emailStatus)}`);
  if (params.sortBy) queryParts.push(`sort_by=${encodeURIComponent(params.sortBy)}`);
  if (params.sortOrder) queryParts.push(`sort_order=${encodeURIComponent(params.sortOrder)}`);

  const queryString = queryParts.length > 0 ? `?${queryParts.join('&')}` : '';

  const response = await authFetch(
    `${BACKEND_BASE_URL}/api/discovery/jobs/${encodeURIComponent(jobId)}/leads${queryString}`,
    {
      method: 'GET',
      headers: {
        'Accept': 'application/json',
      },
    }
  );

  if (!response.ok) {
    throw new Error(`Failed to fetch discovered leads (${response.status})`);
  }

  return await response.json();
}

/**
 * Downloads discovered leads as RFC 4180 CSV.
 */
export async function downloadDiscoveredLeadsCsv(
  jobId: string,
  search?: string,
  emailStatus?: string
): Promise<void> {
  const queryParts: string[] = [];
  if (search) queryParts.push(`search=${encodeURIComponent(search)}`);
  if (emailStatus) queryParts.push(`email_status=${encodeURIComponent(emailStatus)}`);

  const queryString = queryParts.length > 0 ? `?${queryParts.join('&')}` : '';

  const response = await authFetch(
    `${BACKEND_BASE_URL}/api/discovery/jobs/${encodeURIComponent(jobId)}/export-csv${queryString}`,
    {
      method: 'GET',
      headers: {
        'Accept': 'text/csv',
      },
    }
  );

  if (!response.ok) {
    throw new Error(`Failed to export discovered leads CSV (${response.status})`);
  }

  const csvContent = await response.text();
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.setAttribute('download', `discovered_leads_${jobId}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

/**
 * Transfers selected discovered leads to the personalized software development outreach drafting workflow.
 * Supports duplicate prevention and custom tone/services options.
 */
export async function transferLeadsToOutreach(
  jobId: string,
  leadIds: string[],
  options?: {
    serviceOffering?: string;
    tone?: 'professional' | 'consultative' | 'concise';
    senderName?: string;
    senderCompany?: string;
    aiConfig?: AIProviderConfig;
    preventDuplicates?: boolean;
  }
): Promise<LeadTransferResponse> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/discovery/transfer-outreach`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    },
    body: JSON.stringify({
      job_id: jobId,
      lead_ids: leadIds,
      service_offering: options?.serviceOffering || "Custom software development, IoT systems, and cloud architecture",
      tone: options?.tone || "professional",
      sender_name: options?.senderName || "AgentDesk Operator",
      sender_company: options?.senderCompany || "AgentDesk",
      ai_config: options?.aiConfig,
      prevent_duplicates: options?.preventDuplicates ?? true,
    }),
  });

  if (!response.ok) {
    let detail = `Failed to transfer leads to outreach (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Fetches paginated, filtered outreach drafts from persistent storage.
 */
export async function fetchOutreachDrafts(
  status?: string,
  search?: string,
  page: number = 1,
  pageSize: number = 25
): Promise<OutreachDraftsListResponse> {
  const queryParts: string[] = [`page=${page}`, `page_size=${pageSize}`];
  if (status && status !== 'all') queryParts.push(`status=${encodeURIComponent(status)}`);
  if (search && search.trim()) queryParts.push(`search=${encodeURIComponent(search.trim())}`);

  const queryString = `?${queryParts.join('&')}`;
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts${queryString}`, {
    method: 'GET',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    throw new Error(`Failed to fetch outreach drafts (${response.status})`);
  }

  return await response.json();
}

/**
 * Fetches a single outreach draft by ID.
 */
export async function fetchOutreachDraft(draftId: string): Promise<OutreachDraft> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts/${encodeURIComponent(draftId)}`, {
    method: 'GET',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    throw new Error(`Failed to fetch outreach draft ${draftId} (${response.status})`);
  }

  return await response.json();
}

/**
 * Updates an outreach draft (subject, body, recipient).
 */
export async function updateOutreachDraft(
  draftId: string,
  updates: UpdateDraftRequest
): Promise<OutreachDraft> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts/${encodeURIComponent(draftId)}`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    },
    body: JSON.stringify(updates),
  });

  if (!response.ok) {
    let detail = `Failed to update draft (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Explicitly approves an outreach draft for human-controlled dispatch.
 */
export async function approveOutreachDraft(draftId: string): Promise<OutreachDraft> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts/${encodeURIComponent(draftId)}/approve`, {
    method: 'POST',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    let detail = `Failed to approve draft (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Reverts approval status of a draft back to 'drafted'.
 */
export async function unapproveOutreachDraft(draftId: string): Promise<OutreachDraft> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts/${encodeURIComponent(draftId)}/unapprove`, {
    method: 'POST',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    let detail = `Failed to unapprove draft (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Rejects / discards an outreach draft.
 */
export async function discardOutreachDraft(
  draftId: string,
  reason?: string
): Promise<OutreachDraft> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts/${encodeURIComponent(draftId)}/discard`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept': 'application/json',
    },
    body: JSON.stringify({ reason }),
  });

  if (!response.ok) {
    let detail = `Failed to discard draft (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }

  return await response.json();
}

/**
 * Deletes an outreach draft.
 */
export async function deleteOutreachDraft(draftId: string): Promise<{ deleted: boolean; draft_id: string }> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/outreach/drafts/${encodeURIComponent(draftId)}`, {
    method: 'DELETE',
    headers: {
      'Accept': 'application/json',
    },
  });

  if (!response.ok) {
    throw new Error(`Failed to delete draft (${response.status})`);
  }

  return await response.json();
}

// ==============================================================================
// Phase A.3 — Lead Intelligence Engine API Client
// ==============================================================================

export async function fetchIntelligenceTaxonomy(): Promise<IntelligenceTaxonomy> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/intelligence/taxonomy`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(`Failed to load intelligence taxonomy (${response.status})`);
  }
  return await response.json();
}

export async function enrichLeadsIntelligence(
  request: IntelligenceEnrichRequest
): Promise<IntelligenceEnrichResponse> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/intelligence/enrich`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(request),
  });
  if (!response.ok) {
    let detail = `Lead intelligence enrichment failed (${response.status})`;
    try {
      const err = await response.json();
      if (err.detail) detail = String(err.detail);
    } catch {
      // fallback
    }
    throw new Error(detail);
  }
  return await response.json();
}

export interface IntelligenceCompaniesFilter {
  country?: string;
  tier?: string;
  min_score?: number;
  service?: string;
  tech?: string;
  exclude_competitors?: boolean;
  has_decision_maker?: boolean;
  search?: string;
  page?: number;
  page_size?: number;
}

export async function fetchIntelligenceCompanies(
  filters: IntelligenceCompaniesFilter = {}
): Promise<CompaniesListResponse> {
  const params = new URLSearchParams();
  if (filters.country) params.set('country', filters.country);
  if (filters.tier) params.set('tier', filters.tier);
  if (filters.min_score !== undefined) params.set('min_score', String(filters.min_score));
  if (filters.service) params.set('service', filters.service);
  if (filters.tech) params.set('tech', filters.tech);
  if (filters.exclude_competitors) params.set('exclude_competitors', 'true');
  if (filters.has_decision_maker) params.set('has_decision_maker', 'true');
  if (filters.search) params.set('search', filters.search);
  if (filters.page) params.set('page', String(filters.page));
  if (filters.page_size) params.set('page_size', String(filters.page_size));

  const qs = params.toString() ? `?${params.toString()}` : '';
  const response = await authFetch(`${BACKEND_BASE_URL}/api/intelligence/companies${qs}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(`Failed to fetch intelligence companies (${response.status})`);
  }
  return await response.json();
}

export async function fetchCompanyIntelligenceReport(companyId: string): Promise<LeadIntelligenceReport> {
  const response = await authFetch(
    `${BACKEND_BASE_URL}/api/intelligence/companies/${encodeURIComponent(companyId)}`,
    { method: 'GET', headers: { Accept: 'application/json' } }
  );
  if (!response.ok) {
    throw new Error(`Failed to fetch intelligence report (${response.status})`);
  }
  return await response.json();
}

export async function reEnrichCompanyIntelligence(companyId: string): Promise<LeadIntelligenceReport> {
  const response = await authFetch(
    `${BACKEND_BASE_URL}/api/intelligence/companies/${encodeURIComponent(companyId)}/re-enrich`,
    { method: 'POST', headers: { Accept: 'application/json' } }
  );
  if (!response.ok) {
    throw new Error(`Failed to re-enrich company (${response.status})`);
  }
  return await response.json();
}

export async function fetchIntelligenceDuplicates(): Promise<DuplicatesReviewResponse> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/intelligence/duplicates`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!response.ok) {
    throw new Error(`Failed to fetch duplicate candidates (${response.status})`);
  }
  return await response.json();
}

export async function resolveIntelligenceDuplicate(
  primaryCompanyId: string,
  duplicateCompanyId: string,
  action: 'merge' | 'keep_separate'
): Promise<{ status: string; action: string }> {
  const response = await authFetch(`${BACKEND_BASE_URL}/api/intelligence/duplicates/resolve`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      primary_company_id: primaryCompanyId,
      duplicate_company_id: duplicateCompanyId,
      action,
    }),
  });
  if (!response.ok) {
    throw new Error(`Failed to resolve duplicate (${response.status})`);
  }
  return await response.json();
}

export async function downloadIntelligenceCsv(companyIds?: string[]): Promise<void> {
  const qs = companyIds && companyIds.length > 0 ? `?company_ids=${encodeURIComponent(companyIds.join(','))}` : '';
  const response = await authFetch(`${BACKEND_BASE_URL}/api/intelligence/export-csv${qs}`, {
    method: 'GET',
  });
  if (!response.ok) {
    throw new Error(`Failed to export intelligence CSV (${response.status})`);
  }
  const blob = await response.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'agentdesk_lead_intelligence.csv';
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}
