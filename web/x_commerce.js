/* Commerce screens: partner stores, wallet and exchange, invoices, treasury, project duration. */
(window.JP_PLUGINS = window.JP_PLUGINS || []).push(api => {
  const { st, NAV, PAGES, X, A, esc, kes, num, ago, toast, call, formModal, ok, closeModal, modal, mhead, head, empty, table, openFund, refresh, $ } = api;
  const money = (c, v) => `${esc(c)} ${num(v, 2)}`;
  const day = s => s ? new Date(s).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : '';
  const role = () => st.user.role;
  const bar = (pct, cls) => `<div class="bar"><i class="${cls || ''}" style="width:${Math.max(0, Math.min(100, pct))}%"></i></div>`;

  /* ---- navigation ---- */
  NAV.diaspora.splice(2, 0, ['stores', 'Partner stores'], ['wallet', 'Wallet']);
  NAV.diaspora.push(['invoices', 'Invoices']); NAV.vendor.push(['invoices', 'Invoices']); NAV.family.push(['invoices', 'Invoices']);
  NAV.admin.splice(NAV.admin.length - 1, 0, ['a-treasury', 'Treasury'], ['invoices', 'Invoices'], ['a-waitlist', 'Waitlist']);

  /* ---- duration on the project page and milestones ---- */
  const oProj = X.proj, oMs = X.ms;
  X.proj = (p, r) => {
    const t = p.timeline;
    const tl = t ? `<div class="card flat" style="margin:14px 0"><div class="row between"><b>Timeline</b><span class="chip ${t.overdue ? 'bad' : t.days_left <= 7 ? 'warn' : 'ok'}">${t.overdue ? Math.abs(t.days_left) + ' days overdue' : t.days_left + ' days left'}</span></div>${bar(t.pct_time, t.overdue ? 'bad' : '')}<div class="muted small">Started ${day(t.start)} · due ${day(t.due)} · ${t.days_total} day plan</div></div>` : '';
    return tl + oProj(p, r);
  };
  X.ms = (m, p, r) => (m.due_at ? `<span class="chip ${m.overdue ? 'bad' : ''}" title="Due ${esc(day(m.due_at))}">${m.status === 'PAID' ? 'Paid ' + esc(day(m.paid_at)) : (m.overdue ? 'Overdue' : 'Due') + ' ' + esc(day(m.due_at))}</span>` : '') + oMs(m, p, r);

  /* ---- partner stores ---- */
  const STAGE = { issued: ['warn', 'Not used yet'], partial: ['info', 'Partly used'], redeemed: ['ok', 'Fully used'] };
  const orderCard = o => {
    const s = STAGE[o.status] || ['', o.status], paid = o.milestone_status === 'PAID', ready = o.status === 'redeemed' && !['PAID', 'PAYOUT_PENDING'].includes(o.milestone_status);
    return `<div class="card"><div class="row between"><div><b>${esc(o.store)}</b> for ${esc(o.recipient)}<div class="muted small">${ago(o.created_at)}${o.due_at ? ' · due ' + esc(day(o.due_at)) : ''}</div></div><b class="num">${kes(o.amount_kes)}</b></div>
      ${bar(100 * o.spent_kes / o.amount_kes, paid ? '' : 'info')}
      <div class="row" style="gap:8px;flex-wrap:wrap;margin:8px 0"><span class="chip ${o.active ? 'ok' : 'warn'}">${o.active ? 'Voucher active' : 'Waiting for payment'}</span><span class="chip ${s[0]}">${s[1]}: ${kes(o.spent_kes)}</span><span class="chip ${o.receipts ? 'ok' : 'warn'}">${o.receipts} receipt${o.receipts === 1 ? '' : 's'} from family</span>${o.invoice ? `<span class="chip">${esc(o.invoice)}</span>` : ''}${paid ? '<span class="chip ok">Store paid</span>' : ''}</div>
      ${o.voucher_code ? `<div class="muted small">Voucher code</div><div class="num" style="font-size:20px;letter-spacing:1px">${esc(o.voucher_code)}</div>` : '<p class="muted small">The voucher code appears once the money is in escrow.</p>'}
      ${o.txns.length ? `<div class="stack" style="margin:8px 0">${o.txns.map(t => `<div class="muted small">Till ${esc(t.ref)} · ${kes(t.amount_kes)}${t.branch ? ' · ' + esc(t.branch) : ''} · ${ago(t.at)}${t.items ? ' · ' + t.items.map(i => esc(i.name)).join(', ') : ''}</div>`).join('')}</div>` : ''}
      ${o.commission_kes != null ? `<div class="muted small">Our commission on this order: ${kes(o.commission_kes)}</div>` : ''}
      <div class="row" style="gap:8px;flex-wrap:wrap">${!o.active ? `<button class="btn sm primary" data-act="fundproj" data-id="${o.project_id}">Pay for this order</button>` : ''}
        ${!paid ? `<button class="btn sm" data-act="evidence" data-id="${o.milestone_id}">Add receipt</button>` : ''}
        ${o.active && o.status !== 'redeemed' && st.demo ? `<button class="btn sm" data-act="tillspend" data-id="${o.id}">Simulate the store till</button>` : ''}
        ${ready ? `<button class="btn sm primary" data-act="relorder" data-id="${o.milestone_id}">Release payment to store</button>` : ''}
        <button class="btn sm" data-act="viewms" data-id="${o.milestone_id}">Evidence</button></div></div>`;
  };
  PAGES.stores = async () => {
    const [stores, orders] = await Promise.all([call('GET', '/partners'), call('GET', '/partner/orders')]);
    return head('Partner stores', 'Pay a supermarket directly. Family in Kenya shops with the voucher, the store reports every purchase to us, and your family adds the receipt. Money moves only when both agree.')
      + `<div class="grid g3">${stores.map(s => `<div class="card"><h3>${esc(s.name.replace(' (demo)', ''))}</h3><p class="muted small">${esc(s.county || '')}</p><button class="btn primary" data-act="neworder" data-slug="${esc(s.slug)}" data-name="${esc(s.name.replace(' (demo)', ''))}">Send a voucher</button></div>`).join('') || empty('No partner stores yet', '')}</div>`
      + `<h2 style="margin:26px 0 12px">Your store orders</h2>` + (orders.length ? `<div class="stack">${orders.map(orderCard).join('')}</div>` : empty('No store orders yet', '<p>Choose a store above to send your first voucher.</p>'));
  };

  /* ---- wallet ---- */
  const W = { frm: 'USD', to: 'KES' };
  PAGES.wallet = async () => {
    const w = await call('GET', '/wallet'), cc = w.balances.map(b => b.currency);
    const sel = (id, v) => `<select id="${id}">${cc.map(c => `<option ${c === v ? 'selected' : ''}>${c}</option>`).join('')}</select>`;
    return head('Wallet', 'Hold dollars, dirhams, riyals or shillings with us. Exchange between them, then pay for projects and store orders straight from the balance.')
      + `<div class="wal-total"><div><span>Total balance, about</span><b class="num">KES ${num(w.balances.reduce((a, b) => a + b.balance * (w.rates_to_kes[b.currency] || 0), 0), 0)}</b></div><div class="row"><button class="btn primary" data-act="wdeposit">Add money</button><button class="btn glass" data-act="wfund">Pay a project</button></div></div>
      <div class="grid g4">${w.balances.map((b, i) => `<div class="card cur-card" style="--g:${['#a28bff', '#14e0a0', '#ffc43d', '#ff7b92', '#5fd4ff'][i % 5]}"><span class="cc">${esc(b.currency)}</span><span class="num">${num(b.balance, 2)}</span><span class="eq">${b.currency === 'KES' ? 'Kenyan shillings' : '≈ KES ' + num(b.balance * (w.rates_to_kes[b.currency] || 0), 0)}</span></div>`).join('')}</div>
      <div style="height:14px"></div>
      <div class="card"><h3>Exchange</h3><div class="row" style="gap:8px;flex-wrap:wrap;margin-top:8px">${sel('wx-from', W.frm)}<span>to</span>${sel('wx-to', W.to)}<input id="wx-amt" type="number" min="1" step="0.01" placeholder="Amount" style="max-width:140px"><button class="btn primary" data-act="wconvert">Exchange</button></div><div class="muted small" id="wx-q" style="margin-top:8px">Enter an amount to see the rate. Our margin is ${w.spread_pct}% off the mid-market rate.</div></div>
      <h2 style="margin:26px 0 12px">Activity</h2>` + table(['When', 'What', 'Amount', 'Status'], w.history.map(t => [ago(t.at), t.kind === 'convert' ? `Exchange ${esc(t.currency)} to ${esc(t.to_currency)} at ${num(t.rate, 4)}` : t.kind === 'fund' ? `Paid project #${t.project_id}` : `Deposit ${esc(t.reference || '')}`, t.kind === 'convert' ? `${money(t.currency, t.amount)} → ${money(t.to_currency, t.to_amount)}` : money(t.currency, t.amount), `<span class="chip ${t.status === 'completed' ? 'ok' : 'warn'}">${esc(t.status)}</span>`]), 'No wallet activity yet.')
      + (w.fx && w.fx.attribution ? `<p class="muted small" style="margin-top:12px"><a href="${esc(w.fx.attribution.url)}" target="_blank" rel="noopener nofollow">${esc(w.fx.attribution.text)}</a>. Reference mid-market rates, updated daily.</p>` : '');
  };
  let qTimer;
  document.addEventListener('input', e => {
    if (!['wx-amt', 'wx-from', 'wx-to'].includes(e.target.id)) return;
    clearTimeout(qTimer);
    qTimer = setTimeout(async () => {
      const f = $('#wx-from').value, t = $('#wx-to').value, a = +$('#wx-amt').value, out = $('#wx-q'); if (!out) return;
      W.frm = f; W.to = t;
      if (!a || f === t) { out.textContent = f === t ? 'Pick two different currencies.' : 'Enter an amount to see the rate.'; return; }
      try { const q = await call('GET', `/wallet/quote?frm=${f}&to=${t}&amount=${a}`); out.innerHTML = `You get about <b>${money(t, q.you_get)}</b> at ${num(q.rate, 4)} ${esc(t)} per ${esc(f)} (mid-market ${num(q.mid_rate, 4)}).`; } catch (err) { out.textContent = err.message; }
    }, 250);
  });

  /* ---- invoices ---- */
  const KIND = { funding: 'Payment into escrow', payout: 'Payment to merchant', deposit: 'Wallet deposit', exchange: 'Currency exchange' };
  PAGES.invoices = async () => {
    const rows = await call('GET', '/invoices');
    return head('Invoices', 'Every payment has an invoice. Attach receipts, delivery notes or the merchant\'s KRA eTIMS invoice to it.')
      + table(['Invoice', 'For', 'Project', 'Total', 'Status', ''], rows.map(i => [`<b>${esc(i.number)}</b><div class="muted small">${ago(i.issued_at)}</div>`, esc(KIND[i.kind] || i.kind), esc(i.project || ''), money(i.currency, i.total), `<span class="chip ${i.status === 'paid' ? 'ok' : i.status === 'void' ? 'bad' : 'warn'}">${esc(i.status)}</span>`, `<button class="btn sm" data-act="viewinv" data-id="${i.id}">Open</button>`]), 'No invoices yet.');
  };
  const openInvoice = async id => {
    const i = await call('GET', `/invoices/${id}`);
    const docs = i.docs.length ? `<div class="stack">${i.docs.map(d => `<div class="row between"><span>${esc(d.name)} <span class="chip">${esc(d.kind.replace('_', ' '))}</span></span>${/^\/files\/\d+$/.test(d.url) ? `<button class="btn sm" data-act="openfile" data-id="${esc(d.url.slice(7))}">Open</button>` : /^https:\/\//.test(d.url) ? `<a href="${esc(d.url)}" target="_blank" rel="noopener noreferrer nofollow" class="small">Open</a>` : ''}</span></div>`).join('')}</div>` : '<p class="muted small">No supporting documents yet.</p>';
    modal(`${mhead(i.number, `${KIND[i.kind] || i.kind} · issued ${day(i.issued_at)}`)}<div id="inv-print"><div class="row between"><div><div class="muted small">Billed to</div><b>${esc(i.bill_to)}</b></div>${i.vendor ? `<div><div class="muted small">Merchant</div><b>${esc(i.vendor)}</b>${i.vendor_kra_pin ? `<div class="muted small">KRA PIN ${esc(i.vendor_kra_pin)}</div>` : ''}</div>` : ''}<span class="chip ${i.status === 'paid' ? 'ok' : 'warn'}">${esc(i.status)}</span></div>
      ${i.project ? `<p class="muted small">Project: ${esc(i.project)}</p>` : ''}
      <div class="stack" style="margin:12px 0">${i.lines.map(l => `<div class="row between"><span>${esc(l.desc)}</span><b class="num">${money(i.currency, l.amount)}</b></div>`).join('')}</div>
      <div class="row between"><b>Total</b><b class="num">${money(i.currency, i.total)}</b></div>${i.paid_at ? `<div class="muted small">Paid ${day(i.paid_at)}</div>` : ''}
      <h3 style="margin-top:18px">Supporting documents</h3>${docs}</div>
      <div class="row" style="margin-top:14px;gap:8px"><button class="btn" data-act="invdoc" data-id="${i.id}">Attach a document</button><button class="btn" data-act="invprint">Print</button></div>`, true);
  };

  /* ---- admin: treasury ---- */
  PAGES['a-treasury'] = async () => {
    const [t, pend, vs] = await Promise.all([call('GET', '/admin/treasury'), call('GET', '/admin/wallet/pending'), call('GET', '/admin/vendors')]);
    const cols = ['customer_wallets', 'escrow', 'fx_position', 'revenue', 'clearing', 'suspense', 'pending_deposits'];
    const L = { customer_wallets: 'Customer wallets', escrow: 'Held in escrow', fx_position: 'Our FX position', revenue: 'Revenue', clearing: 'Received (clearing)', suspense: 'Suspense', pending_deposits: 'Deposits awaiting bank' };
    const stores = vs.filter(v => v.category === 'Supermarket');
    return head('Treasury', 'Our balances in each currency, from the ledger. Match them against the real bank accounts. A negative FX position is a currency we owe customers and must hold or hedge.')
      + (Object.keys(t.unbalanced).length ? `<div class="err">Ledger does not balance in: ${esc(Object.keys(t.unbalanced).join(', '))}</div>` : '')
      + table(['Currency', ...cols.map(c => L[c])], Object.entries(t.currencies).map(([c, d]) => [`<b>${esc(c)}</b>`, ...cols.map(k => d[k] == null ? '<span class="muted">-</span>' : `<span class="num">${num(Math.abs(d[k]) < 0.005 ? 0 : (k === 'clearing' ? -d[k] : d[k]), 2)}</span>`)]), 'No balances yet.')
      + '<p class="muted small">' + esc(t.note) + '</p>'
      + `<h2 style="margin:26px 0 12px">Deposits to confirm</h2>` + table(['Ref', 'Sender', 'Amount', ''], pend.map(p => [esc(p.reference), esc(p.user), money(p.currency, p.amount), `<button class="btn sm primary" data-act="wdec" data-id="${p.id}" data-a="confirm">Money arrived</button> <button class="btn sm danger" data-act="wdec" data-id="${p.id}" data-a="reject">Reject</button>`]), 'Nothing waiting.')
      + `<h2 style="margin:26px 0 12px">Partner stores</h2>` + table(['Store', 'Partner code', 'Commission', ''], stores.map(v => [esc(v.name), esc(v.partner_slug || 'not linked'), v.partner_slug ? (v.commission_bps / 100) + '%' : '-', `<button class="btn sm" data-act="cfgpartner" data-id="${v.id}" data-slug="${esc(v.partner_slug || '')}" data-bps="${v.commission_bps || 0}">Edit</button>`]), 'No supermarkets registered.');
  };

  /* ---- actions ---- */
  const depositFields = [{ k: 'ccy', label: 'Currency', type: 'select', opts: [['USD', 'USD'], ['AED', 'AED'], ['SAR', 'SAR'], ['QAR', 'QAR'], ['KES', 'KES']], value: 'USD' }, { k: 'amt', label: 'Amount', type: 'number', min: 1, step: '0.01', req: 1 }];
  Object.assign(A, {
    neworder: el => formModal('neworder', `Send a ${el.dataset.name} voucher`, 'Your family shops with the voucher code. The store tells us what was bought.', [
      { k: 'amt', label: 'Voucher value (KES)', type: 'number', min: 100, step: '1', req: 1 }, { k: 'name', label: 'Who will shop?', req: 1 }, { k: 'phone', label: 'Their phone (we text the code)', ph: '07…' },
      { k: 'email', label: 'Their account email (lets them upload receipts)', type: 'email' }, { k: 'days', label: 'Use within (days)', type: 'number', min: 1, step: '1', value: 30 }, { k: 'note', label: 'Note', type: 'textarea' }], 'Create order',
    async v => { const o = await call('POST', `/partners/${el.dataset.slug}/orders`, { amount_kes: +v.amt, recipient_name: v.name, recipient_phone: v.phone || null, recipient_email: v.email || null, duration_days: v.days ? +v.days : null, note: v.note || null }); closeModal(); toast('Order created', 'Pay for it to activate the voucher.'); refresh(true); openFund(o.project_id); }),
    fundproj: el => openFund(+el.dataset.id),
    tillspend: async el => { try { await call('POST', `/sim/partner-orders/${el.dataset.id}/spend`, {}); toast('The store reported a purchase', 'Demo only: a real store sends this itself.'); refresh(true); } catch (e) { toast('Could not simulate', e.message, true); } },
    relorder: async el => { try { await call('POST', `/milestones/${el.dataset.id}/approve`); toast('Payment released', 'The store is being paid.'); refresh(true); } catch (e) { toast('Could not release', e.message, true); } },
    wdeposit: () => formModal('wdep', 'Add money', 'Send a bank transfer with the reference we show you. We credit your wallet when it arrives.', depositFields, 'Get bank details',
      async v => { const r = await call('POST', '/wallet/deposit', { currency: v.ccy, amount: +v.amt }); const w = await call('GET', '/wallet');
        closeModal(); modal(`${mhead('Bank transfer details', 'Use this reference so we can match your payment.')}<div class="stack">${Object.entries({ ...r.instructions }).map(([k, x]) => `<div class="row between"><span class="muted">${esc(k.replace('_', ' '))}</span><b>${esc(x)}</b></div>`).join('')}<div class="row between"><span class="muted">Amount</span><b>${money(r.currency, r.amount)}</b></div></div>
          ${w.can_instant_deposit ? `<button class="btn" style="width:100%;margin-top:14px" data-act="wdepinstant" data-ccy="${esc(v.ccy)}" data-amt="${+v.amt}">Demo: pretend it arrived</button>` : ''}`); }),
    wdepinstant: async el => { try { await call('POST', '/wallet/deposit', { currency: el.dataset.ccy, amount: +el.dataset.amt, instant: true }); ok('Added to your wallet (demo)'); } catch (e) { toast('Could not add', e.message, true); } },
    wconvert: async () => { try { const r = await call('POST', '/wallet/convert', { from_currency: $('#wx-from').value, to_currency: $('#wx-to').value, amount: +$('#wx-amt').value }); toast('Exchanged', `${money(r.currency, r.amount)} → ${money(r.to_currency, r.to_amount)}`); refresh(true); } catch (e) { toast('Could not exchange', e.message, true); } },
    wfund: async () => { const ps = (await call('GET', '/projects')).filter(p => p.summary !== undefined || true);
      formModal('wfund', 'Pay a project from your wallet', 'The money is exchanged to shillings at the rate shown on your invoice.', [{ k: 'pid', label: 'Project', type: 'select', opts: ps.map(p => [p.id, p.name]), value: ps[0] && ps[0].id }, ...depositFields], 'Pay',
        async v => { const r = await call('POST', '/wallet/fund-project', { project_id: +v.pid, currency: v.ccy, amount: +v.amt }); ok(`${kes(r.net_kes)} is now in escrow`); }); },
    wdec: async el => { try { await call('POST', `/admin/wallet/${el.dataset.id}/${el.dataset.a}`); toast(el.dataset.a === 'confirm' ? 'Wallet credited' : 'Deposit rejected'); refresh(true); } catch (e) { toast('Failed', e.message, true); } },
    cfgpartner: el => formModal('cfgp', 'Partner store settings', 'Commission is our cut of each payout to the store. Use what your signed agreement says.', [{ k: 'slug', label: 'Partner code (a-z, 0-9, -)', value: el.dataset.slug, pattern: '[a-z0-9-]{2,30}' }, { k: 'bps', label: 'Commission (basis points, 100 = 1%)', type: 'number', min: 0, step: '1', value: el.dataset.bps, req: 1 }], 'Save',
      async v => { await call('PATCH', `/admin/vendors/${el.dataset.id}/partner`, { partner_slug: v.slug || null, commission_bps: +v.bps }); ok('Saved'); }),
    viewinv: el => openInvoice(el.dataset.id).catch(e => toast('Could not open', e.message, true)),
    invprint: () => { document.body.classList.add('printing'); window.print(); setTimeout(() => document.body.classList.remove('printing'), 500); },
    invdoc: el => formModal('invdoc', 'Attach a document', 'A receipt, delivery note, the merchant\'s invoice or its KRA eTIMS invoice.', [
      { k: 'kind', label: 'What is it?', type: 'select', opts: [['vendor_invoice', 'Merchant invoice'], ['etims', 'KRA eTIMS invoice'], ['receipt', 'Receipt'], ['delivery_note', 'Delivery note'], ['other', 'Other']], value: 'receipt' },
      { k: 'name', label: 'Name or number', req: 1 }, { html: '<div class="field"><label for="x-file">Upload a file</label><input id="x-file" type="file" accept="image/jpeg,image/png,image/gif,image/webp,application/pdf"></div>' }, { k: 'url', label: 'Or paste a secure link (https)', type: 'url' }], 'Attach',
      async v => { const f = $('#x-file').files[0]; let u = v.url; if (f) u = (await API_upload(f)).url; if (!u) throw new Error('Choose a file or paste a link'); await call('POST', `/invoices/${el.dataset.id}/docs`, { url: u, name: v.name, kind: v.kind }); closeModal(); toast('Attached'); openInvoice(el.dataset.id); }),
  });
  const API_upload = f => api.API.upload(f);

  /* ---- admin: live rates + pricing (added to Treasury) ---- */
  const baseTreasury = PAGES['a-treasury'];
  PAGES['a-treasury'] = async () => {
    const [html, fxs, pr] = await Promise.all([baseTreasury(), call('GET', '/admin/fx'), call('GET', '/admin/pricing')]);
    const p = pr.current, M = { bank: 'Bank transfer', mpesa_paybill: 'M-Pesa paybill', mpesa_stk: 'M-Pesa prompt', card: 'Card', wallet: 'From wallet' };
    const age = fxs.age_hours == null ? 'never fetched' : fxs.age_hours < 1 ? 'under an hour ago' : Math.round(fxs.age_hours) + ' hours ago';
    return html
      + `<h2 style="margin:26px 0 12px">Exchange rates</h2><div class="card"><div class="row between" style="flex-wrap:wrap;gap:8px"><div><span class="chip ${fxs.fresh ? 'ok' : 'bad'}">${esc(fxs.source === 'static' ? 'Placeholder rates' : fxs.source === 'manual' ? 'Set by hand' : 'Live feed')}</span> <span class="muted small">updated ${esc(age)}</span></div>
        <div class="row" style="gap:8px"><button class="btn sm" data-act="fxrefresh">Refresh now</button><button class="btn sm" data-act="fxmanual">Set a rate by hand</button></div></div>
        ${fxs.provider !== 'live' ? '<p class="err" style="margin-top:10px">The live feed is off. Set FX_PROVIDER=live. Until then quotes use placeholder rates.</p>' : ''}
        <div class="row" style="gap:18px;flex-wrap:wrap;margin-top:12px">${Object.entries(fxs.current).map(([c, v]) => `<div><div class="muted small">${esc(c)}</div><b class="num">${num(v, 4)}</b></div>`).join('')}</div>
        <p class="muted small" style="margin-top:10px">KES per unit. Source: Exchange Rate API, daily mid-market rates. A feed older than 72 hours stops exchange quotes instead of using a wrong rate.</p></div>`
      + `<h2 style="margin:26px 0 12px">Pricing</h2><div class="card"><div class="row between" style="flex-wrap:wrap;gap:8px"><b>What senders pay</b><button class="btn sm primary" data-act="editpricing">Edit pricing</button></div>
        <div class="row" style="gap:18px;flex-wrap:wrap;margin:12px 0"><div><div class="muted small">Exchange spread</div><b class="num">${(p.fx_spread_bps / 100).toFixed(2)}%</b></div>${Object.entries(p.method_fee_bps).map(([m, b]) => `<div><div class="muted small">${esc(M[m] || m)} fee</div><b class="num">${(b / 100).toFixed(2)}%</b> <span class="muted small">(${((b + p.fx_spread_bps) / 100).toFixed(2)}% all-in)</span></div>`).join('')}<div><div class="muted small">Store commission</div><b class="num">${(p.partner_commission_bps / 100).toFixed(2)}%</b></div></div>
        <p class="muted small">All-in is the fee plus the exchange spread. The global average cost of sending money is about ${pr.global_average_cost_pct}% (World Bank). Card fees must stay above what the card processor charges us: check your contract. Changes apply to new quotes only.</p></div>`;
  };
  Object.assign(A, {
    fxrefresh: async () => { try { await call('POST', '/admin/fx/refresh'); toast('Rates refreshed'); refresh(true); } catch (e) { toast('Could not refresh', e.message, true); } },
    fxmanual: () => formModal('fxm', 'Set a rate by hand', 'Use only if the feed is down. It must be within 10% of the current rate, and the next refresh replaces it.', [{ k: 'ccy', label: 'Currency', type: 'select', opts: ['USD', 'AED', 'SAR', 'QAR', 'GBP', 'EUR'].map(c => [c, c]), value: 'USD' }, { k: 'rate', label: 'KES per 1 unit', type: 'number', min: 0.0001, step: '0.0001', req: 1 }], 'Save rate',
      async v => { await call('POST', '/admin/fx/manual', { currency: v.ccy, kes_per_unit: +v.rate }); ok('Rate saved'); }),
    editpricing: async () => { const p = (await call('GET', '/admin/pricing')).current, m = p.method_fee_bps;
      formModal('prc', 'Edit pricing', 'Basis points: 100 = 1%. Applies to new quotes. Existing quotes keep their numbers.', [
        { k: 'spread', label: 'Exchange spread', type: 'number', min: 0, max: 500, step: '1', value: p.fx_spread_bps, req: 1 },
        { k: 'bank', label: 'Fee: bank transfer', type: 'number', min: 0, max: 1000, step: '1', value: m.bank, req: 1 }, { k: 'mpesa', label: 'Fee: M-Pesa', type: 'number', min: 0, max: 1000, step: '1', value: m.mpesa_paybill, req: 1 },
        { k: 'card', label: 'Fee: card', type: 'number', min: 0, max: 1000, step: '1', value: m.card, req: 1 }, { k: 'wallet', label: 'Fee: paying from wallet', type: 'number', min: 0, max: 1000, step: '1', value: m.wallet, req: 1 },
        { k: 'comm', label: 'Default store commission', type: 'number', min: 0, max: 2500, step: '1', value: p.partner_commission_bps, req: 1 }], 'Save pricing',
        async v => { await call('PUT', '/admin/pricing', { fx_spread_bps: +v.spread, default_fee_bps: p.default_fee_bps, method_fee_bps: { bank: +v.bank, mpesa_paybill: +v.mpesa, mpesa_stk: +v.mpesa, card: +v.card, wallet: +v.wallet }, partner_commission_bps: +v.comm }); ok('Pricing saved'); }); },
  });

  /* ---- admin: waitlist ---- */
  const csvCell = v => { v = String(v ?? ''); if (/^[=+\-@\t\r]/.test(v)) v = "'" + v; return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; };
  PAGES['a-waitlist'] = async () => {
    const w = await call('GET', '/admin/waitlist');
    window.__wl = w.rows;
    return head('Waitlist', `${w.total} people signed up on the landing page.`) + `<div class="row" style="gap:8px;margin-bottom:12px"><button class="btn sm" data-act="wlcsv">Download CSV</button></div>`
      + table(['Joined', 'Name', 'Email', 'Country', 'Wants to pay for', 'Language'], w.rows.map(x => [ago(x.at), esc(x.name), esc(x.email), esc(x.country), esc(x.interest), esc(x.lang)]), 'Nobody yet. Share the home page.');
  };
  A.wlcsv = () => {
    const rows = [['joined', 'name', 'email', 'country', 'interest', 'language'], ...(window.__wl || []).map(x => [x.at.slice(0, 10), x.name, x.email, x.country, x.interest, x.lang])];
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([rows.map(r => r.map(csvCell).join(',')).join('\n')], { type: 'text/csv' })); a.download = 'waitlist.csv'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };
});
