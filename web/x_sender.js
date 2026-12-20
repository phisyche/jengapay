/* Sender abroad: Home dashboard, simpler navigation, Shop, restyled wallet and account headers. */
(window.JP_PLUGINS = window.JP_PLUGINS || []).push(api => {
  const { st, NAV, HOME, PAGES, ring, esc, kes, num, ago, call, KIND, empty } = api;
  api.NAV.family.length = 0; [['home', 'Home'], ['projects', 'Projects'], ['invoices', 'Invoices'], ['me', 'Account']].forEach(r => api.NAV.family.push(r)); HOME.family = 'home';
  const kesR = n => 'KES ' + Math.round(Number(n || 0)).toLocaleString('en-KE');
  const short = n => { n = Number(n || 0); const a = Math.abs(n); return a >= 1e6 ? (n / 1e6).toFixed(a >= 1e7 ? 0 : 1) + 'M' : a >= 1e3 ? Math.round(n / 1e3) + 'K' : String(Math.round(n)); };

  /* ---- one short menu for senders ---- */
  const ROUTES = [['home', 'Home'], ['projects', 'Projects'], ['shop', 'Shop'], ['wallet', 'Wallet'], ['invoices', 'Invoices'], ['me', 'Account']];
  NAV.diaspora.length = 0; ROUTES.forEach(r => NAV.diaspora.push(r));
  HOME.diaspora = 'home';

  const EV = { order_created: 'Order placed', funding_succeeded: 'Money reached escrow', funding_started: 'Payment started', funding_failed: 'Payment failed', project_created: 'Project created', milestone_created: 'Stage added', evidence_added: 'Proof uploaded', milestone_verified: 'Work verified', milestone_approved: 'You approved a stage', payout_succeeded: 'Vendor paid', payout_failed: 'A payout failed', milestone_paid: 'Stage paid' };
  const ICON = {
    approve: '<path d="M5 12l5 5L20 7"/>', payment: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M3 10h18"/>', failed: '<path d="M12 8v5M12 17h.01"/><circle cx="12" cy="12" r="9"/>', overdue: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>' };
  const ACT = {
    approve: a => [a.ready ? 'Ready to release' : 'Proof uploaded', a.ready ? 'Release' : 'Review', 'ok'],
    payment: () => ['Waiting for your money to arrive', 'Open', 'info'], failed: () => ['Payout failed. Try again', 'Fix', 'bad'], overdue: () => ['Past its due date', 'Open', 'warn'] };
  const COLORS = ['#a28bff', '#14e0a0', '#ffc43d', '#ff7b92', '#5fd4ff', '#d9a7ff'];

  /* ---- charts: small, animated, no libraries ---- */
  function monthsChart(m) {
    const W = 560, H = 210, L = 34, B = 26, T = 10, n = m.labels.length, max = Math.max(1, ...m.funded, ...m.released), top = Math.ceil(max / 1e5) * 1e5 || 1e5;
    const gw = (W - L) / n, bw = Math.min(26, gw / 3), y = v => T + (H - T - B) * (1 - v / top);
    const grid = [0, .5, 1].map(f => `<line x1="${L}" x2="${W}" y1="${y(top * f)}" y2="${y(top * f)}" class="gl"/><text x="${L - 6}" y="${y(top * f) + 4}" text-anchor="end">${short(top * f)}</text>`).join('');
    const bars = m.labels.map((l, i) => {
      const cx = L + gw * i + gw / 2, f = m.funded[i], r = m.released[i], bar = (x, v, c, t) => v > 0 ? `<rect class="bx" x="${x}" y="${y(v)}" width="${bw}" height="${H - B - y(v)}" rx="6" fill="url(#${c})" style="--d:${i * 70}ms"><title>${t}: ${kesR(v)}</title></rect>` : '';
      return bar(cx - bw - 2, f, 'gv', l + ' · paid in') + bar(cx + 2, r, 'gm', l + ' · delivered') + `<text x="${cx}" y="${H - 6}" text-anchor="middle">${esc(l)}</text>`;
    }).join('');
    return `<svg class="mchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Money paid in and delivered by month"><defs><linearGradient id="gv" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a28bff"/><stop offset="1" stop-color="#6c3df5"/></linearGradient><linearGradient id="gm" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7cf0c9"/><stop offset="1" stop-color="#14e0a0"/></linearGradient></defs>${grid}${bars}</svg>
      <div class="legend"><span><i style="background:#8c6cf7"></i>Paid in</span><span><i style="background:#14e0a0"></i>Delivered</span></div>`;
  }
  function donut(items) {
    const tot = items.reduce((a, b) => a + b.kes, 0), R = 52, C = 2 * Math.PI * R; let off = 0;
    const seg = items.map((it, i) => { const len = C * it.kes / tot, s = `<circle cx="70" cy="70" r="${R}" fill="none" stroke="${COLORS[i % 6]}" stroke-width="18" stroke-dasharray="${len - 2} ${C - len + 2}" stroke-dashoffset="${-off}" transform="rotate(-90 70 70)" class="ds"><title>${esc(KIND[it.kind] || it.kind)}: ${kesR(it.kes)}</title></circle>`; off += len; return s; }).join('');
    return `<div class="donut"><svg viewBox="0 0 140 140" role="img" aria-label="Delivered by kind of project"><circle cx="70" cy="70" r="${R}" fill="none" stroke="var(--surface-2)" stroke-width="18"/>${seg}<text x="70" y="68" text-anchor="middle" class="dn">${short(tot)}</text><text x="70" y="84" text-anchor="middle" class="dl">KES</text></svg>
      <ul>${items.map((it, i) => `<li><i style="background:${COLORS[i % 6]}"></i><span>${esc(KIND[it.kind] || it.kind)}</span><b class="num">${Math.round(100 * it.kes / tot)}%</b></li>`).join('')}</ul></div>`;
  }

  /* ---- Home ---- */
  const hello = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; };
  PAGES.home = async () => {
    const d = await call('GET', '/me/overview'), t = d.totals, first = (d.name || '').split(' ')[0], fam = d.role === 'family';
    const pct = t.budget_kes ? 100 * t.released_kes / t.budget_kes : 0;
    const live = d.projects.filter(p => p.progress_pct < 100);
    const hero = `<section class="hm-hero"><div class="hm-hl"><p class="hm-hi">${hello()}, ${esc(first)}</p>
        <h1>${fam ? (d.projects.length ? `${d.projects.length} project${d.projects.length === 1 ? '' : 's'} <span>shared with you</span>` : 'Nothing shared yet') : d.projects.length ? `${kesR(t.released_kes)} <span>delivered in Kenya</span>` : 'Ready when you are'}</h1>
        <p class="hm-sub">${fam ? 'Follow each build, add receipts and photos as work happens, and see when payments are released.' : d.projects.length ? `${live.length} active project${live.length === 1 ? '' : 's'} · ${kesR(t.escrow_kes)} held safely until the work is proven` : 'Start a project or send a voucher. Your money stays in escrow until proof arrives.'}</p>
        <div class="row">${fam ? '<button class="btn primary" data-act="nav" data-k="projects">Open projects</button>' : '<button class="btn primary" data-act="newproject">New project</button><button class="btn glass" data-act="nav" data-k="shop">Send &amp; shop</button><button class="btn glass" data-act="nav" data-k="wallet">Add money</button>'}</div></div>
        <div class="hm-hr">${ring(pct, 150, 14)}<span class="hm-cap">of total budget delivered</span></div></section>`;
    const kpi = (fam ? [['Budget', kesR(t.budget_kes), 'v'], ['In escrow', kesR(t.escrow_kes), 'm'], ['Delivered', kesR(t.released_kes), 'g'], ['Stages paid', d.projects.reduce((a, p) => a + p.stages_paid, 0) + ' of ' + d.projects.reduce((a, p) => a + p.stages, 0), 's']] : [['Paid in', kesR(t.funded_kes), 'v'], ['In escrow', kesR(t.escrow_kes), 'm'], ['Delivered', kesR(t.released_kes), 'g'], ['In your wallet', kesR(d.wallet.kes_total), 's']])
      .map(([k, v, c]) => `<div class="card hm-k ${c}"><span class="k">${k}</span><span class="v num">${v}</span></div>`).join('');
    const acts = d.actions.length ? `<div class="stack">${d.actions.map(a => { const [txt, btn, tone] = ACT[a.type](a); return `<div class="hm-act ${tone}"><span class="ic"><svg viewBox="0 0 24 24">${ICON[a.type]}</svg></span><div class="grow"><b>${esc(a.title)}</b><div class="muted small">${esc(a.project)} · ${txt}</div></div><b class="num">${kesR(a.amount_kes)}</b><button class="btn sm ${tone === 'ok' ? 'primary' : ''}" data-act="open" data-id="${a.project_id}">${btn}</button></div>`; }).join('')}</div>`
      : `<div class="hm-calm"><span class="ic"><svg viewBox="0 0 24 24">${ICON.approve}</svg></span><div><b>You are all caught up</b><div class="muted small">${fam ? 'Nothing is waiting on you. Add proof from a project whenever work happens.' : 'Nothing needs your approval right now. We will tell you the moment something does.'}</div></div></div>`;
    const some = d.months.funded.some(Boolean) || d.months.released.some(Boolean);
    const charts = `<div class="grid g2 hm-ch"><div class="card"><h3>Money by month</h3><p class="muted small">Paid in versus delivered to vendors.</p>${some ? monthsChart(d.months) : '<div class="muted small" style="padding:30px 0">Charts appear after your first payment.</div>'}</div>
      <div class="card"><h3>Where it went</h3><p class="muted small">Delivered so far, by kind of project.</p>${d.by_kind.length ? donut(d.by_kind) : '<div class="muted small" style="padding:30px 0">Nothing delivered yet. The first released stage shows up here.</div>'}</div></div>`;
    const cards = d.projects.length ? `<div class="hm-proj">${d.projects.slice(0, 6).map(p => `<article class="card pcard hp" data-act="open" data-id="${p.id}">${ring(p.progress_pct, 58, 7)}<div class="grow"><b>${esc(p.name)}</b><div class="muted small">${p.stages ? `${p.stages_paid} of ${p.stages} stages paid` : esc(KIND[p.kind] || '')}${p.days_left != null ? ` · ${p.overdue ? Math.abs(p.days_left) + ' days late' : p.days_left + ' days left'}` : ''}</div>${p.next ? `<div class="small hp-n">Next: ${esc(p.next.title)}</div>` : ''}</div></article>`).join('')}</div>` : empty('No projects yet', '<p>Start with what you are building. You can add money and vendors after.</p><button class="btn primary" data-act="newproject">Create your first project</button>');
    const feed = d.recent.length ? `<div class="feed">${d.recent.slice(0, 6).map(e => `<div class="feed-item"><span class="feed-dot"></span><div class="grow"><b>${esc(EV[e.action] || e.action.replace(/_/g, ' '))}</b><div class="muted small">${esc(e.project)} · ${ago(e.at)}</div></div></div>`).join('')}</div>` : '<div class="muted small">Activity from your projects appears here.</div>';
    const wal = d.wallet.balances.length ? d.wallet.balances.map(b => `<span class="chip brand">${esc(b.currency)} ${num(b.balance, 2)}</span>`).join('') : '<span class="muted small">No balance yet.</span>';
    return hero + `<div class="grid g4 hm-kpi">${kpi}</div>`
      + `<div class="hm-sec"><div class="row between"><h2>${fam ? 'Waiting on you' : 'Needs you'}${d.action_count ? ` <span class="chip warn">${d.action_count}</span>` : ''}</h2></div>${acts}</div>`
      + charts
      + `<div class="hm-sec"><div class="row between"><h2>Your projects</h2><button class="btn sm ghost" data-act="nav" data-k="projects">See all</button></div>${cards}</div>`
      + `<div class="grid g2 hm-ch"><div class="card"><h3>Recent activity</h3>${feed}</div>${fam ? '<div class="card"><h3>How to help</h3><p class="muted">Open a project and add a photo or receipt to the stage that is being worked on. The sender then approves the payment, so clear proof makes it faster.</p><button class="btn" data-act="nav" data-k="projects">Open projects</button></div>' : `<div class="card"><h3>Wallet</h3><p class="muted small">Money you hold with us, ready to pay projects.</p><div class="row" style="gap:8px;margin:10px 0 14px">${wal}</div><button class="btn" data-act="nav" data-k="wallet">Open wallet</button></div>`}</div>`;
  };

  /* ---- Shop: one place for vouchers, goods, school fees and partner stores ---- */
  const GL = { voucher: '<path d="M3 4h2l2.4 10.5a1 1 0 0 0 1 .8h8.7a1 1 0 0 0 1-.8L20 8H6.2"/><circle cx="9" cy="19.5" r="1.4"/><circle cx="17" cy="19.5" r="1.4"/>', goods: '<path d="M3 8l9-5 9 5v9l-9 5-9-5zM3 8l9 5 9-5M12 13v9"/>', school_fees: '<path d="M2 9l10-5 10 5-10 5zM6 11.5V16c0 1.5 3 3 6 3s6-1.5 6-3v-4.5"/>' };
  const SVC = [['voucher', 'Supermarket voucher', 'Your family shops with it at the till.', '#a28bff'], ['goods', 'Goods from a wholesaler', 'Stock or household goods, delivered.', '#14e0a0'], ['school_fees', 'School fees', 'Paid to the school against the admission number.', '#ffc43d']];
  PAGES.shop = async () => {
    const stores = (await PAGES.stores()).replace(/^<div class="page-head">[\s\S]*?<\/p><\/div><\/div>/, '');
    return `<div class="page-head"><div><h1>Shop for family</h1><p>Pay from abroad. The shop, wholesaler or school is paid only after proof.</p></div><button class="btn" data-act="nav" data-k="vendors">Browse verified vendors</button></div>
      <div class="grid g3 shop-g">${SVC.map(([k, t, d, c]) => `<article class="card svc" style="--ac:${c}"><span class="svc-ic"><svg viewBox="0 0 24 24">${GL[k]}</svg></span><h3>${t}</h3><p class="muted">${d}</p><button class="btn primary" data-act="order" data-k="${k}">Start</button></article>`).join('')}</div>
      <h2 style="margin:30px 0 4px">Partner stores</h2>${stores}
      <p class="muted small" style="margin-top:18px">Merchant names in the demo are placeholders. Live vouchers and school payments need an agreement with each merchant.</p>`;
  };

  /* ---- Account header ---- */
  const prevMe = PAGES.me;
  PAGES.me = async () => {
    const [html, u] = await Promise.all([prevMe(), call('GET', '/me')]);
    const hero = `<section class="acc-hero"><span class="avatar big">${esc((u.name || '?')[0])}</span><div class="grow"><h1>${esc(u.name)}</h1><p>${esc(u.email)}</p><div class="acc-chips"><span class="chip brand">${esc(api.ROLE[u.role] || u.role)}</span><span class="chip ${u.kyc_status === 'verified' ? 'ok' : 'warn'}">${u.kyc_status === 'verified' ? 'Identity verified' : 'Identity not verified yet'}</span>${u.country ? `<span class="chip">${esc(u.country)}</span>` : ''}</div></div></section>`;
    return html.replace(/<div class="page-head">[\s\S]*?<\/p><\/div><\/div>/, hero);
  };
});
