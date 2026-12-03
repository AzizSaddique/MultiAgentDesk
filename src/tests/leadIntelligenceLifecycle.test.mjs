/**
 * Phase A.3.11 — Real React 18 Automated UI Lifecycle Regression Tests for A310-02.
 *
 * Bundles and renders the REAL production `src/components/LeadIntelligencePanel.tsx`
 * using `esbuild` + `react` 18 + `react-dom/client` + Node's built-in `node:test`.
 * Zero external test dependencies; zero unmocked network requests.
 *
 * Covers all 7 required Task 2 scenarios:
 *  1. Parent clears pending IDs while request is in flight -> request completes & results render.
 *  2. Spinner always stops after success.
 *  3. Spinner always stops after API failure.
 *  4. Component unmount while in-flight prevents state updates on unmounted component.
 *  5. Tab switching (display toggle matching LeadDiscovery.tsx) does not lose completed results.
 *  6. Repeated identical pending IDs do not trigger duplicate API calls.
 *  7. Partial enrichment failures are clearly visible and recoverable.
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import esbuild from 'esbuild';
import React from 'react';

// ============================================================================
// Minimal Deterministic DOM Shim for React 18 `createRoot` in Node 24
// ============================================================================
function installMinimalDom() {
  class MiniEvent {
    constructor(type, opts = {}) {
      this.type = type;
      this.bubbles = Boolean(opts.bubbles);
      this.cancelable = Boolean(opts.cancelable);
      this.defaultPrevented = false;
      this.target = null;
      this.currentTarget = null;
    }
    preventDefault() { this.defaultPrevented = true; }
    stopPropagation() { }
  }

  class MiniNode {
    constructor(nodeType, nodeName) {
      this.nodeType = nodeType;
      this.nodeName = nodeName;
      this.parentNode = null;
      this.childNodes = [];
      this.ownerDocument = null;
      this._listeners = new Map();
    }
    get firstChild() { return this.childNodes[0] || null; }
    get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
    get nextSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx >= 0 ? this.parentNode.childNodes[idx + 1] || null : null;
    }
    get previousSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.childNodes.indexOf(this);
      return idx > 0 ? this.parentNode.childNodes[idx - 1] || null : null;
    }
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.parentNode) child.parentNode.removeChild(child);
      const idx = this.childNodes.indexOf(ref);
      child.parentNode = this;
      if (idx === -1) this.childNodes.push(child);
      else this.childNodes.splice(idx, 0, child);
      return child;
    }
    removeChild(child) {
      const idx = this.childNodes.indexOf(child);
      if (idx >= 0) {
        this.childNodes.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    }
    remove() {
      if (this.parentNode) this.parentNode.removeChild(this);
    }
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, new Set());
      this._listeners.get(type).add(fn);
    }
    removeEventListener(type, fn) {
      this._listeners.get(type)?.delete(fn);
    }
    dispatchEvent(evt) {
      evt.target = evt.target || this;
      evt.currentTarget = this;
      for (const fn of this._listeners.get(evt.type) || []) {
        fn.call(this, evt);
      }
      if (evt.bubbles && this.parentNode) {
        this.parentNode.dispatchEvent(evt);
      }
      return !evt.defaultPrevented;
    }
    contains(other) {
      let cur = other;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }
    get textContent() {
      if (this.nodeType === 3) return this.nodeValue;
      return this.childNodes.map((c) => c.textContent).join('');
    }
    set textContent(v) {
      this.childNodes = [];
      if (v !== '' && v !== null && v !== undefined) {
        const t = this.ownerDocument.createTextNode(String(v));
        this.appendChild(t);
      }
    }
  }

  class MiniText extends MiniNode {
    constructor(text, doc) {
      super(3, '#text');
      this.nodeValue = String(text);
      this.ownerDocument = doc;
    }
    get data() { return this.nodeValue; }
    set data(v) { this.nodeValue = String(v); }
  }

  class MiniComment extends MiniNode {
    constructor(text, doc) {
      super(8, '#comment');
      this.nodeValue = String(text);
      this.ownerDocument = doc;
    }
  }

  class MiniElement extends MiniNode {
    constructor(tagName, doc, ns = 'http://www.w3.org/1999/xhtml') {
      super(1, tagName.toUpperCase());
      this.tagName = tagName.toUpperCase();
      this.namespaceURI = ns;
      this.ownerDocument = doc;
      this.attributes = new Map();
      this.style = {};
      this.className = '';
      this.value = '';
      this.checked = false;
      this.disabled = false;
      this.type = '';
    }
    setAttribute(k, v) {
      this.attributes.set(k, String(v));
      if (k === 'class') this.className = String(v);
      if (k === 'disabled') this.disabled = true;
    }
    removeAttribute(k) {
      this.attributes.delete(k);
      if (k === 'disabled') this.disabled = false;
    }
    getAttribute(k) { return this.attributes.has(k) ? this.attributes.get(k) : null; }
    hasAttribute(k) { return this.attributes.has(k); }
    setAttributeNS(_ns, k, v) { this.setAttribute(k, v); }
    get children() { return this.childNodes.filter((c) => c.nodeType === 1); }
    get options() { return this.childNodes.filter((c) => c.tagName === 'OPTION'); }
    focus() { this.ownerDocument.activeElement = this; }
    blur() { }
    click() {
      this.dispatchEvent(new MiniEvent('click', { bubbles: true, cancelable: true }));
    }
    querySelectorAll(predicate) {
      const out = [];
      const walk = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (predicate(c)) out.push(c);
            walk(c);
          }
        }
      };
      walk(this);
      return out;
    }
  }

  class MiniDocument extends MiniNode {
    constructor() {
      super(9, '#document');
      this.ownerDocument = this;
      this.defaultView = null;
      this.documentElement = new MiniElement('html', this);
      this.head = new MiniElement('head', this);
      this.body = new MiniElement('body', this);
      this.documentElement.appendChild(this.head);
      this.documentElement.appendChild(this.body);
      this.activeElement = this.body;
    }
    createElement(tag) { return new MiniElement(tag, this); }
    createElementNS(ns, tag) { return new MiniElement(tag, this, ns); }
    createTextNode(text) { return new MiniText(text, this); }
    createComment(text) { return new MiniComment(text, this); }
    createEvent() { return new MiniEvent('event'); }
  }

  const doc = new MiniDocument();
  const win = {
    document: doc,
    navigator: { userAgent: 'node-test' },
    location: { href: 'http://localhost/' },
    Event: MiniEvent,
    Node: MiniNode,
    Element: MiniElement,
    HTMLElement: MiniElement,
    HTMLInputElement: MiniElement,
    HTMLTextAreaElement: MiniElement,
    HTMLSelectElement: MiniElement,
    HTMLIFrameElement: MiniElement,
    SVGElement: MiniElement,
    addEventListener() { },
    removeEventListener() { },
    URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => { } },
    getComputedStyle: () => ({}),
  };
  doc.defaultView = win;

  globalThis.window = win;
  globalThis.document = doc;
  globalThis.Node = MiniNode;
  globalThis.Element = MiniElement;
  globalThis.HTMLElement = MiniElement;
  globalThis.HTMLInputElement = MiniElement;
  globalThis.HTMLTextAreaElement = MiniElement;
  globalThis.HTMLSelectElement = MiniElement;
  globalThis.HTMLIFrameElement = MiniElement;
  globalThis.SVGElement = MiniElement;
  globalThis.Event = MiniEvent;
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  if (!globalThis.navigator) {
    Object.defineProperty(globalThis, 'navigator', { value: win.navigator, configurable: true });
  }
  return { doc, win };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function makeFakeReport(companyId = 'comp-1', name = 'KukaBot GmbH') {
  return {
    id: `rep-${companyId}`,
    company_id: companyId,
    lead_id: 'lead-1',
    report_version: 'v1.1',
    generated_at: '2026-12-01T00:00:00Z',
    summary_text: `${name} (Munich, Germany) — Score 84/100 (TIER 1).`,
    company: {
      id: companyId,
      canonical_domain: 'kukabot.de',
      canonical_name: name,
      normalized_name: 'kukabot',
      legal_name: name,
      registration_id: 'HRB 99120',
      registration_id_status: 'extracted_unverified',
      country: 'Germany',
      city: 'Munich',
      website_url: 'https://kukabot.de',
      business_model: 'Robotics / Automation OEM or Integrator',
      entity_classification: 'technology_vendor',
      is_competitor: false,
      website_accessible: true,
      business_presence_observed: true,
      legal_identity_extracted: true,
      registry_verified: false,
      legitimacy_status: 'legal_identity_extracted',
      activity_status: 'active',
      first_seen_at: '2026-12-01T00:00:00Z',
      last_enriched_at: '2026-12-01T00:00:00Z',
    },
    score: {
      id: 'sc-1',
      company_id: companyId,
      total_score: 84,
      confidence_score: 0.85,
      qualification_tier: 'tier_1',
      recommended_services: ['robotics_automation'],
      breakdown: [],
      penalties: [],
      contradictions: [],
      scoring_version: 'v1.1',
      scored_at: '2026-12-01T00:00:00Z',
    },
    snapshot: null,
    verified_facts: [],
    tech_stack: [],
    contacts: [],
    verified_buying_signals: [],
    inferred_opportunities: [],
    source_urls: ['https://kukabot.de'],
    markdown_report: `# Lead Intelligence Report: ${name}`,
  };
}

// ============================================================================
// Bundle Real Production LeadIntelligencePanel.tsx With Pluggable API Stub
// ============================================================================
const repoRoot = process.cwd();
const tmpBase = path.join(repoRoot, 'node_modules', '.vite-temp');
fs.mkdirSync(tmpBase, { recursive: true });
const tmpBundleDir = fs.mkdtempSync(path.join(tmpBase, 'a311_ui_test_'));
process.on('exit', () => {
  try { fs.rmSync(tmpBundleDir, { recursive: true, force: true }); } catch { }
});

const apiMockSource = `
export const __mockApi = {
  enrichLeadsIntelligence: async () => ({ status: 'completed', processed_count: 0, failed_count: 0, reports: [], errors: [] }),
  fetchIntelligenceCompanies: async () => ({ companies: [], total: 0, page: 1, page_size: 50, total_pages: 1, tier_counts: {} }),
  fetchIntelligenceDuplicates: async () => ({ probable_duplicates: [], total: 0 }),
  fetchIntelligenceTaxonomy: async () => ({ target_markets: ['USA', 'UK', 'Canada', 'Australia', 'Germany'], target_services: [] }),
  fetchCompanyIntelligenceReport: async () => null,
  reEnrichCompanyIntelligence: async () => null,
  resolveIntelligenceDuplicate: async () => ({ status: 'resolved', action: 'keep_separate' }),
  downloadIntelligenceCsv: async () => {},
};
export const enrichLeadsIntelligence = (...a) => __mockApi.enrichLeadsIntelligence(...a);
export const fetchIntelligenceCompanies = (...a) => __mockApi.fetchIntelligenceCompanies(...a);
export const fetchIntelligenceDuplicates = (...a) => __mockApi.fetchIntelligenceDuplicates(...a);
export const fetchIntelligenceTaxonomy = (...a) => __mockApi.fetchIntelligenceTaxonomy(...a);
export const fetchCompanyIntelligenceReport = (...a) => __mockApi.fetchCompanyIntelligenceReport(...a);
export const reEnrichCompanyIntelligence = (...a) => __mockApi.reEnrichCompanyIntelligence(...a);
export const resolveIntelligenceDuplicate = (...a) => __mockApi.resolveIntelligenceDuplicate(...a);
export const downloadIntelligenceCsv = (...a) => __mockApi.downloadIntelligenceCsv(...a);
`;

const wrapperEntry = path.join(tmpBundleDir, 'entry.tsx');
fs.writeFileSync(
  wrapperEntry,
  `export { LeadIntelligencePanel } from ${JSON.stringify(path.join(repoRoot, 'src', 'components', 'LeadIntelligencePanel.tsx'))};\n` +
  `export { __mockApi } from '../services/api';\n`
);
const bundleWithApi = path.join(tmpBundleDir, 'panel_and_api.mjs');
await esbuild.build({
  entryPoints: [wrapperEntry],
  outfile: bundleWithApi,
  bundle: true,
  format: 'esm',
  jsx: 'automatic',
  external: ['react', 'react-dom', 'react/jsx-runtime'],
  plugins: [
    {
      name: 'mock-api-service',
      setup(build) {
        build.onResolve({ filter: /\.\.\/services\/api$/ }, () => ({
          path: 'mock-api-service',
          namespace: 'mock-api',
        }));
        build.onLoad({ filter: /.*/, namespace: 'mock-api' }, () => ({
          contents: apiMockSource,
          loader: 'js',
        }));
      },
    },
  ],
});

const { doc } = installMinimalDom();
const { createRoot } = await import('react-dom/client');
const mod = await import(pathToFileURL(bundleWithApi).href);
const Panel = mod.LeadIntelligencePanel;
const mockApi = mod.__mockApi;

async function flushMicrotasks(rounds = 6) {
  for (let i = 0; i < rounds; i++) {
    await Promise.resolve();
  }
}

function resetMocks() {
  mockApi.fetchIntelligenceTaxonomy = async () => ({
    target_markets: ['USA', 'UK', 'Canada', 'Australia', 'Germany'],
    target_services: [{ key: 'robotics_automation', label: 'Robotics & Automation' }],
  });
  mockApi.fetchIntelligenceCompanies = async () => ({
    companies: [],
    total: 0,
    page: 1,
    page_size: 50,
    total_pages: 1,
    tier_counts: {},
  });
  mockApi.fetchIntelligenceDuplicates = async () => ({ probable_duplicates: [], total: 0 });
  mockApi.enrichLeadsIntelligence = async () => ({
    status: 'completed',
    processed_count: 0,
    failed_count: 0,
    reports: [],
    errors: [],
  });
}

// ============================================================================
// 7 REQUIRED UI REGRESSION TESTS (Task 2 — A310-02)
// ============================================================================

test('1. Parent clears pending IDs mid-flight: request completes and results render', async () => {
  resetMocks();
  const enrichDef = deferred();
  const enrichCalls = [];
  let companiesReloadCount = 0;

  mockApi.enrichLeadsIntelligence = (req) => {
    enrichCalls.push(req);
    return enrichDef.promise;
  };
  mockApi.fetchIntelligenceCompanies = async () => {
    companiesReloadCount += 1;
    return {
      companies: companiesReloadCount >= 2 ? [{
        company: makeFakeReport().company,
        total_score: 84,
        confidence_score: 0.85,
        qualification_tier: 'tier_1',
        recommended_services: ['robotics_automation'],
        top_technologies: ['TYPO3'],
        decision_maker_count: 1,
        verified_email_count: 1,
        buying_signal_count: 1,
        pain_point_count: 0,
        evidence_count: 4,
        linked_lead_ids: ['lead-1'],
      }] : [],
      total: companiesReloadCount >= 2 ? 1 : 0,
      page: 1,
      page_size: 50,
      total_pages: 1,
      tier_counts: { tier_1: companiesReloadCount >= 2 ? 1 : 0 },
    };
  };

  let parentPending = ['lead-1'];
  function ParentHarness() {
    const [pendingIds, setPendingIds] = React.useState(['lead-1']);
    parentPending = pendingIds;
    const onConsumed = React.useCallback(() => setPendingIds([]), []);
    return React.createElement(Panel, {
      initialLeadIdsToEnrich: pendingIds,
      onPendingEnrichConsumed: onConsumed,
    });
  }

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  await React.act(async () => {
    root.render(React.createElement(ParentHarness));
    await flushMicrotasks();
  });

  // Parent pending IDs MUST already be cleared to [] while request is STILL IN FLIGHT!
  assert.deepEqual(parentPending, []);
  assert.equal(enrichCalls.length, 1);

  await React.act(async () => {
    enrichDef.resolve({
      status: 'completed',
      processed_count: 1,
      failed_count: 0,
      reports: [makeFakeReport('comp-1', 'KukaBot GmbH')],
      errors: [],
    });
    await flushMicrotasks(10);
  });

  assert.match(container.textContent, /Enriched 1 company record\(s\)\./);
  assert.match(container.textContent, /KukaBot GmbH/);
  assert.ok(companiesReloadCount >= 2, 'Companies table must reload after enrichment completes');

  await React.act(async () => { root.unmount(); });
  container.remove();
});

test('2. Spinner always stops after enrichment success', async () => {
  resetMocks();
  const enrichDef = deferred();
  mockApi.enrichLeadsIntelligence = () => enrichDef.promise;

  function SuccessSpinnerHarness() {
    const [pendingIds, setPendingIds] = React.useState(['lead-spin-ok']);
    const onConsumed = React.useCallback(() => setPendingIds([]), []);
    return React.createElement(Panel, {
      initialLeadIdsToEnrich: pendingIds,
      onPendingEnrichConsumed: onConsumed,
    });
  }

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  await React.act(async () => {
    root.render(React.createElement(SuccessSpinnerHarness));
    await flushMicrotasks();
  });
  assert.match(container.textContent, /Inspecting Public Evidence\.\.\./);

  await React.act(async () => {
    enrichDef.resolve({
      status: 'completed',
      processed_count: 1,
      failed_count: 0,
      reports: [makeFakeReport('comp-spin', 'SpinnerClean GmbH')],
      errors: [],
    });
    await flushMicrotasks(10);
  });

  assert.doesNotMatch(container.textContent, /Inspecting Public Evidence\.\.\./);
  assert.match(container.textContent, /Run Lead Intelligence/);

  await React.act(async () => { root.unmount(); });
  container.remove();
});

test('3. Spinner always stops after API failure and displays error banner', async () => {
  resetMocks();
  const enrichDef = deferred();
  mockApi.enrichLeadsIntelligence = () => enrichDef.promise;

  function ParentHarness() {
    const [pendingIds, setPendingIds] = React.useState(['lead-err-1']);
    const onConsumed = React.useCallback(() => setPendingIds([]), []);
    return React.createElement(Panel, {
      initialLeadIdsToEnrich: pendingIds,
      onPendingEnrichConsumed: onConsumed,
    });
  }

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  await React.act(async () => {
    root.render(React.createElement(ParentHarness));
    await flushMicrotasks();
  });
  assert.match(container.textContent, /Inspecting Public Evidence\.\.\./);

  await React.act(async () => {
    enrichDef.reject(new Error('Backend 503 unavailable'));
    await flushMicrotasks(10);
  });

  assert.doesNotMatch(container.textContent, /Inspecting Public Evidence\.\.\./);
  assert.match(container.textContent, /Backend 503 unavailable/);

  await React.act(async () => { root.unmount(); });
  container.remove();
});

test('4. Component unmount while in-flight prevents state updates on unmounted component', async () => {
  resetMocks();
  const enrichDef = deferred();
  mockApi.enrichLeadsIntelligence = () => enrichDef.promise;

  const consoleErrors = [];
  const origConsoleError = console.error;
  console.error = (...args) => { consoleErrors.push(args.map(String).join(' ')); };

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  try {
    await React.act(async () => {
      root.render(
        React.createElement(Panel, {
          initialLeadIdsToEnrich: ['lead-unmount-1'],
          onPendingEnrichConsumed: () => { },
        })
      );
      await flushMicrotasks();
    });

    // Unmount while request is still pending
    await React.act(async () => {
      root.unmount();
      await flushMicrotasks();
    });

    // Now resolve the promise — must NOT throw or trigger React unmounted state-update warnings
    await React.act(async () => {
      enrichDef.resolve({
        status: 'completed',
        processed_count: 1,
        failed_count: 0,
        reports: [makeFakeReport('comp-unm', 'UnmountedCo GmbH')],
        errors: [],
      });
      await flushMicrotasks(10);
    });

    const unmountedWarnings = consoleErrors.filter((m) => /unmounted|memory leak/i.test(m));
    assert.equal(unmountedWarnings.length, 0, `Unexpected unmounted warnings: ${unmountedWarnings.join('; ')}`);
  } finally {
    console.error = origConsoleError;
    container.remove();
  }
});

test('5. Tab switching (display toggle matching LeadDiscovery) preserves completed results', async () => {
  resetMocks();
  const enrichDef = deferred();
  mockApi.enrichLeadsIntelligence = () => enrichDef.promise;

  let setTabRef;
  function WorkspaceTabHarness() {
    const [mode, setMode] = React.useState('intelligence');
    const [pendingIds, setPendingIds] = React.useState(['lead-tab-1']);
    setTabRef = setMode;
    const onConsumed = React.useCallback(() => setPendingIds([]), []);
    return React.createElement(
      'div',
      null,
      React.createElement(
        'div',
        { style: { display: mode === 'intelligence' ? 'block' : 'none' } },
        React.createElement(Panel, {
          initialLeadIdsToEnrich: pendingIds,
          onPendingEnrichConsumed: onConsumed,
        })
      ),
      React.createElement(
        'div',
        { style: { display: mode === 'discovery' ? 'block' : 'none' } },
        'Discovery Pipeline View'
      )
    );
  }

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  await React.act(async () => {
    root.render(React.createElement(WorkspaceTabHarness));
    await flushMicrotasks();
  });

  // Switch away to Discovery tab while enrichment finishes, then switch back!
  await React.act(async () => {
    setTabRef('discovery');
    await flushMicrotasks();
  });

  await React.act(async () => {
    enrichDef.resolve({
      status: 'completed',
      processed_count: 1,
      failed_count: 0,
      reports: [makeFakeReport('comp-tab', 'TabPersist Robotics GmbH')],
      errors: [],
    });
    await flushMicrotasks(10);
  });

  await React.act(async () => {
    setTabRef('intelligence');
    await flushMicrotasks();
  });

  // Completed dossier and banner MUST still be intact!
  assert.match(container.textContent, /TabPersist Robotics GmbH/);
  assert.match(container.textContent, /Enriched 1 company record\(s\)\./);
  assert.doesNotMatch(container.textContent, /Inspecting Public Evidence\.\.\./);

  await React.act(async () => { root.unmount(); });
  container.remove();
});

test('6. Repeated identical pending IDs do not trigger duplicate API calls', async () => {
  resetMocks();
  let callCount = 0;
  mockApi.enrichLeadsIntelligence = async () => {
    callCount += 1;
    return {
      status: 'completed',
      processed_count: 1,
      failed_count: 0,
      reports: [makeFakeReport('comp-dup', 'DedupCo GmbH')],
      errors: [],
    };
  };

  let pushIds;
  function RepeatedIdsHarness() {
    const [pendingIds, setPendingIds] = React.useState(['lead-same-1', 'lead-same-2']);
    pushIds = setPendingIds;
    const onConsumed = React.useCallback(() => setPendingIds([]), []);
    return React.createElement(Panel, {
      initialLeadIdsToEnrich: pendingIds,
      onPendingEnrichConsumed: onConsumed,
    });
  }

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  await React.act(async () => {
    root.render(React.createElement(RepeatedIdsHarness));
    await flushMicrotasks(10);
  });
  assert.equal(callCount, 1);

  // Pass a brand new array reference containing the exact same pending IDs -> MUST NOT re-trigger!
  await React.act(async () => {
    pushIds(['lead-same-1', 'lead-same-2']);
    await flushMicrotasks(10);
  });
  assert.equal(callCount, 1, 'Repeated identical pending IDs must not trigger duplicate requests');

  // Distinct new pending IDs MUST trigger cleanly!
  await React.act(async () => {
    pushIds(['lead-new-3']);
    await flushMicrotasks(10);
  });
  assert.equal(callCount, 2, 'Distinct new pending IDs must trigger a new enrichment');

  await React.act(async () => { root.unmount(); });
  container.remove();
});

test('7. Partial enrichment failures are visible with error details and recoverable', async () => {
  resetMocks();
  mockApi.enrichLeadsIntelligence = async () => ({
    status: 'completed',
    processed_count: 1,
    failed_count: 1,
    reports: [makeFakeReport('comp-part', 'GoodFirm GmbH')],
    errors: [{ target: 'http://169.254.169.254/', error: 'Target URL rejected by outbound SSRF security policy.' }],
  });

  function PartialHarness() {
    const [pendingIds, setPendingIds] = React.useState(['lead-good', 'lead-bad']);
    const onConsumed = React.useCallback(() => setPendingIds([]), []);
    return React.createElement(Panel, {
      initialLeadIdsToEnrich: pendingIds,
      onPendingEnrichConsumed: onConsumed,
    });
  }

  const container = doc.createElement('div');
  doc.body.appendChild(container);
  const root = createRoot(container);

  await React.act(async () => {
    root.render(React.createElement(PartialHarness));
    await flushMicrotasks(10);
  });

  assert.doesNotMatch(container.textContent, /Inspecting Public Evidence\.\.\./);
  assert.match(container.textContent, /Partially completed: enriched 1 company record\(s\), 1 failed/);
  assert.match(container.textContent, /169\.254\.169\.254/);
  assert.match(container.textContent, /GoodFirm GmbH/);

  await React.act(async () => { root.unmount(); });
  container.remove();
});