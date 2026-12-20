/* JengaPay web app. Plain JS, no build step. Talks only to window.JP_API (REST+SSE or the in-browser demo). */
(function () {
  const API = window.JP_API;
  const $ = (s, el = document) => el.querySelector(s);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const kes = n => { n = Number(n || 0); return 'KES ' + n.toLocaleString('en-KE', Number.isInteger(n) ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  const kesR = n => 'KES ' + Math.round(Number(n || 0)).toLocaleString('en-KE');
  const num = (n, d = 2) => Number(n || 0).toLocaleString('en-US', { maximumFractionDigits: d });
  const ago = iso => { const s = Math.max(1, (Date.now() - new Date(iso)) / 1000); if (s < 60) return 'just now'; if (s < 3600) return Math.floor(s / 60) + ' min ago'; if (s < 86400) return Math.floor(s / 3600) + ' h ago'; return Math.floor(s / 86400) + ' d ago'; };
  const ROLE = { diaspora: 'Sender abroad', family: 'Family member', vendor: 'Vendor', inspector: 'Site inspector', admin: 'Admin' };
  const KIND = { house_build: 'House build', business_startup: 'Business start-up', land: 'Land', farming: 'Farming', service: 'Service or trade', school_fees: 'School fees', medical: 'Medical', voucher: 'Gift voucher', goods: 'Goods order', other: 'Other' };
  const NAV = {
    diaspora: [['projects', 'Projects'], ['vendors', 'Vendors']], family: [['projects', 'Projects']], vendor: [['dashboard', 'My business']], inspector: [['queue', 'Site checks']],
    admin: [['overview', 'Overview'], ['a-vendors', 'Vendors'], ['a-users', 'People'], ['a-payouts', 'Payouts'], ['a-fundings', 'Funding'], ['a-unmatched', 'Unmatched'], ['a-ledger', 'Ledger'], ['a-audit', 'Activity']],
  };
  const GROUP = {};   // route name -> top menu key, for roles whose menu groups several pages
  const HOME = { diaspora: 'home', family: 'home', vendor: 'dashboard', inspector: 'queue', admin: 'overview' };
  const MS = { PLANNED: ['Planned', ''], SUBMITTED: ['Evidence in', 'warn'], VERIFIED: ['Verified', 'info'], PAYOUT_PENDING: ['Paying', 'info'], PAID: ['Paid', 'ok'], PAYOUT_FAILED: ['Payout failed', 'bad'] };
  const STEPS = ['Evidence', 'Verified', 'Approved', 'Paid'];
  const DONE = { PLANNED: 0, SUBMITTED: 1, VERIFIED: 2, PAYOUT_PENDING: 3, PAYOUT_FAILED: 3, PAID: 4 };
  const PLANS = {
    house_build: [['Site clearing and survey', 5], ['Foundation and slab', 20], ['Walling to ring beam', 25], ['Roofing and gutters', 20], ['Electrical and plumbing', 15], ['Finishes and fittings', 15]],
    business_startup: [['Licences and permits', 10], ['Shop fit-out', 30], ['Equipment', 30], ['Opening stock', 30]],
    school_fees: [['Term 1 fees', 34], ['Term 2 fees', 33], ['Term 3 fees', 33]],
    land: [['Deposit', 20], ['Balance on transfer', 80]],
    farming: [['Land preparation and ploughing', 20], ['Seeds, seedlings and fertiliser', 30], ['Irrigation and water', 25], ['Labour: planting, weeding, spraying', 15], ['Harvest and storage', 10]],
    service: [['Tools and equipment', 40], ['Materials and supplies', 40], ['Launch and marketing', 20]],
  };
  const EVTXT = { project_created: 'Project created', funding_started: 'Payment started', funding_succeeded: 'Funds received into escrow', funding_failed: 'Payment failed', milestone_created: 'Milestone added', evidence_added: 'Evidence submitted', milestone_verified: 'Inspector verified the work', milestone_rejected: 'Sent back for rework', payout_created: 'Payment approved', payout_succeeded: 'Payment delivered to vendor', payout_failed: 'Payout failed, funds returned to escrow', inspector_added: 'Inspector added', viewer_added: 'Family member added', vendor_verified: 'Vendor verified', kyc_verified: 'Identity verified', vendor_suspended: 'Vendor suspended', payout_manual_settle: 'Payout settled by admin', unmatched_payment: 'Payment received that could not be matched', unmatched_refunded: 'Unmatched payment refunded', bank_marked_received: 'Bank transfer confirmed' };
  const METH = [['mpesa_stk', 'M-Pesa prompt', 'We ask your phone for the PIN'], ['mpesa_paybill', 'M-Pesa Paybill', 'Pay from any M-Pesa line'], ['bank', 'Bank transfer', 'Wire from your bank'], ['card', 'Card', 'Visa or Mastercard']];
  const EVK = { photo: 'Photo', receipt: 'Receipt', delivery_note: 'Delivery note', voucher: 'Voucher code', partner_txn: 'Store till receipt' };
  let qiv;
  const ML = Object.fromEntries(METH.map(m => [m[0], m[1]]));

  const st = { user: null, route: { name: 'auth' }, back: [], tab: 'milestones', live: false, notifs: { unread: 0, items: [] }, pop: false, seq: 0, accounts: null, demo: false, unsub: null, filter: 'All' };
  const icon = { bell: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8"/><path d="M10 21a2 2 0 0 0 4 0"/></svg>' };
  const logo = '<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="4" width="17" height="8" rx="2" fill="var(--brand)"/><rect x="12" y="14" width="17" height="8" rx="2" fill="var(--accent)"/><rect x="3" y="24" width="17" height="5" rx="2" fill="var(--brand)" opacity=".55"/></svg>';

  /* ---------- helpers ---------- */
  function toast(title, body, bad) {
    let box = $('.toasts'); if (!box) { box = document.createElement('div'); box.className = 'toasts'; box.setAttribute('role', 'status'); document.body.appendChild(box); }
    const t = document.createElement('div'); t.className = 'toast'; if (bad) t.style.background = 'var(--bad)';
    t.innerHTML = `<b>${esc(title)}</b>${body ? `<span>${esc(body)}</span>` : ''}`; box.appendChild(t); setTimeout(() => t.remove(), 5500);
  }
  function modal(html, wide) {
    closeModal();
    const o = document.createElement('div'); o.className = 'overlay'; o.id = 'modal';
    o.innerHTML = `<div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true">${html}</div>`;
    o.addEventListener('mousedown', e => { if (e.target === o) closeModal(); });
    document.body.appendChild(o); const f = o.querySelector('input,select,textarea'); if (f) f.focus(); return o;
  }
  function closeModal() { const m = $('#modal'); if (m) m.remove(); }
  const mhead = (t, sub) => `<div class="modal-head"><div><h2>${esc(t)}</h2>${sub ? `<div class="muted small">${esc(sub)}</div>` : ''}</div><button class="x" data-act="close" aria-label="Close">×</button></div>`;
  function ask(title, body, ok = 'Confirm', danger) {
    return new Promise(res => {
      const m = modal(`${mhead(title)}<p>${body}</p><div class="row" style="justify-content:flex-end;margin-top:18px"><button class="btn" data-x="no">Cancel</button><button class="btn ${danger ? 'danger' : 'primary'}" data-x="yes">${esc(ok)}</button></div>`);
      m.addEventListener('click', e => { const b = e.target.closest('[data-x]'); if (b) { closeModal(); res(b.dataset.x === 'yes'); } else if (e.target.closest('[data-act="close"]')) res(false); });
    });
  }
  function chipStatus(s) { const [t, c] = MS[s] || [s, '']; return `<span class="chip ${c}">${t}</span>`; }
  const loading = () => '<div class="stack"><div class="skeleton"></div><div class="skeleton"></div></div>';
  const empty = (t, b) => `<div class="card flat empty"><h3>${esc(t)}</h3><div>${b || ''}</div></div>`;
  function bar(s) { const b = s.budget_kes || 1; return `<div class="bar" role="img" aria-label="${num(s.progress_pct, 1)}% of budget released"><i class="paid" style="width:${Math.min(100, 100 * s.released_kes / b)}%"></i><i class="fly" style="width:${Math.min(100, 100 * s.in_flight_kes / b)}%"></i></div>`; }
  function ring(pct, size = 64, w = 7, label) {
    const r = (size - w) / 2, c = +(2 * Math.PI * r).toFixed(1), o = +(c * (1 - Math.max(0, Math.min(100, pct)) / 100)).toFixed(1);
    return `<span class="ring" style="width:${size}px;height:${size}px" role="img" aria-label="${Math.round(pct)}% complete"><svg viewBox="0 0 ${size} ${size}"><defs><linearGradient id="jgr" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6c3df5"/><stop offset="1" stop-color="#14e0a0"/></linearGradient></defs><circle class="t" cx="${size / 2}" cy="${size / 2}" r="${r}" stroke-width="${w}"/><circle class="v" cx="${size / 2}" cy="${size / 2}" r="${r}" stroke-width="${w}" style="--c:${c};--o:${o}" transform="rotate(-90 ${size / 2} ${size / 2})"/></svg><b>${label ?? Math.round(pct) + '%'}</b></span>`;
  }
  function journey(s) {
    const b = s.budget_kes || 1, rel = s.released_kes, fly = s.in_flight_kes || 0, esc_ = Math.max(0, s.escrow_kes - fly), todo = Math.max(0, b - rel - fly - esc_);
    const seg = (cls, v, t) => v > 0 ? `<i class="${cls}" style="flex:${v}" title="${t}: ${kes(v)}"></i>` : '';
    return `<div class="jny" role="img" aria-label="Where the budget is">${seg('d', rel, 'Delivered')}${seg('f', fly, 'On its way')}${seg('e', esc_, 'In escrow')}${seg('u', todo, 'Not funded yet')}</div><div class="jny-key"><span class="d">Delivered</span><span class="f">On its way</span><span class="e">In escrow</span><span class="u">Not funded yet</span></div>`;
  }
  const kv = (k, v, sm) => `<div class="kv"><span class="k">${k}</span><span class="v num ${sm ? 'sm' : ''}">${v}</span></div>`;
  function table(head, rows, empt) {
    if (!rows.length) return empty(empt || 'Nothing here yet');
    return `<div class="tbl-wrap"><table><thead><tr>${head.map(h => `<th class="${h.startsWith('>') ? 'r' : ''}">${esc(h.replace(/^>/, ''))}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td class="${head[i].startsWith('>') ? 'r num' : ''}">${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }
  async function guard(fn, okMsg) {
    try { const r = await fn(); if (okMsg) toast(okMsg); refresh(true); return r; } catch (e) { toast('Could not complete that', e.message, true); }
  }

  /* ---------- navigation ---------- */
  function go(name, id, tab) { st.back.push(st.route); st.route = { name, id }; if (tab) st.tab = tab; else if (name === 'project') st.tab = 'milestones'; st.pop = false; renderShell(); renderPage(); window.scrollTo(0, 0); }
  function goTop(name) { st.back = []; st.route = { name }; st.pop = false; renderShell(); renderPage(); }
  function goBack() { st.route = st.back.pop() || { name: HOME[st.user.role] }; renderShell(); renderPage(); }

  /* ---------- auth ---------- */
  function authView(mode) {
    const demoBox = st.accounts ? `<div class="card flat" style="margin-top:14px"><div class="small muted" style="margin-bottom:8px"><b>Demo sandbox</b>: try it as someone else. No real money moves.</div><div class="personas">${st.accounts.accounts.map(a => `<button class="persona" data-act="persona" data-email="${esc(a.email)}"><span class="avatar">${esc(a.name[0])}</span><span><b style="display:block;font-size:.86rem">${esc(a.name.split(' (')[0])}</b><span class="muted small">${ROLE[a.role]}</span></span></button>`).join('')}</div></div>` : '';
    return `<div class="wrap auth"><section class="hero"><a class="brand" style="margin-bottom:26px">${logo}JengaPay</a>
      <h1>Money that goes home and gets things done.</h1>
      <p>Fund a house, a business, a farm, school fees or family shopping in Kenya. Your money waits in escrow and moves to verified vendors only when the work is done and you approve it.</p>
      <ul class="points"><li><span class="ic">1</span><div><b>Pay in your currency</b><span class="muted">Dirhams, riyals, dollars. See the exact shillings before you send.</span></div></li>
      <li><span class="ic">2</span><div><b>Pay vendors directly</b><span class="muted">Straight to their Paybill, Till or phone. Nobody in the middle holds your cash.</span></div></li>
      <li><span class="ic">3</span><div><b>Watch it get built</b><span class="muted">Photos, inspector checks and live updates. Family at home can follow along.</span></div></li></ul></section>
      <section><div class="card"><div class="tabs" style="margin-top:0" role="tablist"><button role="tab" aria-selected="${mode !== 'reg'}" data-act="authtab" data-m="login">Sign in</button><button role="tab" aria-selected="${mode === 'reg'}" data-act="authtab" data-m="reg">Create account</button></div>
      <form id="authform" data-mode="${mode === 'reg' ? 'reg' : 'login'}"><div class="err" id="autherr" hidden></div>
      ${mode === 'reg' ? `<div class="field"><label for="a-name">Full name</label><input id="a-name" required minlength="2" autocomplete="name"></div>` : ''}
      <div class="field"><label for="a-email">Email</label><input id="a-email" type="email" required autocomplete="email"></div>
      <div class="field"><label for="a-pw">Password</label><input id="a-pw" type="password" required minlength="${mode === 'reg' ? 10 : 1}" autocomplete="${mode === 'reg' ? 'new-password' : 'current-password'}">${mode === 'reg' ? '<div class="hint">At least 10 characters.</div>' : ''}</div>
      ${mode === 'reg' ? `<div class="two"><div class="field"><label for="a-role">I am a</label><select id="a-role"><option value="diaspora">Sender abroad</option><option value="family">Family member in Kenya</option><option value="vendor">Vendor or contractor</option><option value="inspector">Site inspector</option></select></div><div class="field"><label for="a-country">Country</label><input id="a-country" maxlength="2" placeholder="AE" style="text-transform:uppercase"></div></div>` : ''}
      <button class="btn primary" style="width:100%" type="submit">${mode === 'reg' ? 'Create account' : 'Sign in'}</button></form></div>${demoBox}</section></div>`;
  }
  async function submitAuth(form) {
    const err = $('#autherr'); err.hidden = true;
    try {
      if (form.dataset.mode === 'mfa') { st.user = await window.JP_MFA.submit(form); return start(); }
      const email = $('#a-email').value.trim(), pw = $('#a-pw').value;
      const res = form.dataset.mode === 'reg'
        ? await API.register({ email, name: $('#a-name').value.trim(), password: pw, role: $('#a-role').value, country: ($('#a-country').value || '').trim() || null })
        : await API.login(email, pw);
      if (res.mfa_required && window.JP_MFA) return window.JP_MFA.begin(res.mfa_token, form);
      st.user = res;
      start();
    } catch (e) { err.textContent = e.message; err.hidden = false; const sb = form.querySelector('[type=submit]'); if (sb) sb.disabled = false; }
  }

  /* ---------- shell ---------- */
  function renderShell() {
    const u = st.user, nav = NAV[u.role] || [];
    $('#app').innerHTML = `${st.demo ? `<div class="demo-banner">${API.readOnly ? 'View-only access: you can look around, but ask the owner for Contributor access to try actions' : 'Demo sandbox: simulated payments, shared test data'}</div>` : ''}
    <header class="top"><div class="top-in"><a class="brand" href="#" data-act="home">${logo}JengaPay</a>
      <nav class="nav" aria-label="Main">${nav.map(([k, l]) => `<button data-act="nav" data-k="${k}" ${st.route.name === k || (st.route.name === 'project' && k === 'projects') || GROUP[st.route.name] === k ? 'aria-current="page"' : ''}>${l}</button>`).join('')}</nav>
      <button class="iconbtn searchbtn" data-act="gsearch" aria-label="Search everything" title="Search (press /)"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg></button>
      <span class="pill-live ${st.live ? 'live' : ''}" id="livepill" title="Updates arrive without refreshing"><span class="dot"></span><span>${st.live ? 'Live' : 'Connecting'}</span></span>
      <div class="relative"><button class="iconbtn" data-act="bell" aria-label="Notifications">${icon.bell}<span class="badge" id="badge" ${st.notifs.unread ? '' : 'hidden'}>${st.notifs.unread}</span></button><div id="pop"></div></div>
      <button class="me" data-act="logout" title="Sign out"><span class="avatar">${esc(u.name[0])}</span><span class="small who"><b>${esc(u.name.split(' (')[0])}</b> · ${ROLE[u.role]}</span><span class="small muted">Sign out</span></button></div></header>
    <main class="wrap" id="page"></main>`;
    renderPop();
  }
  function updateLive() { const p = $('#livepill'); if (p) { p.classList.toggle('live', st.live); p.lastChild.textContent = st.live ? 'Live' : 'Reconnecting'; } }
  function renderPop() {
    const box = $('#pop'); if (!box) return;
    const b = $('#badge'); if (b) { b.textContent = st.notifs.unread; b.hidden = !st.notifs.unread; }
    if (!st.pop) { box.innerHTML = ''; return; }
    const it = st.notifs.items;
    box.innerHTML = `<div class="pop"><div class="pop-head"><b>Notifications</b><button class="btn sm ghost" data-act="readall">Mark all read</button></div>${it.length ? it.map(n => `<div class="notif ${n.read ? '' : 'unread'}" data-act="notif" data-pid="${esc(n.project_id ?? '')}"><b>${esc(n.title)}</b><div class="muted small">${esc(n.body)}</div><div class="muted small">${ago(n.at)}</div></div>`).join('') : '<div class="empty">Nothing yet. Updates show up here as they happen.</div>'}</div>`;
  }
  async function loadNotifs() { try { st.notifs = await API.notifications(); renderPop(); } catch (e) {} }

  /* ---------- pages ---------- */
  async function renderPage(silent) {
    const page = $('#page'); if (!page) return; const my = ++st.seq;
    if (!silent) page.innerHTML = loading();
    try {
      const html = await PAGES[st.route.name](st.route.id);
      if (my !== st.seq) return; const y = window.scrollY; page.innerHTML = html; if (silent) window.scrollTo(0, y);
    } catch (e) { if (my === st.seq) page.innerHTML = `<div class="err">${esc(e.message)}</div>`; }
  }
  function refresh(silent) { renderPage(silent !== false); loadNotifs(); }

  const PAGES = {
    async projects() {
      const ps = await API.projects(), canNew = st.user.role === 'diaspora';
      return `<div class="page-head"><div><h1>Your projects</h1><p>${canNew ? 'Everything you are building in Kenya, in one place.' : 'Projects shared with you. You can follow progress here.'}</p></div>${canNew ? '<button class="btn primary" data-act="newproject">New project</button>' : ''}</div>
      ${ps.length ? `<div class="grid g3">${ps.map(p => `<article class="card pcard" data-act="open" data-id="${esc(p.id)}"><div class="row between"><span class="chip brand">${KIND[p.kind] || p.kind}</span><span class="muted small">${esc(p.county || '')}</span></div><div class="pc-main"><div class="grow"><h3>${esc(p.name)}</h3><div class="muted small">${kesR(p.released_kes)} of ${kesR(p.budget_kes)} delivered</div></div>${ring(p.progress_pct, 62, 7)}</div>${bar(p)}<div class="mini">${kv('In escrow', kesR(p.escrow_kes), 1)}${kv('Funded', kesR(p.funded_kes), 1)}${kv('Budget', kesR(p.budget_kes), 1)}</div></article>`).join('')}</div>`
        : empty('No projects yet', canNew ? '<p>Start with what you are building. You can add money and vendors after.</p><button class="btn primary" data-act="newproject">Create your first project</button>' : '<p>Ask the sender to share a project with your email.</p>')}`;
    },
    async project(id) {
      const p = await API.project(id), s = p.summary, role = p.my_role, owner = role === 'owner' || role === 'admin', tab = st.tab;
      let body = '';
      if (tab === 'milestones') {
        const hasPlan = PLANS[p.kind] && !p.milestones.length && owner;
        body = (p.milestones.length ? `<div class="stack">${p.milestones.map(m => msCard(m, p, role)).join('')}</div>` : empty('No milestones yet', owner ? `Break the work into stages. Each stage is paid only after proof.${hasPlan ? '<div style="margin-top:14px"><button class="btn primary" data-act="plan">Use the ' + (KIND[p.kind] || '').toLowerCase() + ' template</button></div>' : ''}` : ''))
          + (owner && p.milestones.length ? `<div style="margin-top:14px"><button class="btn" data-act="addms">Add milestone</button></div>` : '');
      } else if (tab === 'funding') {
        const f = await API.fundings(id);
        body = table(['When', 'Method', 'Sent', '>To escrow', 'Status', ''], f.map(x => [ago(x.at), esc(ML[x.method] || 'Card'), `${num(x.send_amount)} ${x.currency}`, kes(x.net_kes), `<span class="chip ${x.status === 'succeeded' ? 'ok' : x.status === 'failed' ? 'bad' : 'warn'}" title="${esc(x.note || x.receipt || '')}">${x.status === 'succeeded' ? 'Received' : x.status === 'failed' ? 'Failed' : 'Awaiting payment'}</span>${x.receipt ? `<div class="muted small">${esc(x.receipt)}</div>` : ''}`, x.status === 'pending' && owner ? (x.method && x.method !== 'card' ? `<button class="btn sm primary" data-act="paysteps" data-id="${esc(x.id)}">Payment steps</button>` : `<button class="btn sm primary" data-act="paypending" data-ref="${esc(x.provider_ref)}" data-amt="${x.send_amount}" data-ccy="${x.currency}">Complete payment</button>`) + X.cancel(x) : '']), 'No payments yet. Add funds to get started.');
      } else if (tab === 'activity') {
        const t = await API.timeline(id);
        body = t.length ? `<div class="card flat feed">${t.map(e => `<div class="feed-item"><span class="feed-dot"></span><div class="grow"><b>${esc(EVTXT[e.action] || e.action)}</b>${evDetail(e)}<div class="muted small">${ago(e.at)}</div></div></div>`).join('')}</div>` : empty('No activity yet');
      } else {
        const m = await API.members(id);
        body = `<div class="card flat stack">${m.map(x => `<div class="row between"><span><b>${esc(x.name)}</b></span><span class="chip">${x.role === 'viewer' ? 'Family (view only)' : x.role === 'inspector' ? 'Site inspector' : 'Owner'}</span></div>`).join('')}</div>${owner ? '<div class="row" style="margin-top:14px"><button class="btn" data-act="addviewer">Share with family</button>' + (p.require_inspector || true ? '<button class="btn" data-act="addinspector">Add site inspector</button>' : '') + '</div>' : ''}`;
      }
      return `<button class="back" data-act="back">← All projects</button>
      <div class="page-head"><div><div class="row"><span class="chip brand">${KIND[p.kind] || ''}</span>${p.require_inspector ? '<span class="chip info">Inspector sign-off required</span>' : ''}${p.require_receipt ? '<span class="chip info">Receipt required</span>' : ''}${p.staged ? '<span class="chip info">Paid in stages</span>' : ''}${role === 'viewer' ? '<span class="chip">View only</span>' : ''}</div><h1 style="margin-top:8px">${esc(p.name)}</h1><p>${esc(p.county || '')}${p.description ? ' · ' + esc(p.description) : ''}</p></div>${owner ? '<button class="btn primary" data-act="fund">Add funds</button>' : ''}</div>
      <div class="card ph"><div class="ph-top">${ring(s.progress_pct, 96, 10)}<div class="grid g4 grow">${kv('Budget', kes(s.budget_kes))}${kv('Funded', kes(s.funded_kes))}${kv('In escrow', kes(s.escrow_kes))}${kv('Released', kes(s.released_kes))}</div></div>${journey(s)}
      <div class="stat-note">${num(s.progress_pct, 1)}% of the budget has reached vendors${s.in_flight_kes ? ` · ${kes(s.in_flight_kes)} on its way` : ''}${s.allocated_kes > s.funded_kes ? ` · ${kes(s.allocated_kes - s.funded_kes)} of planned work is not funded yet` : ''}</div></div>
      ${X.proj(p, role)}<div class="tabs" role="tablist">${[['milestones', 'Milestones'], ['funding', 'Funding'], ['activity', 'Activity'], ['people', 'People']].map(([k, l]) => `<button role="tab" data-act="tab" data-k="${k}" aria-selected="${tab === k}">${l}</button>`).join('')}</div>${body}`;
    },
    async vendors() {
      const vs = await API.vendors(), cats = ['All', ...new Set(vs.map(v => v.category))], f = st.filter;
      return `<div class="page-head"><div><h1>Verified vendors</h1><p>Every vendor here has passed an identity and payout-account check.</p></div></div>
      <div class="row" style="margin-bottom:14px">${cats.map(c => `<button class="chip ${c === f ? 'brand' : ''}" style="border:0;cursor:pointer;padding:6px 12px" data-act="filter" data-c="${esc(c)}">${esc(c)}</button>`).join('')}</div>
      ${vs.length ? `<div class="grid g3">${vs.filter(v => f === 'All' || v.category === f).map(v => `<div class="card"><span class="chip">${esc(v.category)}</span><h3 style="margin:10px 0 4px"><a href="#" class="link" data-act="vprofile" data-id="${esc(v.id)}">${esc(v.name)}</a></h3><div class="muted small">${esc(v.county || 'Kenya')} · paid via ${({ paybill: 'Paybill', till: 'Till', phone: 'M-Pesa phone', bank: 'Bank' })[v.payout_type]}</div><div class="chip ok" style="margin-top:12px">Verified</div></div>`).join('')}</div>` : empty('No verified vendors yet')}`;
    },
    async dashboard() {
      const d = await API.vendorDashboard(), p = d.profiles[0];
      if (!p) return `<div class="page-head"><div><h1>Set up your business</h1><p>Tell us how you get paid. We verify it before you can be chosen for work.</p></div></div><div class="card" style="max-width:620px">${vendorForm()}</div>`;
      return `<div class="page-head"><div><h1>${esc(p.name)}</h1><p>${esc(p.category)} · paid via ${p.payout_type} ${esc(p.payout_account)}</p></div><span class="chip ${p.status === 'verified' ? 'ok' : 'warn'}">${p.status === 'verified' ? 'Verified' : p.status === 'pending' ? 'Waiting for verification' : 'Suspended'}</span></div>
      <div class="grid g3"><div class="card">${kv('Paid to you', kes(d.paid_kes))}</div><div class="card">${kv('Upcoming', kes(d.upcoming_kes))}</div><div class="card">${kv('Jobs', d.jobs.length)}</div></div>
      <h2 style="margin:26px 0 12px">Your jobs</h2>${d.jobs.length ? `<div class="stack">${d.jobs.map(j => `<div class="card ms"><div><div class="ms-title">${esc(j.title)}</div><div class="muted small">${esc(j.project)} · ${esc(j.county || '')}</div></div><div class="ms-actions"><b class="num">${kes(j.amount_kes)}</b>${chipStatus(j.status)}${['PLANNED', 'SUBMITTED', 'VERIFIED'].includes(j.status) ? `<button class="btn sm primary" data-act="evidence" data-id="${esc(j.id)}">Add evidence</button>` : ''}<button class="btn sm" data-act="viewms" data-id="${esc(j.id)}">Details</button></div></div>`).join('')}</div>` : empty('No jobs yet', 'When a sender assigns you a milestone it appears here.')}`;
    },
    async queue() {
      const q = await API.inspectorQueue(), row = (m, act) => `<div class="card ms"><div><div class="ms-title">${esc(m.title)}</div><div class="muted small">${esc(m.project)} · ${esc(m.vendor)} · ${kes(m.amount_kes)}</div></div><div class="ms-actions">${chipStatus(m.status)}<button class="btn sm" data-act="viewms" data-id="${esc(m.id)}">Evidence (${m.evidence_count})</button>${act ? `<button class="btn sm primary" data-act="verify" data-id="${esc(m.id)}">Verify work</button><button class="btn sm danger" data-act="reject" data-id="${esc(m.id)}">Send back</button>` : ''}</div></div>`;
      return `<div class="page-head"><div><h1>Site checks</h1><p>Confirm the work matches the evidence before money is released.</p></div></div>
      <h2 style="margin-bottom:12px">Waiting for you</h2>${q.to_verify.length ? `<div class="stack">${q.to_verify.map(m => row(m, 1)).join('')}</div>` : empty('Nothing to verify', 'You are all caught up.')}
      <h2 style="margin:26px 0 12px">Other milestones on your projects</h2>${q.other.length ? `<div class="stack">${q.other.map(m => row(m, 0)).join('')}</div>` : empty('No other milestones')}`;
    },
    async overview() {
      const s = await API.adminStats(), ok = s.reconcile.ok;
      return `<div class="page-head"><div><h1>Operations overview</h1><p>Live numbers across every project.</p></div>${st.demo && API.resetDemo ? '<button class="btn" data-act="reset">Reset demo data</button>' : ''}</div>
      <div class="card" style="margin-bottom:14px;border-color:${ok ? 'var(--ok)' : 'var(--bad)'}"><div class="row between"><div><b>${ok ? 'Books balance' : 'Reconciliation found problems'}</b><div class="muted small">${ok ? 'Ledger nets to zero and every escrow account matches funding minus payouts.' : s.reconcile.issues.map(i => esc(i.type)).join(', ')}</div></div><span class="chip ${ok ? 'ok' : 'bad'}">${ok ? 'OK' : 'Check now'}</span></div></div>
      <div class="grid g4">${[['Funded (gross)', kesR(s.funded_gross_kes)], ['Fees earned', kesR(s.fees_kes)], ['Held in escrow', kesR(s.escrow_kes)], ['Paid to vendors', kesR(s.paid_out_kes)]].map(([k, v]) => `<div class="card">${kv(k, v, 1)}</div>`).join('')}</div>
      <div class="grid g6" style="margin-top:14px">${[['Projects', s.projects], ['Vendors to verify', s.pending_vendors], ['Senders without KYC', s.unverified_senders], ['Payouts in flight', s.pending_payouts], ['Failed payouts', s.failed_payouts], ['Live connections', s.live_connections ?? 'n/a']].map(([k, v]) => `<div class="card flat">${kv(k, v, 1)}</div>`).join('')}</div>
      <div class="card" style="margin-top:14px"><h3>Money received, last 14 days</h3>${chart(s.funding_series)}</div>`;
    },
    async 'a-vendors'() { const vs = await API.adminVendors(); return head('Vendors', 'Verify payout accounts before anyone can be paid.') + table(['Business', 'Category', 'Payout', 'KRA PIN', 'Status', ''], vs.map(v => [`<b>${esc(v.name)}</b><div class="muted small">${esc(v.county || '')}</div>`, esc(v.category), `${esc(v.payout_type)} ${esc(v.payout_account)}`, esc(v.kra_pin || '-'), `<span class="chip ${v.status === 'verified' ? 'ok' : v.status === 'pending' ? 'warn' : 'bad'}">${v.status}</span>`, v.status !== 'verified' ? `<button class="btn sm primary" data-act="vverify" data-id="${esc(v.id)}">Verify</button>` : `<button class="btn sm danger" data-act="vsuspend" data-id="${esc(v.id)}">Suspend</button>`])); },
    async 'a-users'() { const us = await API.adminUsers(); return head('People', 'Raise sending limits after identity checks.') + table(['Name', 'Email', 'Role', 'Country', 'Identity', ''], us.map(u => [`<b>${esc(u.name)}</b>`, esc(u.email), ROLE[u.role], esc(u.country || '-'), `<span class="chip ${u.kyc_status === 'verified' ? 'ok' : 'warn'}">${u.kyc_status}</span>`, u.kyc_status !== 'verified' ? `<button class="btn sm primary" data-act="kyc" data-id="${esc(u.id)}">Verify identity</button>` : ''])); },
    async 'a-payouts'() { const ps = await API.adminPayouts(); return head('Payouts', 'Payments to vendors. Settle by hand only after checking the M-Pesa statement.') + table(['When', 'Vendor', 'Milestone', '>Amount', 'Status', 'Reference', ''], ps.map(p => [ago(p.at), esc(p.vendor), esc(p.milestone), kes(p.amount_kes), `<span class="chip ${p.status === 'succeeded' ? 'ok' : p.status === 'failed' ? 'bad' : 'info'}">${p.status}</span>`, `<span class="muted small">${esc(p.provider_ref || '-')}</span>`, p.status === 'pending' ? `<button class="btn sm primary" data-act="psettle" data-id="${esc(p.id)}" data-ok="true">Mark paid</button> <button class="btn sm danger" data-act="psettle" data-id="${esc(p.id)}" data-ok="false">Mark failed</button>` : '']), 'No payouts yet'); },
    async 'a-fundings'() { const fs = await API.adminFundings(); return head('Funding', 'Money received from senders.') + table(['When', 'Sender', 'Method', 'Sent', '>Gross KES', '>Fee', '>To escrow', 'Status', ''], fs.map(f => [ago(f.at), esc(f.sender), esc(ML[f.method] || 'Card') + (f.receipt ? `<div class="muted small">${esc(f.receipt)}</div>` : ''), `${num(f.send_amount)} ${f.currency}`, kes(f.gross_kes), kes(f.fee_kes), kes(f.net_kes), `<span class="chip ${f.status === 'succeeded' ? 'ok' : f.status === 'failed' ? 'bad' : 'warn'}" title="${esc(f.note || '')}">${f.status}</span>`, f.method === 'bank' && f.status === 'pending' ? `<button class="btn sm primary" data-act="markrecv" data-id="${esc(f.id)}">Mark received</button>` : '']), 'No funding yet'); },
    async 'a-unmatched'() { const us = await API.adminUnmatched(); return `<div class="page-head"><div><h1>Unmatched payments</h1><p>Money that reached the paybill but could not be tied to a payment. It stays in suspense until you allocate or refund it.</p></div>${(st.demo || API.demo) && API.adminSimulateStray ? '<button class="btn" data-act="stray">Simulate stray payment</button>' : ''}</div>` + table(['When', 'Receipt', '>Amount', 'Account typed', 'Why', 'Status', ''], us.map(u => [ago(u.at), esc(u.receipt), kes(u.amount_kes), esc(u.bill_ref || '-'), esc(u.reason), `<span class="chip ${u.status === 'open' ? 'warn' : 'ok'}">${u.status}</span>`, u.status === 'open' ? `<div class="row"><button class="btn sm primary" data-act="allocate" data-id="${esc(u.id)}">Allocate</button><button class="btn sm" data-act="refundum" data-id="${esc(u.id)}">Refund</button></div>` : '']), 'No unmatched payments. Everything received was matched.'); },
    async 'a-ledger'() { const l = await API.adminLedger(); return head('Ledger', 'Trial balance. Every transaction is double-entry, so the total must be zero.') + table(['Account', '>Entries', '>Balance'], l.accounts.map(a => [`<code>${esc(a.account)}</code>`, a.entries, kes(a.balance_kes)]), 'No entries') + `<div class="card flat row between" style="margin-top:14px"><b>Total of all accounts</b><span class="chip ${Math.abs(l.total_kes) < 0.005 ? 'ok' : 'bad'} num">${kes(l.total_kes)}</span></div>`; },
    async 'a-audit'() { const a = await API.adminAudit(); return head('Activity log', 'Every action, who did it, and when.') + table(['When', 'Who', 'Action', 'Project'], a.map(e => [ago(e.at), esc(e.actor), esc(EVTXT[e.action] || e.action), e.project_id ? esc(e.project_id) : '-']), 'No activity'); },
  };
  const head = (t, p) => `<div class="page-head"><div><h1>${t}</h1><p>${p}</p></div></div>`;
  function evDetail(e) { const d = e.detail || {}; const m = d.net_kes ? kes(d.net_kes / 100) : d.amount ? kes(d.amount / 100) : ''; const r = d.reason ? esc(d.reason) : ''; return m || r ? `<div class="muted small">${m}${r}</div>` : ''; }
  function chart(series) {
    const W = 600, H = 150, pad = 22, mx = Math.max(1, ...series.map(s => s.kes)), bw = (W - pad * 2) / series.length;
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Daily money received in KES"><line x1="${pad}" x2="${W - pad}" y1="${H - 24}" y2="${H - 24}" stroke="var(--line)"/>${series.map((s, i) => { const h = (H - 50) * s.kes / mx; return `<rect x="${pad + i * bw + 4}" y="${H - 24 - h}" width="${bw - 8}" height="${Math.max(h, s.kes ? 2 : 0)}" rx="3" fill="var(--brand)"><title>${s.day}: ${kes(s.kes)}</title></rect>`; }).join('')}<text x="${pad}" y="${H - 6}">${series[0].day.slice(5)}</text><text x="${W - pad}" y="${H - 6}" text-anchor="end">${series[series.length - 1].day.slice(5)}</text><text x="${W - pad}" y="12" text-anchor="end">peak ${kes(mx)}</text></svg>`;
  }
  function msCard(m, p, role) {
    const owner = role === 'owner' || role === 'admin', insp = role === 'inspector', done = DONE[m.status], fail = m.status === 'PAYOUT_FAILED';
    const canApprove = owner && (m.status === 'VERIFIED' || (m.status === 'SUBMITTED' && !p.require_inspector));
    return `<div class="card"><div class="ms"><div><div class="ms-title">${esc(m.title)}</div><div class="muted small"><a href="#" class="link" data-act="vprofile" data-id="${esc(m.vendor_id)}">${esc(m.vendor || '')}</a> · <b class="num">${kes(m.amount_kes)}</b></div>
      <div class="steps">${STEPS.map((s, i) => `<span class="step ${i < done ? 'done' : ''} ${i === done && !fail && m.status !== 'PAID' ? 'now' : ''} ${fail && i === 3 ? 'fail' : ''}"><i>${i < done ? '✓' : fail && i === 3 ? '!' : i + 1}</i>${s}</span>`).join('')}</div></div>
      <div class="ms-actions">${chipStatus(m.status)}</div></div>
      <div class="ms-actions" style="margin-top:12px;justify-content:flex-start">
      ${m.evidence_count ? `<button class="btn sm" data-act="viewms" data-id="${esc(m.id)}">Evidence (${m.evidence_count})</button>` : ''}
      ${(owner || insp) && ['PLANNED', 'SUBMITTED', 'VERIFIED'].includes(m.status) ? `<button class="btn sm" data-act="evidence" data-id="${esc(m.id)}">Add evidence</button>` : ''}
      ${insp && m.status === 'SUBMITTED' ? `<button class="btn sm primary" data-act="verify" data-id="${esc(m.id)}">Verify work</button>` : ''}
      ${(owner || insp) && ['SUBMITTED', 'VERIFIED'].includes(m.status) ? `<button class="btn sm danger" data-act="reject" data-id="${esc(m.id)}">Send back</button>` : ''}
      ${canApprove ? `<button class="btn sm primary" data-act="approve" data-id="${esc(m.id)}" data-amt="${m.amount_kes}" data-v="${esc(m.vendor)}">Approve and pay</button>` : ''}
      ${owner && m.status === 'SUBMITTED' && p.require_inspector ? '<span class="muted small">Waiting for the inspector to verify</span>' : ''}
      ${owner && fail ? `<button class="btn sm primary" data-act="retry" data-id="${esc(m.id)}">Retry payout</button>` : ''}${X.ms(m, p, role)}</div></div>`;
  }
  function vendorForm() {
    return `<form id="vendorform"><div class="err" id="verr" hidden></div><div class="field"><label for="v-name">Business name</label><input id="v-name" required minlength="2"></div><div class="two"><div class="field"><label for="v-cat">Category</label><select id="v-cat">${['Building materials', 'Contractor', 'Roofing', 'Electrical & plumbing', 'Shop fit-out', 'Steel & welding', 'Legal & licences', 'School', 'Other'].map(c => `<option>${c}</option>`).join('')}</select></div><div class="field"><label for="v-county">County</label><input id="v-county" placeholder="Kiambu"></div></div>
    <div class="two"><div class="field"><label for="v-type">How you get paid</label><select id="v-type"><option value="paybill">M-Pesa Paybill</option><option value="till">M-Pesa Till (Buy Goods)</option><option value="phone">M-Pesa phone number</option><option value="bank">Bank account</option></select></div><div class="field"><label for="v-acct">Paybill, Till, phone or account</label><input id="v-acct" required minlength="3"></div></div>
    <div class="two"><div class="field"><label for="v-ref">Account reference (Paybill)</label><input id="v-ref" placeholder="Optional"></div><div class="field"><label for="v-kra">KRA PIN</label><input id="v-kra" placeholder="A001234567B"></div></div><button class="btn primary" type="submit">Submit for verification</button></form>`;
  }

  /* ---------- modals / flows ---------- */
  function openNewProject() {
    modal(`${mhead('New project', 'What are you building?')}<form id="newproj"><div class="err" id="perr" hidden></div><div class="field"><label for="p-name">Project name</label><input id="p-name" required minlength="2" placeholder="Family home, Thika"></div>
    <div class="two"><div class="field"><label for="p-kind">Type</label><select id="p-kind">${Object.entries(KIND).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></div><div class="field"><label for="p-county">County</label><input id="p-county" placeholder="Kiambu"></div></div>
    <div class="field"><label for="p-budget">Total budget (KES)</label><input id="p-budget" type="number" min="1000" step="1000" required placeholder="4500000"></div>
    <div class="field"><label for="p-desc">Notes</label><textarea id="p-desc" placeholder="Optional"></textarea></div>
    <div class="field"><label><input id="p-insp" type="checkbox" style="width:auto;margin-right:8px">Require a site inspector to verify each milestone</label><div class="hint">Recommended for construction. The inspector confirms the work before you can release money.</div></div>
    <div class="field"><label><input id="p-rcpt" type="checkbox" style="width:auto;margin-right:8px">Require a receipt or delivery note before each release</label><div class="hint">Vendors upload the till receipt or signed delivery note. Recommended for farm inputs and supplies.</div></div>
    <div class="field"><label><input id="p-staged" type="checkbox" style="width:auto;margin-right:8px">Release in stages, in order</label><div class="hint">The next tranche unlocks only after the previous one is paid.</div></div>
    <button class="btn primary" style="width:100%" type="submit">Create project</button></form>`);
  }
  async function openFund(pid) {
    const ccys = await API.currencies(); let method = 'mpesa_stk', tm, q = null;
    modal(`${mhead('Add funds', 'Money goes into escrow for this project only.')}<form id="fundform"><div class="err" id="ferr" hidden></div>
    <div class="methods" id="methods" role="radiogroup" aria-label="Payment method"></div>
    <div class="two"><div class="field"><label for="f-ccy">You send</label><select id="f-ccy"></select></div><div class="field"><label for="f-amt">Amount</label><input id="f-amt" type="number" min="10" step="1" value="5000" required></div></div>
    <div class="field" id="phonebox"><label for="f-phone">M-Pesa phone number</label><input id="f-phone" type="tel" inputmode="tel" autocomplete="tel" placeholder="0712 345 678"><div class="hint">We send a prompt to this phone. Enter your M-Pesa PIN to approve.</div></div>
    <div class="quote" id="quote"><div class="muted">Getting your rate…</div></div><button class="btn primary" style="width:100%" id="fbtn" type="submit" disabled>Continue</button><div class="hint" style="text-align:center">The price is locked for 15 minutes once shown.</div></form>`);
    const f = $('#fundform'); f.dataset.pid = pid; f.dataset.method = method;
    const paint = () => {
      const ms = method.startsWith('mpesa'), list = ms ? ['KES'] : ccys.filter(c => c !== 'KES' || method === 'card' || method === 'bank'), cur = $('#f-ccy').value;
      $('#methods').innerHTML = METH.map(([k, t, d]) => `<button type="button" class="method" role="radio" aria-checked="${k === method}" data-act="method" data-m="${k}"><b>${t}</b><span>${d}</span></button>`).join('');
      $('#f-ccy').innerHTML = list.map(c => `<option${c === (ms ? 'KES' : cur || 'USD') ? ' selected' : ''}>${c}</option>`).join(''); $('#f-ccy').disabled = ms;
      $('#phonebox').hidden = method !== 'mpesa_stk'; f.dataset.method = method; if (!ms && cur === 'KES') $('#f-ccy').value = 'USD';
    };
    const upd = async () => {
      if (!$('#f-ccy')) return; const ccy = $('#f-ccy').value, amt = parseFloat($('#f-amt').value); $('#fbtn').disabled = true; f.dataset.qid = ''; if (!(amt > 0)) return;
      try {
        q = await API.quote(ccy, amt, method); if (!$('#quote')) return; f.dataset.qid = q.quote_id;
        const fx = q.currency !== 'KES';
        $('#quote').innerHTML = `<div class="line"><span class="muted">You send</span><b class="num">${num(q.send_amount)} ${q.currency}</b></div><div class="line"><span class="muted">Fee (${num(100 * q.fee / q.send_amount, 2)}%)</span><span class="num">${num(q.fee)} ${q.currency}</span></div>${fx ? `<div class="line"><span class="muted">Rate</span><span class="num">1 ${q.currency} = ${num(q.customer_rate, 4)} KES</span></div>` : ''}<div class="line" style="align-items:baseline;border-top:1px solid var(--line);margin-top:6px;padding-top:10px"><span>Arrives in escrow</span><span class="big num">${kes(q.recipient_gets_kes)}</span></div>`;
        $('#fbtn').disabled = false; $('#ferr').hidden = true; clearInterval(qiv);
        $('#quote').insertAdjacentHTML('beforeend', '<div class="small muted" id="qtimer" style="margin-top:8px"></div>');
        const tick = () => { const s = Math.max(0, Math.round((new Date(q.expires_at) - Date.now()) / 1000)), t = $('#qtimer'); if (!t) return clearInterval(qiv); if (!s) { clearInterval(qiv); return upd(); } t.textContent = `Price locked for ${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }; tick(); qiv = setInterval(tick, 1000);
      } catch (e) { if ($('#quote')) $('#quote').innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
    };
    const deb = () => { $('#fbtn').disabled = true; f.dataset.qid = ''; clearTimeout(tm); tm = setTimeout(upd, 300); };
    fundCtx = { set: m => { method = m; paint(); if (m.startsWith('mpesa') && !(parseFloat($('#f-amt').value) >= 10 && Number.isInteger(parseFloat($('#f-amt').value)))) $('#f-amt').value = 5000; upd(); } };
    $('#f-ccy').onchange = upd; $('#f-amt').oninput = deb; paint(); upd();
  }
  const X = { ev: () => '', cancel: () => '', proj: () => '', ms: () => '', bankProof: () => {} };
  let fundCtx = null;
  const copyBtn = v => `<button type="button" class="btn sm" data-act="copy" data-v="${esc(v)}">Copy</button>`;
  const irow = (k, v, c) => `<div class="line"><span class="muted">${k}</span><span class="row"><b class="num">${esc(v)}</b>${c ? copyBtn(v) : ''}</span></div>`;
  function openSteps(r) {
    const ins = r.instructions || {}, demo = st.demo || API.demo; let body;
    if (r.method === 'mpesa_stk') body = `<div class="waiting"><div class="spinner" aria-hidden="true"></div><div><b>Check your phone</b><div class="muted">We sent an M-Pesa prompt for <b>${kes(r.send_amount)}</b> to ${esc(r.phone || 'your phone')}. Enter your PIN to approve. This page updates by itself.</div></div></div>`;
    else if (r.method === 'mpesa_paybill') body = `<p class="muted">On your phone: M-Pesa, Lipa na M-Pesa, Pay Bill. Use exactly these details.</p><div class="quote">${irow('Business number', ins.paybill, 1)}${irow('Account number', ins.account, 1)}${irow('Amount (KES)', num(ins.amount, 2).replace(/,/g, ''), 1)}</div><div class="waiting"><div class="spinner" aria-hidden="true"></div><div class="muted">Waiting for your payment. The account number must match, or the money will be held for review.</div></div>`;
    else body = `<p class="muted">Send exactly this amount from your bank and quote the reference. An admin confirms receipt, usually within one working day.</p><div class="quote">${irow('Bank', ins.bank)}${irow('Account name', ins.account_name, 1)}${irow('Account number', ins.account_no, 1)}${ins.swift ? irow('SWIFT', ins.swift, 1) : ''}${irow('Reference', ins.reference, 1)}${irow('Amount', num(ins.amount) + ' ' + ins.currency, 0)}</div>`;
    const m = modal(`${mhead(ML[r.method] || 'Payment', 'Payment ' + (r.provider_ref || ''))}${body}<div class="row" style="justify-content:flex-end;margin-top:14px">${demo && r.method !== 'bank' ? '<button class="btn danger" data-act="paydecline">Demo: cancel</button><button class="btn primary" data-act="payok">Demo: I paid</button>' : ''}<button class="btn" data-act="close">${r.method === 'bank' ? 'Done' : 'Close'}</button></div>`);
    m.dataset.fid = r.id; m.dataset.ref = r.provider_ref; m._f = r;
    if (r.method === 'bank') { X.bankProof(m, r); return; }
    const iv = setInterval(async () => {
      const cur = $('#modal'); if (!cur || cur.dataset.fid !== String(r.id)) return clearInterval(iv);
      try { const x = (await API.fundings(r.project_id)).find(y => String(y.id) === String(r.id)); if (x && x.status !== 'pending') { clearInterval(iv); closeModal(); toast(x.status === 'succeeded' ? 'Payment received' : 'Payment did not go through', x.status === 'succeeded' ? 'Funds are now in escrow.' : (x.note || ''), x.status !== 'succeeded'); refresh(true); } } catch (e) {}
    }, 3000);
  }
  function openCheckout(f, pid) {
    modal(`${mhead('Pay securely', st.demo ? 'Demo checkout: no real card is charged' : '')}<div class="card flat" style="margin-bottom:14px"><div class="row between"><span class="muted">Total to pay</span><b class="num" style="font-size:1.3rem">${num(f.send_amount)} ${f.currency}</b></div></div>
    <div class="field"><label>Card number</label><input value="4242 4242 4242 4242" readonly></div><div class="two"><div class="field"><label>Expiry</label><input value="12 / 29" readonly></div><div class="field"><label>CVC</label><input value="123" readonly></div></div>
    <div class="row" style="justify-content:flex-end"><button class="btn danger" data-act="paydecline">Simulate decline</button><button class="btn primary" data-act="payok">Pay ${num(f.send_amount)} ${f.currency}</button></div>`);
    $('#modal').dataset.ref = f.provider_ref; $('#modal')._f = f;
  }
  async function openPlan(pid) {
    const p = await API.project(pid), vs = await API.vendors(), plan = PLANS[p.kind] || []; if (!vs.length) return toast('No verified vendors yet', 'An admin must verify vendors first.', true);
    modal(`${mhead('Plan your milestones', 'Pick a vendor for each stage. Amounts follow a typical split of your budget; edit them to match your quotes.')}<form id="planform"><div class="stack">${plan.map(([t, pc], i) => `<div class="card flat"><div class="row between"><label style="margin:0"><input type="checkbox" checked data-i="${i}" style="width:auto;margin-right:8px">${esc(t)}</label><span class="muted small">${pc}%</span></div><div class="two" style="margin-top:10px"><select data-v="${i}" aria-label="Vendor for ${esc(t)}">${vs.map(v => `<option value="${esc(v.id)}">${esc(v.name)} (${esc(v.category)})</option>`).join('')}</select><input type="number" data-a="${i}" aria-label="Amount for ${esc(t)}" value="${Math.round(p.summary.budget_kes * pc / 100)}" min="1"></div></div>`).join('')}</div><div class="err" id="plerr" hidden style="margin-top:12px"></div><button class="btn primary" style="width:100%;margin-top:14px" type="submit">Create milestones</button></form>`, true);
    $('#planform').dataset.pid = pid; $('#planform')._plan = plan;
  }
  async function openAddMs(pid) {
    const vs = await API.vendors(); if (!vs.length) return toast('No verified vendors yet', '', true);
    modal(`${mhead('Add milestone')}<form id="msform"><div class="err" id="merr" hidden></div><div class="field"><label for="m-t">What gets done</label><input id="m-t" required minlength="2"></div><div class="field"><label for="m-v">Vendor</label><select id="m-v">${vs.map(v => `<option value="${esc(v.id)}">${esc(v.name)} (${esc(v.category)})</option>`).join('')}</select></div><div class="field"><label for="m-a">Amount (KES)</label><input id="m-a" type="number" min="1" required></div><button class="btn primary" style="width:100%" type="submit">Add milestone</button></form>`);
    $('#msform').dataset.pid = pid;
  }
  function openEvidence(id) {
    modal(`${mhead('Add evidence', 'Link to photos or a short video. Add the location if you are on site.')}<form id="evform"><div class="err" id="eerr" hidden></div><div class="field"><label for="e-kind">What are you submitting?</label><select id="e-kind"><option value="photo">Photo or video of the work</option><option value="receipt">Receipt (till or Paybill confirmation)</option><option value="delivery_note">Delivery note</option><option value="voucher">Voucher code or e-gift link</option></select></div><div class="field"><label for="e-file">Upload a file from your device</label><input id="e-file" type="file" accept="image/jpeg,image/png,image/gif,image/webp,application/pdf"><div class="hint">JPG, PNG, GIF, WebP or PDF, up to 5 MB. Or paste a secure link instead.</div></div><div class="field"><label for="e-url">Or link to the file (https only)</label><input id="e-url" type="url" placeholder="https://"></div><div class="field"><label for="e-note">What does it show?</label><textarea id="e-note"></textarea></div><div class="row"><button class="btn" type="button" data-act="geo">Use my location</button><span class="muted small" id="geo">Optional</span></div><button class="btn primary" style="width:100%;margin-top:16px" type="submit">Submit evidence</button></form>`);
    $('#evform').dataset.id = id;
  }
  async function openMs(id) {
    const m = await API.milestone(id);
    modal(`${mhead(m.title, `${m.project} · ${m.vendor} · ${kes(m.amount_kes)}`)}<div class="row" style="margin-bottom:14px">${chipStatus(m.status)}${m.payout ? `<span class="chip">Payout ${esc(m.payout.status)}</span>` : ''}</div>${m.payout && m.payout.failure_reason ? `<div class="err">${esc(m.payout.failure_reason)}</div>` : ''}
    ${m.evidence.length ? `<div class="stack">${m.evidence.map(e => `<div class="card flat"><div class="row between"><span class="row"><b>${esc(e.by)}</b><span class="chip ${e.kind && e.kind !== 'photo' ? 'ok' : ''}">${EVK[e.kind] || 'Photo'}</span></span><span class="muted small">${ago(e.at)}</span></div>${e.note ? `<p style="margin:6px 0">${esc(e.note)}</p>` : ''}${e.kind === 'partner_txn' ? '<span class="muted small">Reported by the store\'s own system</span>' : /^\/files\/\d+$/.test(e.url) ? `<button class="btn sm" data-act="openfile" data-id="${esc(e.url.slice(7))}">Open uploaded file</button>` : /^https:\/\//.test(e.url) ? `<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer nofollow" class="small">${esc(e.url.replace(/^https?:\/\//, '').slice(0, 60))}</a>` : '<span class="muted small">Link hidden: not a secure address</span>'}${X.ev(e, m)}${e.lat != null ? `<div class="muted small">Location: ${num(e.lat, 4)}, ${num(e.lon, 4)}</div>` : ''}</div>`).join('')}</div>` : '<div class="empty">No evidence yet.</div>'}`, true);
  }

  /* ---------- events ---------- */
  document.addEventListener('change', e => { if (e.target.id === 'p-kind') { const on = ['farming', 'service'].includes(e.target.value); $('#p-rcpt').checked = on; $('#p-staged').checked = on; } });
  document.addEventListener('click', async e => {
    const el = e.target.closest('[data-act]'); if (!el) { if (st.pop && !e.target.closest('.relative')) { st.pop = false; renderPop(); } return; }
    const a = el.dataset.act, id = el.dataset.id; if (el.tagName === 'A') e.preventDefault();
    const A = {
      close: closeModal, home: () => goTop(HOME[st.user.role]), nav: () => goTop(el.dataset.k), back: goBack, open: () => go('project', id), tab: () => { st.tab = el.dataset.k; renderPage(); },
      authtab: () => { $('#app').innerHTML = authView(el.dataset.m); }, persona: () => doLogin(el.dataset.email), filter: () => { st.filter = el.dataset.c; renderPage(true); },
      logout: () => { API.logout(); if (st.unsub) st.unsub(); Object.assign(st, { user: null, route: { name: 'auth' }, back: [], live: false, pop: false }); boot(); },
      bell: async () => { st.pop = !st.pop; renderPop(); if (st.pop) { await loadNotifs(); } }, readall: async () => { await API.markRead(); loadNotifs(); },
      notif: () => { if (el.dataset.pid) { st.pop = false; go('project', el.dataset.pid); } },
      newproject: openNewProject, fund: () => openFund(st.route.id), plan: () => openPlan(st.route.id), addms: () => openAddMs(st.route.id),
      evidence: () => openEvidence(id), viewms: () => openMs(id), geo: () => { const g = $('#geo'); if (!navigator.geolocation) { g.textContent = 'Not available here'; return; } g.textContent = 'Locating…'; navigator.geolocation.getCurrentPosition(p => { g.textContent = `${p.coords.latitude.toFixed(4)}, ${p.coords.longitude.toFixed(4)}`; g.dataset.lat = p.coords.latitude; g.dataset.lon = p.coords.longitude; }, () => { g.textContent = 'Location blocked'; }); },
      verify: () => guard(() => API.verify(id), 'Marked as verified'),
      reject: async () => { const m = modal(`${mhead('Send back for rework')}<form id="rejform"><div class="field"><label for="r-why">What needs fixing?</label><textarea id="r-why" required minlength="3"></textarea></div><button class="btn danger" style="width:100%" type="submit">Send back</button></form>`); $('#rejform').dataset.id = id; },
      approve: async () => { if (await ask('Release payment?', `This sends <b>${kes(el.dataset.amt)}</b> from escrow straight to <b>${esc(el.dataset.v)}</b>. It cannot be recalled once delivered.`, 'Approve and pay')) guard(() => API.approve(id), 'Payment approved'); },
      retry: () => guard(() => API.retry(id), 'Retrying payout'),
      paypending: () => openCheckout({ provider_ref: el.dataset.ref, send_amount: el.dataset.amt, currency: el.dataset.ccy }),
      payok: () => pay(true), paydecline: () => pay(false), method: () => fundCtx && fundCtx.set(el.dataset.m),
      copy: () => { try { navigator.clipboard.writeText(el.dataset.v); toast('Copied'); } catch (e) { toast('Copy failed', 'Select the text and copy it.', true); } },
      paysteps: async () => { const x = (await API.fundings(st.route.id)).find(y => String(y.id) === String(id)); if (x) openSteps(x); },
      markrecv: async () => { const ref = prompt('Bank reference (optional)', ''); if (ref !== null) guard(() => API.adminMarkReceived(id, ref.trim()), 'Marked as received'); },
      stray: () => guard(() => API.adminSimulateStray(), 'Stray payment simulated'),
      allocate: async () => { const ps = await API.projects(); modal(`${mhead('Allocate payment', 'Pick the project this money belongs to. The normal fee applies.')}<form id="allocform" data-id="${esc(id)}"><div class="field"><label for="al-p">Project</label><select id="al-p">${ps.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('')}</select></div><button class="btn primary" style="width:100%" type="submit">Allocate to escrow</button></form>`); },
      refundum: () => modal(`${mhead('Record refund', 'Send the money back to the payer first (M-Pesa reversal or bank), then record the reference here.')}<form id="refundform" data-id="${esc(id)}"><div class="field"><label for="rf-r">Reversal or transfer reference</label><input id="rf-r" required minlength="3"></div><button class="btn danger" style="width:100%" type="submit">Mark as refunded</button></form>`),
      addviewer: () => personForm('Share with family', 'Email of their JengaPay account', 'viewer'), addinspector: () => personForm('Add a site inspector', 'Email of the inspector\'s account', 'inspector'),
      vverify: () => guard(() => API.verifyVendor(id), 'Vendor verified'), vsuspend: () => guard(() => API.suspendVendor(id), 'Vendor suspended'),
      kyc: () => guard(() => API.verifyKyc(id), 'Identity verified'), psettle: () => guard(() => API.settlePayout(id, el.dataset.ok === 'true'), 'Payout updated'),
      reset: async () => { if (await ask('Reset demo data?', 'Everyone testing will see the sample projects again and lose their changes.', 'Reset', true)) guard(() => API.resetDemo(), 'Demo data reset'); },
    };
    if (A[a]) A[a]();
  });
  async function pay(ok) { const m = $('#modal'), f = m._f; try { await API.payNow(f, ok); closeModal(); toast(ok ? 'Payment received' : 'Payment declined', ok ? 'Funds are now in escrow.' : '', !ok); refresh(true); } catch (e) { toast('Payment problem', e.message, true); } }
  let person = null;
  function personForm(title, label, kind) { person = kind; modal(`${mhead(title)}<form id="personform"><div class="err" id="perr2" hidden></div><div class="field"><label for="pe-email">${label}</label><input id="pe-email" type="email" required></div><button class="btn primary" style="width:100%" type="submit">${kind === 'viewer' ? 'Share' : 'Add'}</button></form>`); }
  async function doLogin(email) { try { const r = await API.login(email, st.accounts ? st.accounts.password : ''); if (r.mfa_required) return toast('Two-factor is on', 'Use the sign-in form and enter your code.', true); st.user = r; start(); } catch (e) { toast('Sign in failed', e.message, true); } }
  const showErr = (id, e) => { const n = $('#' + id); if (n) { n.textContent = e.message; n.hidden = false; } };
  document.addEventListener('submit', async e => {
    e.preventDefault(); const f = e.target, id = f.id; const btn = f.querySelector('[type=submit]'); if (btn) btn.disabled = true;
    try {
      if (id === 'authform') await submitAuth(f);
      else if (id === 'newproj') { const p = await API.createProject({ name: $('#p-name').value.trim(), kind: $('#p-kind').value, county: $('#p-county').value.trim() || null, budget_kes: parseFloat($('#p-budget').value), description: $('#p-desc').value.trim() || null, require_inspector: $('#p-insp').checked, require_receipt: $('#p-rcpt').checked, staged: $('#p-staged').checked }); closeModal(); toast('Project created'); go('project', p.id); }
      else if (id === 'fundform') { const mth = f.dataset.method, r = await API.fund(f.dataset.pid, f.dataset.qid, mth, mth === 'mpesa_stk' ? $('#f-phone').value : undefined); closeModal(); if (mth === 'card') { if (st.demo || API.demo) openCheckout(r); else if (r.checkout_url) window.open(r.checkout_url, '_blank', 'noopener'); } else openSteps(r); refresh(true); }
      else if (id === 'allocform') { const v = $('#al-p').value; await API.adminAllocate(f.dataset.id, isNaN(+v) ? v : +v); closeModal(); toast('Allocated to escrow'); refresh(true); }
      else if (id === 'refundform') { await API.adminRefund(f.dataset.id, $('#rf-r').value.trim()); closeModal(); toast('Marked as refunded'); refresh(true); }
      else if (id === 'planform') { const plan = f._plan; let n = 0; for (let i = 0; i < plan.length; i++) { if (!f.querySelector(`[data-i="${i}"]`).checked) continue; await API.addMilestone(f.dataset.pid, { title: plan[i][0], vendor_id: isNaN(+f.querySelector(`[data-v="${i}"]`).value) ? f.querySelector(`[data-v="${i}"]`).value : +f.querySelector(`[data-v="${i}"]`).value, amount_kes: parseFloat(f.querySelector(`[data-a="${i}"]`).value) }); n++; } closeModal(); toast(n + ' milestones added'); refresh(true); }
      else if (id === 'msform') { await API.addMilestone(f.dataset.pid, { title: $('#m-t').value.trim(), vendor_id: isNaN(+$('#m-v').value) ? $('#m-v').value : +$('#m-v').value, amount_kes: parseFloat($('#m-a').value) }); closeModal(); toast('Milestone added'); refresh(true); }
      else if (id === 'evform') { const g = $('#geo'); let eu = $('#e-url').value.trim(); const ef = $('#e-file').files[0]; if (ef) eu = (await API.upload(ef)).url; if (!eu) throw new Error('Choose a file or paste a link'); await API.evidence(f.dataset.id, { kind: $('#e-kind').value, url: eu, note: $('#e-note').value.trim() || null, lat: g.dataset.lat ? +g.dataset.lat : null, lon: g.dataset.lon ? +g.dataset.lon : null }); closeModal(); toast('Evidence submitted'); refresh(true); }
      else if (id === 'rejform') { await API.reject(f.dataset.id, $('#r-why').value.trim()); closeModal(); toast('Sent back for rework'); refresh(true); }
      else if (id === 'personform') { const em = $('#pe-email').value.trim(); await (person === 'viewer' ? API.addViewer(st.route.id, em) : API.addInspector(st.route.id, em)); closeModal(); toast(person === 'viewer' ? 'Shared with family' : 'Inspector added'); refresh(true); }
      else if (id === 'vendorform') { await API.createVendor({ name: $('#v-name').value.trim(), category: $('#v-cat').value, county: $('#v-county').value.trim() || null, payout_type: $('#v-type').value, payout_account: $('#v-acct').value.trim(), payout_reference: $('#v-ref').value.trim() || null, kra_pin: $('#v-kra').value.trim() || null }); toast('Submitted', 'We will verify your payout account shortly.'); refresh(true); }
    } catch (err) { const map = { newproj: 'perr', fundform: 'ferr', planform: 'plerr', msform: 'merr', evform: 'eerr', rejform: null, personform: 'perr2', vendorform: 'verr', authform: 'autherr' }; if (map[id]) showErr(map[id], err); else toast('Could not complete that', err.message, true); if (btn) btn.disabled = false; }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

  /* ---------- live ---------- */
  let rt = null;
  function onEvent(ev) {
    if (ev.type === 'live') { st.live = ev.ok; updateLive(); return; }
    if (ev.type === 'hello') return;
    if (ev.type === 'notify') { if (ev.user_id === st.user.id) { toast(ev.title, ev.body); loadNotifs(); } return; }
    clearTimeout(rt); rt = setTimeout(() => { if (st.user) refresh(true); }, 350);
  }
  function start() { st.route = { name: HOME[st.user.role] }; st.back = []; renderShell(); renderPage(); loadNotifs(); if (st.unsub) st.unsub(); st.unsub = API.subscribe(onEvent); }
  async function boot() {
    st.demo = await API.init(); st.accounts = st.demo ? await API.demoAccounts() : null;
    if (API.fatal) { $('#app').innerHTML = `<div class="wrap"><div class="card" style="margin-top:12vh;max-width:560px"><h2>Demo storage is not available</h2><p class="muted">${esc(API.fatal)}</p></div></div>`; return; }
    if (API.needsSeed) { $('#app').innerHTML = `<div class="wrap"><div class="card" style="margin-top:12vh;max-width:560px"><h2>Start the demo</h2><p class="muted">The shared sandbox is empty. Load the sample families, vendors and projects so everyone can try it.</p><button class="btn primary" id="seedbtn">Load demo data</button></div></div>`; $('#seedbtn').onclick = async () => { $('#seedbtn').disabled = true; try { await API.resetDemo(); API.needsSeed = false; boot(); } catch (e) { toast('Could not load demo data', e.message, true); $('#seedbtn').disabled = false; } }; return; }
    const me = await API.session(); if (me) { st.user = me; start(); } else $('#app').innerHTML = authView();
  }
  if (window.JP_EXTRA) window.JP_EXTRA({ GROUP, ring, journey, st, NAV, HOME, KIND, PAGES, X, API, $, esc, kes, num, ago, modal, closeModal, mhead, toast, ask, guard, go, goTop, refresh, table, head, empty, chipStatus, openFund, showErr, ROLE });
  let booted = false; const once = () => { if (!booted) { booted = true; boot(); } };
  if (document.readyState === 'loading') window.addEventListener('DOMContentLoaded', once); else once();
})();
