/* Admin, vendor and inspector: grouped menu, simple home screens, same visual language as the sender's Home. */
(window.JP_PLUGINS = window.JP_PLUGINS || []).push(api => {
  const { st, NAV, HOME, PAGES, GROUP, esc, kes, num, call, API, chipStatus, empty, chartCard } = api;
  const kesR = n => 'KES ' + Math.round(Number(n || 0)).toLocaleString('en-KE');
  const replaceNav = (role, items) => { NAV[role].length = 0; items.forEach(i => NAV[role].push(i)); };
  const hero = ({ hi, title, sub, btns = '', ringHtml = '' }) => `<section class="hm-hero"><div class="hm-hl"><p class="hm-hi">${hi}</p><h1>${title}</h1><p class="hm-sub">${sub}</p><div class="row">${btns}</div></div>${ringHtml ? `<div class="hm-hr">${ringHtml}</div>` : ''}</section>`;
  const tile = (k, v, c) => `<div class="card hm-k ${c}"><span class="k">${k}</span><span class="v num">${v}</span></div>`;
  const rowAct = (tone, icon, title, sub, btn, key) => `<div class="hm-act ${tone}"><span class="ic"><svg viewBox="0 0 24 24">${icon}</svg></span><div class="grow"><b>${title}</b><div class="muted small">${sub}</div></div><button class="btn sm ${tone === 'ok' ? 'primary' : ''}" data-act="nav" data-k="${key}">${btn}</button></div>`;
  const I = { check: '<path d="M5 12l5 5L20 7"/>', alert: '<path d="M12 8v5M12 17h.01"/><circle cx="12" cy="12" r="9"/>', user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4-6 8-6s7 2 8 6"/>', coin: '<circle cx="12" cy="12" r="9"/><path d="M9 9.5c0-1.2 1.3-2 3-2s3 .8 3 2-1.3 1.8-3 2-3 .8-3 2 1.3 2 3 2 3-.8 3-2"/>' };
  const hello = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; };
  const first = () => (st.user.name || '').split(' (')[0].replace(/^(Eng|Dr|Mr|Mrs|Ms|Prof)\.?\s+/i, '').split(' ')[0];

  /* ---------- admin: six menu entries, pages grouped under them ---------- */
  const G = {
    overview: ['Overview', [['overview', 'Overview'], ['insights', 'Insights']], false],
    'a-users': ['People', [['a-users', 'People'], ['a-kyc', 'Identity'], ['a-vendors', 'Vendors']], true],
    'a-projects': ['Projects', [['a-projects', 'Projects']], false],
    'a-fundings': ['Money', [['a-fundings', 'Funding'], ['a-payouts', 'Payouts'], ['a-unmatched', 'Unmatched'], ['a-treasury', 'Treasury'], ['a-ledger', 'Ledger'], ['invoices', 'Invoices']], true],
    'a-messages': ['Operations', [['a-messages', 'Messages'], ['a-mpesa', 'M-Pesa'], ['a-golive', 'Go-live'], ['a-audit', 'Activity'], ['a-waitlist', 'Waitlist']], true],
  };
  replaceNav('admin', [...Object.entries(G).map(([k, g]) => [k, g[0]]), ['me', 'Account']]);
  Object.entries(G).forEach(([top, [, pages, tabs]]) => pages.forEach(([r, label]) => {
    GROUP[r] = top;
    const orig = PAGES[r]; if (!orig) return;
    PAGES[r] = async (id) => (tabs ? `<div class="subnav" role="tablist">${pages.map(([k, l]) => `<button type="button" role="tab" data-act="nav" data-k="${k}" aria-selected="${k === r}">${l}</button>`).join('')}</div>` : '') + await orig(id);
  }));
  HOME.admin = 'overview';

  PAGES.overview = async () => {
    const [s, an] = await Promise.all([API.adminStats(), call('GET', '/analytics')]);
    const ok = s.reconcile.ok, need = [];
    if (!ok) need.push(rowAct('bad', I.alert, 'Books do not balance', s.reconcile.issues.map(i => esc(i.type)).join(', '), 'Open ledger', 'a-ledger'));
    if (s.failed_payouts) need.push(rowAct('bad', I.alert, `${s.failed_payouts} failed payout${s.failed_payouts === 1 ? '' : 's'}`, 'Vendors are waiting to be paid', 'Fix', 'a-payouts'));
    if (s.pending_vendors) need.push(rowAct('warn', I.user, `${s.pending_vendors} vendor${s.pending_vendors === 1 ? '' : 's'} to verify`, 'They cannot be chosen for work until verified', 'Review', 'a-vendors'));
    if (s.unverified_senders) need.push(rowAct('warn', I.user, `${s.unverified_senders} sender${s.unverified_senders === 1 ? '' : 's'} without identity check`, 'Their sending limit stays low', 'Review', 'a-kyc'));
    if (s.pending_payouts) need.push(rowAct('info', I.coin, `${s.pending_payouts} payout${s.pending_payouts === 1 ? '' : 's'} in flight`, 'Waiting for the provider to confirm', 'Open', 'a-payouts'));
    return hero({ hi: `${hello()}, ${esc(first())}`, title: `${kesR(s.escrow_kes)} <span>held in escrow right now</span>`, sub: ok ? 'Books balance: the ledger nets to zero and every escrow account matches funding minus payouts.' : 'The books do not balance. Check the ledger before anything else.',
      btns: `${st.demo && API.resetDemo ? '<button class="btn glass" data-act="reset">Reset demo data</button>' : ''}<button class="btn glass" data-act="nav" data-k="a-treasury">Treasury</button>`,
      ringHtml: `<span class="ring" style="width:150px;height:150px"><svg viewBox="0 0 150 150"><circle class="t" cx="75" cy="75" r="68" stroke-width="14"/><circle class="v" cx="75" cy="75" r="68" stroke-width="14" style="--c:427.3;--o:${ok ? 0 : 320};${ok ? '' : 'stroke:#ff7b92'}" transform="rotate(-90 75 75)"/></svg><b style="font-size:1.1rem">${ok ? 'Balanced' : 'Check'}</b></span><span class="hm-cap">books</span>` })
      + `<div class="grid g4 hm-kpi">${tile('Received', kesR(s.funded_gross_kes), 'v')}${tile('Held in escrow', kesR(s.escrow_kes), 'm')}${tile('Paid to vendors', kesR(s.paid_out_kes), 'g')}${tile('Fees earned', kesR(s.fees_kes), 's')}</div>`
      + `<div class="hm-sec"><h2>Needs attention${need.length ? ` <span class="chip warn">${need.length}</span>` : ''}</h2>${need.length ? `<div class="stack">${need.join('')}</div>` : `<div class="hm-calm"><span class="ic"><svg viewBox="0 0 24 24">${I.check}</svg></span><div><b>Nothing waiting</b><div class="muted small">No failed payouts, no vendors or senders to verify.</div></div></div>`}</div>`
      + `<div class="hm-sec"><h2>Platform at a glance</h2><div class="grid g4">${tile('Projects', s.projects, 'v')}${tile('Vendors to verify', s.pending_vendors, 'm')}${tile('Payouts in flight', s.pending_payouts, 'g')}${tile('Live connections', s.live_connections ?? 'n/a', 's')}</div></div>`
      + (an.charts.length ? `<div class="grid g2 hm-ch">${an.charts.map(chartCard).join('')}</div>` : '');
  };

  /* ---------- vendor: business home ---------- */
  replaceNav('vendor', [['dashboard', 'My business'], ['invoices', 'Invoices'], ['me', 'Account']]);
  const prevDash = PAGES.dashboard;
  PAGES.dashboard = async () => {
    if (st.user.role !== 'vendor') return prevDash();
    const [d, an] = await Promise.all([API.vendorDashboard(), call('GET', '/analytics')]), p = d.profiles[0];
    if (!p) return prevDash();
    const todo = d.jobs.filter(j => ['PLANNED', 'SUBMITTED', 'VERIFIED'].includes(j.status)), paid = d.jobs.filter(j => j.status === 'PAID'), moving = d.jobs.filter(j => !todo.includes(j) && !paid.includes(j));
    const job = j => `<div class="card ms"><div><div class="ms-title">${esc(j.title)}</div><div class="muted small">${esc(j.project)} · ${esc(j.county || '')}</div></div><div class="ms-actions"><b class="num">${kes(j.amount_kes)}</b>${chipStatus(j.status)}${['PLANNED', 'SUBMITTED', 'VERIFIED'].includes(j.status) ? `<button class="btn sm primary" data-act="evidence" data-id="${esc(j.id)}">Add proof</button>` : ''}<button class="btn sm" data-act="viewms" data-id="${esc(j.id)}">Details</button></div></div>`;
    const sect = (t, list, e) => `<div class="hm-sec"><h2>${t} <span class="chip">${list.length}</span></h2>${list.length ? `<div class="stack">${list.map(job).join('')}</div>` : `<div class="muted small">${e}</div>`}</div>`;
    const status = p.status === 'verified' ? '<span class="chip ok">Verified</span>' : p.status === 'pending' ? '<span class="chip warn">Waiting for verification</span>' : '<span class="chip bad">Suspended</span>';
    return hero({ hi: `${esc(p.category)} · paid via ${esc(p.payout_type)} ${esc(p.payout_account)} ${status}`, title: `${kesR(d.paid_kes)} <span>paid to ${esc(p.name)}</span>`, sub: todo.length ? `${todo.length} job${todo.length === 1 ? '' : 's'} waiting for your proof. Upload photos or a receipt to get paid.` : 'No jobs waiting on you. New work appears here when a sender assigns it.', btns: '<button class="btn glass" data-act="editmybiz">Edit business</button>' })
      + `<div class="grid g4 hm-kpi">${tile('Paid to you', kesR(d.paid_kes), 'g')}${tile('Coming up', kesR(d.upcoming_kes), 'm')}${tile('Jobs', d.jobs.length, 'v')}${tile('Waiting for proof', todo.length, 's')}</div>`
      + sect('Needs your proof', todo, 'Nothing waiting.') + sect('Being paid', moving, 'Nothing in flight.') + sect('Paid', paid, 'No payments yet.')
      + (an.charts.length ? `<div class="grid g2 hm-ch">${an.charts.map(chartCard).join('')}</div>` : '');
  };

  /* ---------- inspector ---------- */
  replaceNav('inspector', [['queue', 'Site checks'], ['me', 'Account']]);
  PAGES.queue = async () => {
    const q = await API.inspectorQueue();
    const row = (m, act) => `<div class="card ms"><div><div class="ms-title">${esc(m.title)}</div><div class="muted small">${esc(m.project)} · ${esc(m.vendor)} · ${kes(m.amount_kes)}</div></div><div class="ms-actions">${chipStatus(m.status)}<button class="btn sm" data-act="viewms" data-id="${esc(m.id)}">Evidence (${m.evidence_count})</button>${act ? `<button class="btn sm primary" data-act="verify" data-id="${esc(m.id)}">Verify work</button><button class="btn sm danger" data-act="reject" data-id="${esc(m.id)}">Send back</button>` : ''}</div></div>`;
    const n = q.to_verify.length;
    return hero({ hi: `${hello()}, ${esc(first())}`, title: n ? `${n} job${n === 1 ? '' : 's'} <span>waiting for your check</span>` : 'All checked <span>nothing waiting</span>', sub: 'Compare the photos and receipts with the work on site, then verify or send it back. Money is released only after you sign off.' })
      + `<div class="hm-sec"><h2>Waiting for you</h2>${n ? `<div class="stack">${q.to_verify.map(m => row(m, 1)).join('')}</div>` : `<div class="hm-calm"><span class="ic"><svg viewBox="0 0 24 24">${I.check}</svg></span><div><b>You are all caught up</b><div class="muted small">New jobs show up here as vendors upload proof.</div></div></div>`}</div>`
      + `<div class="hm-sec"><h2>Other stages on your projects</h2>${q.other.length ? `<div class="stack">${q.other.map(m => row(m, 0)).join('')}</div>` : '<div class="muted small">None.</div>'}</div>`;
  };
  HOME.vendor = 'dashboard'; HOME.inspector = 'queue';
});
