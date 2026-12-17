/* REST + SSE adapter for the FastAPI server. The UI only talks to window.JP_API. */
(function () {
  const BASE = window.JP_BASE || '';
  let token = null;
  try { token = localStorage.getItem('jp_token'); } catch (e) {}
  async function call(method, path, body, headers) {
    const r = await fetch(BASE + path, {
      method, headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(headers || {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = null; try { data = await r.json(); } catch (e) {}
    if (!r.ok) {
      const d = data && data.detail;
      const msg = Array.isArray(d) ? d.map(x => (x.loc || []).slice(-1)[0] + ': ' + x.msg).join('; ') : (d || r.statusText);
      const err = new Error(msg); err.status = r.status; throw err;
    }
    return data;
  }
  const g = p => call('GET', p), po = (p, b) => call('POST', p, b || undefined);
  const API = {
    call,
    async upload(file) {
      if (file.size > 5 * 1024 * 1024) throw new Error('File is larger than 5 MB');
      const r = await fetch(BASE + '/uploads', { method: 'POST', headers: { Authorization: 'Bearer ' + token, 'X-Filename': file.name.replace(/[^\w. -]/g, '_'), 'Content-Type': 'application/octet-stream' }, body: file });
      const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail || 'Upload failed'); return d;
    },
    mode: 'server', demo: false,
    async init() { try { const h = await g('/health'); this.demo = !!h.demo; } catch (e) {} return this.demo; },
    async demoAccounts() { if (!this.demo) return null; try { return await g('/demo/accounts'); } catch (e) { return null; } },
    async session() { if (!token) return null; try { return await g('/me'); } catch (e) { token = null; return null; } },
    async login(email, password) { const r = await po('/auth/login', { email, password }); if (r.mfa_required) return r; token = r.token; try { localStorage.setItem('jp_token', token); } catch (e) {} return r.user; },
    async login2fa(mfa_token, code) { const r = await po('/auth/login/2fa', { mfa_token, code }); token = r.token; try { localStorage.setItem('jp_token', token); } catch (e) {} return r.user; },
    async register(b) { const r = await po('/auth/register', b); token = r.token; try { localStorage.setItem('jp_token', token); } catch (e) {} return r.user; },
    logout() { token = null; try { localStorage.removeItem('jp_token'); } catch (e) {} },
    currencies: () => g('/fx/currencies').then(r => r.currencies),
    quote: (currency, amount, method = 'card') => po('/fx/quote', { currency, amount, method }),
    projects: () => g('/projects'), project: id => g('/projects/' + id), createProject: b => po('/projects', b),
    timeline: id => g(`/projects/${id}/timeline`), fundings: id => g(`/projects/${id}/fundings`), members: id => g(`/projects/${id}/members`),
    fund: (pid, quote_id, method = 'card', phone) => call('POST', `/projects/${pid}/fund`, { quote_id, method, phone }, { 'Idempotency-Key': 'k' + Math.random().toString(36).slice(2) + Date.now() }),
    payNow: (f, ok) => po(`/dev/simulate-funding/${f.provider_ref}?ok=${ok}`),
    adminMarkReceived: (id, bank_ref) => po(`/admin/fundings/${id}/mark-received`, { bank_ref }), adminUnmatched: () => g('/admin/unmatched'), adminSimulateStray: () => po('/dev/simulate-stray', {}),
    adminAllocate: (id, project_id) => po(`/admin/unmatched/${id}/allocate`, { project_id }), adminRefund: (id, reference) => po(`/admin/unmatched/${id}/refund`, { reference }),
    addMilestone: (pid, b) => po(`/projects/${pid}/milestones`, b), milestone: id => g('/milestones/' + id),
    evidence: (id, b) => po(`/milestones/${id}/evidence`, b), verify: id => po(`/milestones/${id}/verify`),
    approve: id => po(`/milestones/${id}/approve`), reject: (id, reason) => po(`/milestones/${id}/reject`, { reason }), retry: id => po(`/milestones/${id}/retry-payout`),
    vendors: () => g('/vendors'), createVendor: b => po('/vendors', b),
    addViewer: (pid, email) => po(`/projects/${pid}/viewers`, { email }), addInspector: (pid, email) => po(`/projects/${pid}/inspectors`, { email }),
    notifications: () => g('/notifications'), markRead: () => po('/notifications/read'),
    vendorDashboard: () => g('/vendor/dashboard'), inspectorQueue: () => g('/inspector/queue'),
    adminStats: () => g('/admin/stats'), adminUsers: () => g('/admin/users'), adminVendors: () => g('/admin/vendors'),
    adminPayouts: () => g('/admin/payouts'), adminFundings: () => g('/admin/fundings'), adminAudit: () => g('/admin/audit'), adminLedger: () => g('/admin/ledger'),
    verifyVendor: id => po(`/admin/vendors/${id}/verify`), suspendVendor: id => po(`/admin/vendors/${id}/suspend`),
    verifyKyc: id => po(`/admin/users/${id}/kyc`), settlePayout: (id, ok) => po(`/admin/payouts/${id}/settle?ok=${ok}`),
    subscribe(handler) {
      let es, stop = false;
      const open = async () => {
        if (stop) return;
        try {
          const { ticket } = await po('/events/ticket');
          es = new EventSource(`${BASE}/events?ticket=${encodeURIComponent(ticket)}`);
          es.onopen = () => handler({ type: 'live', ok: true });
          es.onmessage = e => { try { handler(JSON.parse(e.data)); } catch (x) {} };
          es.onerror = () => { es.close(); handler({ type: 'live', ok: false }); setTimeout(open, 3000); };
        } catch (e) { handler({ type: 'live', ok: false }); setTimeout(open, 5000); }
      };
      open();
      return () => { stop = true; if (es) es.close(); };
    },
  };
  window.JP_API = API;
})();
