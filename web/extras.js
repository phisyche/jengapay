/* Extra screens: shop (vouchers, goods, school fees), bank proof, release-all, full CRUD, profile.
   Loaded only by the server build; app.js calls window.JP_EXTRA(ui) once it is ready. */
window.JP_EXTRA = function (U) {
  const { st, NAV, PAGES, X, API, $, esc, kes, num, ago, modal, closeModal, mhead, toast, ask, guard, go, goTop, refresh, table, head, empty, ROLE, KIND, showErr } = U;
  const call = API.call;
  const CATS = ['Hardware', 'Building contractor', 'Electrical', 'Plumbing', 'Supermarket', 'Wholesale', 'School', 'Agro-vet', 'Farm labour', 'Irrigation', 'Transport', 'Other'];
  const PAY = [['till', 'Till number'], ['paybill', 'Paybill'], ['phone', 'M-Pesa phone'], ['bank', 'Bank account']];
  const opt = (list, cur) => list.map(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}"${String(v) === String(cur) ? ' selected' : ''}>${esc(l)}</option>`; }).join('');

  /* ---- tiny form helper: fields -> modal, handler gets values ---- */
  const forms = {};
  function formModal(id, title, sub, fields, label, onSubmit, danger) {
    const f = fields.map(x => x.html ? x.html : `<div class="field"><label for="x-${x.k}">${esc(x.label)}</label>${
      x.type === 'select' ? `<select id="x-${x.k}">${opt(x.opts, x.value)}</select>`
        : x.type === 'textarea' ? `<textarea id="x-${x.k}" ${x.req ? 'required' : ''}>${esc(x.value || '')}</textarea>`
          : x.type === 'check' ? `<input id="x-${x.k}" type="checkbox" ${x.value ? 'checked' : ''}>`
            : `<input id="x-${x.k}" type="${x.type || 'text'}" value="${esc(x.value ?? '')}" ${x.req ? 'required' : ''} ${x.min != null ? `min="${x.min}"` : ''} ${x.step ? `step="${x.step}"` : ''} ${x.ph ? `placeholder="${esc(x.ph)}"` : ''} ${x.pattern ? `pattern="${x.pattern}"` : ''}>`}${x.hint ? `<div class="hint">${esc(x.hint)}</div>` : ''}</div>`).join('');
    forms[id] = { fields, onSubmit };
    modal(`${mhead(title, sub)}<form id="${id}"><div class="err" id="${id}-err" hidden></div>${f}<button class="btn ${danger ? 'danger' : 'primary'}" style="width:100%" type="submit">${esc(label)}</button></form>`);
  }
  document.addEventListener('submit', async e => {
    const f = e.target, F = forms[f.id]; if (!F) return;
    const btn = f.querySelector('[type=submit]'); const v = {};
    F.fields.forEach(x => { if (!x.k) return; const el = $('#x-' + x.k); v[x.k] = x.type === 'check' ? el.checked : el.value.trim(); });
    try { await F.onSubmit(v); } catch (err) { showErr(f.id + '-err', err); }
    if (btn) btn.disabled = false;
  });
  const ok = (msg) => { closeModal(); toast(msg); refresh(true); };
  const nz = v => (v === '' ? null : v);

  /* ---- NAV ---- */
  NAV.diaspora.splice(1, 0, ['shop', 'Send &amp; shop']);
  NAV.admin.splice(3, 0, ['a-projects', 'Projects']); NAV.admin.splice(NAV.admin.length - 1, 0, ['a-messages', 'Messages'], ['a-golive', 'Go-live']);
  Object.keys(NAV).forEach(r => NAV[r].push(['me', 'Profile']));

  /* ---- Send & shop ---- */
  const SHOP = {
    voucher: { t: 'Send a gift voucher', d: 'Buy a supermarket voucher for family. The shop confirms the voucher code once it is paid.', cat: 'Supermarket', pill: 'Voucher' },
    goods: { t: 'Buy goods from a wholesaler', d: 'Pay a wholesaler for stock or household goods and have it delivered to your recipient.', cat: 'Wholesale', pill: 'Delivered' },
    school_fees: { t: 'Pay school fees', d: 'Pay the school directly with the student\'s admission number as the account.', cat: 'School', pill: 'Paid to the school' },
  };
  PAGES.shop = async () => `<div class="page-head"><div><h1>Send &amp; shop</h1><p>Buy for someone in Kenya from abroad. You pay here; the shop, wholesaler or school is paid only after proof.</p></div></div>
    <div class="grid g3">${Object.entries(SHOP).map(([k, s]) => `<article class="card"><span class="chip brand">${s.pill}</span><h3 style="margin:10px 0 6px">${s.t}</h3><p class="muted">${s.d}</p><button class="btn primary" data-act="order" data-k="${k}">Start</button></article>`).join('')}</div>
    <p class="muted small" style="margin-top:18px">Merchant names in the demo are placeholders. Live vouchers and school payments need an agreement with each merchant.</p>`;
  async function openOrder(type) {
    const S = SHOP[type], vs = (await API.vendors()).filter(v => v.category === S.cat);
    if (!vs.length) return toast('No merchants available yet', 'An admin must add and verify a ' + S.cat.toLowerCase() + ' merchant.', true);
    const fields = [
      { k: 'vendor', label: S.cat === 'School' ? 'School' : S.cat === 'Wholesale' ? 'Wholesaler' : 'Shop', type: 'select', opts: vs.map(v => [v.id, v.name + (v.county ? ' · ' + v.county : '')]) },
      { k: 'amount', label: 'Amount (KES)', type: 'number', min: 100, step: '1', req: 1 },
      { k: 'rname', label: type === 'school_fees' ? 'Parent or guardian name' : 'Recipient name', req: 1 },
      { k: 'rphone', label: 'Recipient phone', type: 'tel', ph: '0712 345 678' },
    ];
    if (type === 'goods') fields.push({ k: 'items', label: 'What should be delivered?', type: 'textarea', req: 1 }, { k: 'county', label: 'Delivery county' });
    if (type === 'school_fees') fields.push({ k: 'student', label: 'Student name', req: 1 }, { k: 'adm', label: 'Admission number', req: 1, hint: 'Used as the account number when the school is paid.' }, { k: 'term', label: 'Term', ph: 'Term 1 2027' });
    fields.push({ k: 'note', label: 'Note (optional)', type: 'textarea' });
    formModal('orderform', S.t, 'Next you choose how to pay.', fields, 'Continue to payment', async v => {
      const r = await call('POST', '/orders', {
        type, vendor_id: +v.vendor, amount_kes: +v.amount, recipient_name: v.rname, recipient_phone: nz(v.rphone || ''), items: nz(v.items || ''), delivery_county: nz(v.county || ''),
        student_name: nz(v.student || ''), admission_no: nz(v.adm || ''), term: nz(v.term || ''), note: nz(v.note || ''),
      });
      closeModal(); toast('Order created', 'Add funds to send it.'); go('project', r.project_id); setTimeout(() => U.openFund(r.project_id), 400);
    });
  }

  /* ---- bank proof + cancel ---- */
  X.cancel = x => (x.status === 'pending' ? ` <button class="btn sm danger" data-act="fcancel" data-id="${esc(x.id)}">Cancel</button>` : '');
  X.bankProof = (m, r) => {
    const box = document.createElement('form'); box.id = 'proofform'; box.style.marginTop = '14px';
    box.innerHTML = `<div class="err" id="proofform-err" hidden></div><div class="field"><label for="x-pref">Your bank transfer reference</label><input id="x-pref" required minlength="3" placeholder="e.g. FT26349ABC"></div><div class="field"><label for="x-pfile">Upload your transfer slip (optional)</label><input id="x-pfile" type="file" accept="image/jpeg,image/png,image/gif,image/webp,application/pdf"></div><div class="field"><label for="x-purl">Or a secure link to it (optional)</label><input id="x-purl" type="url" placeholder="https://"></div><button class="btn primary" type="submit">I've sent it</button>`;
    m.querySelector('.modal').appendChild(box);
    forms.proofform = { fields: [{ k: 'pref' }, { k: 'purl' }], onSubmit: async v => { const fl = $('#x-pfile').files[0]; if (fl) v.purl = (await API.upload(fl)).url; await call('POST', `/fundings/${r.id}/proof`, { reference: v.pref, proof_url: nz(v.purl) }); ok('Thanks. We will confirm once the money reaches our account.'); } };
  };

  /* ---- project header: release all, edit, delete/archive ---- */
  X.proj = (p, role) => {
    if (role !== 'owner' && role !== 'admin') return '';
    const ready = (p.milestones || []).some(m => m.status === 'VERIFIED' || (m.status === 'SUBMITTED' && !p.require_inspector));
    return `<div class="row" style="margin:14px 0">${ready ? '<button class="btn primary" data-act="releaseall">Release all ready tranches</button>' : ''}<button class="btn" data-act="editproj" data-id="${esc(p.id)}">Edit project</button><button class="btn danger" data-act="delproj" data-id="${esc(p.id)}">Delete</button></div>`;
  };
  X.ms = (m, p, role) => ((role === 'owner' || role === 'admin') && ['PLANNED', 'SUBMITTED'].includes(m.status)
    ? `<button class="btn sm" data-act="editms" data-id="${esc(m.id)}" data-t="${esc(m.title)}" data-a="${m.amount_kes}">Edit</button><button class="btn sm danger" data-act="delms" data-id="${esc(m.id)}">Remove</button>` : '');

  /* ---- admin pages ---- */
  PAGES['a-projects'] = async () => {
    const ps = await call('GET', '/admin/projects');
    return head('Projects', 'Every project on the platform.') + table(['Project', 'Owner', 'Kind', '>Budget', '>Funded', '>Released', 'Status', ''], ps.map(p => [`<a href="#" class="link" data-act="open" data-id="${p.id}"><b>${esc(p.name)}</b></a>`, esc(p.owner), esc(KIND[p.kind] || p.kind), kes(p.budget_kes), kes(p.funded_kes), kes(p.released_kes), `<span class="chip ${p.status === 'active' ? 'ok' : ''}">${esc(p.status)}</span>`,
      `<button class="btn sm" data-act="open" data-id="${p.id}">Open</button> <button class="btn sm" data-act="archproj" data-id="${p.id}" data-s="${p.status === 'active' ? 'archived' : 'active'}">${p.status === 'active' ? 'Archive' : 'Restore'}</button> <button class="btn sm danger" data-act="delproj" data-id="${p.id}">Delete</button>`]), 'No projects');
  };
  PAGES['a-users'] = async () => {
    const us = await API.adminUsers();
    return `<div class="page-head"><div><h1>People</h1><p>Create, edit, suspend and remove accounts.</p></div><button class="btn primary" data-act="newuser">New user</button></div>` +
      table(['Name', 'Email', 'Role', 'Country', 'Identity', 'Status', ''], us.map(u => [`<a href="#" class="link" data-act="uprofile" data-id="${u.id}"><b>${esc(u.name)}</b></a>${u.phone ? `<div class="muted small">${esc(u.phone)}</div>` : ''}`, esc(u.email), ROLE[u.role], esc(u.country || '-'), `<span class="chip ${u.kyc_status === 'verified' ? 'ok' : 'warn'}">${u.kyc_status}</span>`, u.disabled ? '<span class="chip bad">Suspended</span>' : '<span class="chip ok">Active</span>',
        `<button class="btn sm" data-act="edituser" data-id="${u.id}">Edit</button> ${u.kyc_status === 'unverified' ? `<button class="btn sm" data-act="kyc" data-id="${u.id}">Verify ID</button> ` : ''}<button class="btn sm" data-act="togguser" data-id="${u.id}" data-d="${u.disabled ? 0 : 1}">${u.disabled ? 'Enable' : 'Suspend'}</button> <button class="btn sm danger" data-act="deluser" data-id="${u.id}">Delete</button>`]), 'No users');
  };
  PAGES['a-vendors'] = async () => {
    const vs = await API.adminVendors();
    return `<div class="page-head"><div><h1>Vendors</h1><p>Verify payout accounts before anyone can be paid. Add, edit or remove merchants.</p></div><button class="btn primary" data-act="newvendor">New vendor</button></div>` +
      table(['Business', 'Category', 'Payout', 'KRA PIN', 'Status', ''], vs.map(v => [`<a href="#" class="link" data-act="vprofile" data-id="${v.id}"><b>${esc(v.name)}</b></a><div class="muted small">${esc(v.county || '')}</div>`, esc(v.category), `${esc(v.payout_type)} ${esc(v.payout_account)}${v.payout_reference ? `<div class="muted small">ref ${esc(v.payout_reference)}</div>` : ''}`, esc(v.kra_pin || '-'), `<span class="chip ${v.status === 'verified' ? 'ok' : v.status === 'pending' ? 'warn' : 'bad'}">${esc(v.status)}</span>`,
        `<button class="btn sm" data-act="editvendor" data-id="${v.id}">Edit</button> ${v.status !== 'verified' ? `<button class="btn sm primary" data-act="vverify" data-id="${v.id}">Verify</button> ` : ''}${v.status !== 'suspended' ? `<button class="btn sm" data-act="vsuspend" data-id="${v.id}">Suspend</button> ` : ''}<button class="btn sm danger" data-act="delvendor" data-id="${v.id}">Delete</button>`]), 'No vendors');
  };
  const origF = PAGES['a-fundings'];
  PAGES['a-fundings'] = async () => {
    const html = await origF(), fs = await API.adminFundings(), by = Object.fromEntries(fs.map(f => [String(f.id), f]));
    return html.replace(/<button class="btn sm[^"]*" data-act="markrecv" data-id="(\d+)">/g, (m, id) => {
      const f = by[id], pr = f && f.proof_ref ? `<div class="muted small">Sender ref: ${esc(f.proof_ref)}${f.proof_url && /^https:/.test(f.proof_url) ? ` · <a href="${esc(f.proof_url)}" target="_blank" rel="noopener">slip</a>` : ''}</div>` : '';
      return pr + m + '';
    }).replace(/(<button class="btn sm[^"]*" data-act="markrecv" data-id="(\d+)">[^<]*<\/button>)/g, `$1 <button class="btn sm danger" data-act="freject" data-id="$2">Reject</button>`);
  };

  PAGES['a-messages'] = async () => {
    const ms = await call('GET', '/admin/messages');
    return head('Messages', 'Texts queued for senders and family. Numbers are masked. Failed messages can be retried.') + table(['When', 'To', 'Message', 'Status', ''], ms.map(m => [ago(m.at), `${esc(m.user)}<div class="muted small">${esc(m.to)}</div>`, esc(m.body), `<span class="chip ${m.status === 'sent' ? 'ok' : m.status === 'failed' ? 'bad' : 'warn'}" title="${esc(m.error || '')}">${esc(m.status)}</span>`, m.status === 'failed' ? `<button class="btn sm" data-act="msgretry" data-id="${m.id}">Retry</button>` : '']), 'No messages yet. Add a phone number to a profile and make a payment.');
  };
  PAGES['a-golive'] = async () => {
    const r = await call('GET', '/admin/readiness');
    return `<div class="page-head"><div><h1>Go-live checklist</h1><p>What still stands between this deployment and handling real money.</p></div><span class="chip ${r.ready ? 'ok' : 'warn'}">${r.ready ? 'Ready' : r.checks.filter(c => !c.ok).length + ' to fix'}</span></div>` + `<div class="stack">${r.checks.map(c => `<div class="card flat row between"><span><b>${esc(c.name)}</b>${c.fix ? `<div class="muted small">${esc(c.fix)}</div>` : ''}</span><span class="chip ${c.ok ? 'ok' : 'warn'}">${c.ok ? 'Done' : 'To do'}</span></div>`).join('')}</div>`;
  };

  /* ---- profile ---- */
  PAGES.me = async () => {
    const u = await API.session();
    return `<div class="page-head"><div><h1>Your profile</h1><p>${esc(u.email)} · ${ROLE[u.role]}</p></div></div>
    <div class="grid g2"><div class="card"><h3>Details</h3><div class="stack" style="margin-top:10px"><div class="row between"><span class="muted">Name</span><b>${esc(u.name)}</b></div><div class="row between"><span class="muted">Country</span><b>${esc(u.country || '-')}</b></div><div class="row between"><span class="muted">Phone</span><b>${esc(u.phone || '-')}</b></div></div><div class="row" style="margin-top:14px"><button class="btn primary" data-act="editme">Edit details</button></div></div>
    <div class="card"><h3>Security</h3><p class="muted">Use at least 10 characters.</p><div class="row"><button class="btn" data-act="chpw">Change password</button>${u.role === 'admin' ? '' : '<button class="btn danger" data-act="delme">Delete my account</button>'}</div></div></div>`;
  };
  const origDash = PAGES.dashboard;
  PAGES.dashboard = async () => (await origDash()) + `<div class="row" style="margin-top:22px"><button class="btn" data-act="editmybiz">Edit business profile</button></div><p class="muted small">Changing your payout account sends your profile back for verification.</p>`;

  /* ---- actions ---- */
  const vfields = v => [
    { k: 'name', label: 'Business name', value: v.name, req: 1 }, { k: 'cat', label: 'Category', type: 'select', opts: CATS, value: v.category },
    { k: 'county', label: 'County', value: v.county || '' }, { k: 'ptype', label: 'Paid via', type: 'select', opts: PAY, value: v.payout_type || 'till' },
    { k: 'acct', label: 'Till, paybill, phone or account number', value: v.payout_account, req: 1 }, { k: 'ref', label: 'Account reference (paybill)', value: v.payout_reference || '' }, { k: 'kra', label: 'KRA PIN', value: v.kra_pin || '' },
  ];
  const vbody = v => ({ name: v.name, category: v.cat, county: nz(v.county), payout_type: v.ptype, payout_account: v.acct, payout_reference: nz(v.ref), kra_pin: nz(v.kra) });
  let A_extra;
  const A = {
    order: (el) => openOrder(el.dataset.k),
    msgretry: (el) => guard(() => call('POST', `/admin/messages/${el.dataset.id}/retry`), 'Queued again'),
    fcancel: async (el) => { if (await ask('Cancel this payment?', 'Only do this if you have not sent the money. A late payment would be held for review.', 'Cancel payment', true)) guard(() => call('POST', `/fundings/${el.dataset.id}/cancel`), 'Payment cancelled'); },
    freject: (el) => formModal('rejfund', 'Reject this payment', 'The sender is told why.', [{ k: 'why', label: 'Reason', type: 'textarea', req: 1 }], 'Reject', async v => { await call('POST', `/admin/fundings/${el.dataset.id}/reject`, { reason: v.why }); ok('Payment rejected'); }, 1),
    releaseall: async () => {
      if (!await ask('Release all ready tranches?', 'Every milestone that has its proof (and inspector sign-off where required) is paid now. Staged projects pay in order.', 'Release')) return;
      try { const r = await call('POST', `/projects/${st.route.id}/release-ready`); toast(`Released ${r.released.length} tranche(s)`, `${kes(r.released_kes)} sent${r.skipped.length ? `, ${r.skipped.length} skipped: ${r.skipped.map(s => s.reason || s).slice(0, 2).join('; ')}` : ''}`); refresh(true); } catch (e) { toast('Could not release', e.message, true); }
    },
    editproj: async (el) => {
      const p = await API.project(el.dataset.id), s = p.summary;
      formModal('editproj', 'Edit project', '', [{ k: 'name', label: 'Name', value: p.name, req: 1 }, { k: 'desc', label: 'Description', type: 'textarea', value: p.description || '' }, { k: 'county', label: 'County', value: p.county || '' },
        { k: 'budget', label: 'Budget (KES)', type: 'number', value: s.budget_kes, min: 1, step: '1', hint: 'Cannot be lower than what is already planned.' }, { k: 'rcpt', label: 'Require a receipt before each payment', type: 'check', value: p.require_receipt }, { k: 'stg', label: 'Pay in stages (earlier tranches first)', type: 'check', value: p.staged }], 'Save',
        async v => { await call('PATCH', `/projects/${p.id}`, { name: v.name, description: v.desc, county: nz(v.county), budget_kes: +v.budget, require_receipt: v.rcpt, staged: v.stg }); ok('Project updated'); });
    },
    delproj: async (el) => { if (await ask('Delete this project?', 'Only possible while no money has been received. Otherwise archive it.', 'Delete', true)) { try { await call('DELETE', `/projects/${el.dataset.id}`); toast('Project deleted'); if (st.route.name === 'project') goTop(st.user.role === 'admin' ? 'a-projects' : 'projects'); else refresh(true); } catch (e) { toast('Cannot delete', e.message + (/fund|pay/i.test(e.message) ? ' Archive it instead.' : ''), true); } } },
    archproj: (el) => guard(() => call('PATCH', `/projects/${el.dataset.id}`, { status: el.dataset.s }), 'Project updated'),
    editms: (el) => formModal('editms', 'Edit milestone', '', [{ k: 't', label: 'What gets done', value: el.dataset.t, req: 1 }, { k: 'a', label: 'Amount (KES)', type: 'number', value: el.dataset.a, min: 1, step: '1', req: 1 }], 'Save', async v => { await call('PATCH', `/milestones/${el.dataset.id}`, { title: v.t, amount_kes: +v.a }); ok('Milestone updated'); }),
    delms: async (el) => { if (await ask('Remove this milestone?', 'Its planned amount goes back to the unplanned budget.', 'Remove', true)) guard(() => call('DELETE', `/milestones/${el.dataset.id}`), 'Milestone removed'); },
    newuser: () => formModal('newuser', 'New user', '', [{ k: 'name', label: 'Full name', req: 1 }, { k: 'email', label: 'Email', type: 'email', req: 1 }, { k: 'role', label: 'Role', type: 'select', opts: Object.entries(ROLE) }, { k: 'country', label: 'Country (2 letters)', value: 'KE', pattern: '[A-Za-z]{2}' }, { k: 'phone', label: 'Phone' }, { k: 'pw', label: 'Temporary password', type: 'password', req: 1, hint: 'At least 10 characters.' }, { k: 'kyc', label: 'Identity already verified', type: 'check' }], 'Create user',
      async v => { await call('POST', '/admin/users', { name: v.name, email: v.email, role: v.role, country: v.country, phone: nz(v.phone), password: v.pw, kyc_status: v.kyc ? 'verified' : 'unverified' }); ok('User created'); }),
    edituser: async (el) => {
      const u = await call('GET', `/admin/users/${el.dataset.id}`);
      formModal('edituser', 'Edit user', u.email, [{ k: 'name', label: 'Full name', value: u.name, req: 1 }, { k: 'email', label: 'Email', type: 'email', value: u.email, req: 1 }, { k: 'role', label: 'Role', type: 'select', opts: Object.entries(ROLE), value: u.role }, { k: 'country', label: 'Country', value: u.country || '' }, { k: 'phone', label: 'Phone', value: u.phone || '' }, { k: 'pw', label: 'New password (leave blank to keep)', type: 'password' }], 'Save',
        async v => { const b = { name: v.name, email: v.email, role: v.role, country: v.country || undefined, phone: v.phone }; if (v.pw) b.password = v.pw; await call('PATCH', `/admin/users/${u.id}`, b); ok('User updated'); });
    },
    togguser: (el) => guard(() => call('PATCH', `/admin/users/${el.dataset.id}`, { disabled: el.dataset.d === '1' }), el.dataset.d === '1' ? 'Account suspended' : 'Account enabled'),
    deluser: async (el) => { if (await ask('Delete this account?', 'Accounts with projects or payments cannot be deleted; suspend them instead.', 'Delete', true)) { try { await call('DELETE', `/admin/users/${el.dataset.id}`); toast('Account deleted'); refresh(true); } catch (e) { toast('Cannot delete', e.message, true); } } },
    newvendor: () => formModal('newvendor', 'New vendor', 'Admin-created vendors are verified straight away.', vfields({ name: '', category: 'Hardware', payout_account: '' }), 'Create vendor', async v => { await call('POST', '/admin/vendors', { ...vbody(v), status: 'verified' }); ok('Vendor created'); }),
    editvendor: async (el) => {
      const v = (await API.adminVendors()).find(x => String(x.id) === el.dataset.id);
      formModal('editvendor', 'Edit vendor', '', vfields(v), 'Save', async x => { await call('PATCH', `/admin/vendors/${v.id}`, vbody(x)); ok('Vendor updated'); });
    },
    delvendor: async (el) => { if (await ask('Delete this vendor?', 'Vendors with milestones cannot be deleted; suspend them instead.', 'Delete', true)) { try { await call('DELETE', `/admin/vendors/${el.dataset.id}`); toast('Vendor deleted'); refresh(true); } catch (e) { toast('Cannot delete', e.message, true); } } },
    editmybiz: async () => { const v = await call('GET', '/vendors/me'); formModal('editmybiz', 'Edit business profile', 'Changing payout details or KRA PIN needs re-verification.', vfields(v), 'Save', async x => { const r = await call('PATCH', '/vendors/me', vbody(x)); ok(r && r.status === 'pending' ? 'Saved. Waiting for re-verification.' : 'Profile saved'); }); },
    editme: async () => { const u = await API.session(); formModal('editme', 'Edit details', '', [{ k: 'name', label: 'Full name', value: u.name, req: 1 }, { k: 'country', label: 'Country (2 letters)', value: u.country || '', pattern: '[A-Za-z]{2}' }, { k: 'phone', label: 'Phone', value: u.phone || '' }], 'Save', async v => { const r = await call('PATCH', '/me', { name: v.name, country: v.country || undefined, phone: v.phone }); st.user = { ...st.user, name: r.name }; closeModal(); toast('Profile updated'); goTop('me'); }); },
    chpw: () => formModal('chpw', 'Change password', '', [{ k: 'cur', label: 'Current password', type: 'password', req: 1 }, { k: 'nw', label: 'New password', type: 'password', req: 1, hint: 'At least 10 characters.' }], 'Change password', async v => { await call('POST', '/me/password', { current: v.cur, new: v.nw }); ok('Password changed'); }),
    delme: () => formModal('delme', 'Delete my account', 'This cannot be undone. Accounts with projects or payments cannot be deleted.', [{ k: 'x', label: 'Type DELETE to confirm', req: 1 }], 'Delete my account', async v => { if (v.x !== 'DELETE') throw new Error('Type DELETE to confirm'); await call('DELETE', '/me'); closeModal(); API.logout(); location.reload(); }, 1),
  };

  /* ---- charts ---- */
  const fmtv = (v, unit) => unit === 'KES' ? kes(v) : num(v, unit === '%' ? 1 : 0) + (unit === '%' ? '%' : '');
  function chartCard(c) {
    const max = Math.max(...c.values, 0) || 1;
    let body;
    if (!c.values.length) body = '<div class="muted small">No data yet.</div>';
    else if (c.type === 'line') {
      const W = 520, H = 150, P = 6, n = c.values.length, pts = c.values.map((v, i) => [P + (W - 2 * P) * (n === 1 ? 0.5 : i / (n - 1)), H - P - (H - 2 * P) * (v / max)]);
      body = `<svg viewBox="0 0 ${W} ${H + 18}" width="100%" role="img" aria-label="${esc(c.title)}"><polyline fill="none" stroke="var(--brand)" stroke-width="2.5" stroke-linejoin="round" points="${pts.map(p => p.join(',')).join(' ')}"/>${pts.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="3" fill="var(--brand)"><title>${esc(c.labels[i])}: ${esc(fmtv(c.values[i], c.unit))}</title></circle>`).join('')}<text x="${P}" y="${H + 14}" font-size="11" fill="var(--muted)">${esc(c.labels[0])}</text><text x="${W - P}" y="${H + 14}" font-size="11" text-anchor="end" fill="var(--muted)">${esc(c.labels[n - 1])}</text></svg><div class="muted small">Peak ${esc(fmtv(max, c.unit))} · total ${esc(fmtv(c.values.reduce((a, b) => a + b, 0), c.unit))}</div>`;
    } else body = `<div class="stack" style="gap:8px">${c.labels.map((l, i) => `<div><div class="row between small"><span>${esc(String(l).replace(/_/g, ' '))}</span><b class="num">${esc(fmtv(c.values[i], c.unit))}</b></div><div style="height:8px;border-radius:6px;background:var(--surface-2);overflow:hidden"><div style="height:100%;width:${Math.max(2, (c.values[i] / max) * 100)}%;background:var(--brand);border-radius:6px"></div></div></div>`).join('')}</div>`;
    return `<div class="card"><h3 style="margin-bottom:12px">${esc(c.title)}</h3>${body}</div>`;
  }
  const chartsHtml = async () => { const a = await call('GET', '/analytics'); return a.charts.length ? `<div class="grid g2">${a.charts.map(chartCard).join('')}</div>` : empty('Nothing to chart yet', 'Charts appear once you have projects and payments.'); };
  PAGES.insights = async () => head('Insights', st.user.role === 'admin' ? 'How money, vendors and projects are moving across the platform.' : st.user.role === 'vendor' ? 'Your jobs and earnings.' : 'Where your money has gone and how far each project has got.') + await chartsHtml();
  NAV.diaspora.splice(2, 0, ['insights', 'Insights']); NAV.family.push(['insights', 'Insights']); NAV.vendor.push(['insights', 'Insights']); NAV.admin.splice(1, 0, ['insights', 'Insights']);
  const origOv = PAGES.overview;
  PAGES.overview = async () => (await origOv()) + `<h2 style="margin:26px 0 12px">Analytics</h2>` + await chartsHtml();

  /* ---- profiles ---- */
  const row2 = (k, v) => `<div class="row between"><span class="muted">${k}</span><b>${v}</b></div>`;
  async function vendorProfile(id) {
    const v = await call('GET', `/profiles/vendor/${id}`);
    modal(`${mhead(v.name, `${v.category}${v.county ? ' · ' + v.county : ''}`)}<div class="row" style="margin-bottom:12px"><span class="chip ${v.status === 'verified' ? 'ok' : 'warn'}">${v.status === 'verified' ? 'Verified vendor' : esc(v.status)}</span><span class="chip">Paid via ${esc(({ paybill: 'Paybill', till: 'Till', phone: 'M-Pesa phone', bank: 'Bank' })[v.payout_type] || v.payout_type)}</span></div>
    <div class="grid g3" style="margin-bottom:14px"><div class="card flat"><div class="muted small">Jobs completed</div><b class="num">${v.completed_jobs}</b></div><div class="card flat"><div class="muted small">In progress</div><b class="num">${v.active_jobs}</b></div><div class="card flat"><div class="muted small">Paid via JengaPay</div><b class="num">${kes(v.total_paid_kes)}</b></div></div>
    ${v.recent.length ? `<h3 style="margin-bottom:8px">Recent completed work</h3><div class="stack">${v.recent.map(r => row2(esc(r.title), kes(r.amount_kes))).join('')}</div>` : '<p class="muted">No completed jobs yet.</p>'}
    ${v.payout_account ? `<div class="card flat stack" style="margin-top:14px">${row2('Payout account', esc(v.payout_account))}${v.payout_reference ? row2('Reference', esc(v.payout_reference)) : ''}${row2('KRA PIN', esc(v.kra_pin || '-'))}</div>` : ''}
    ${st.user.role === 'admin' ? `<div class="row" style="margin-top:14px"><button class="btn" data-act="editvendor" data-id="${v.id}">Edit</button></div>` : ''}`, true);
  }
  async function userProfile(id) {
    const u = await call('GET', `/profiles/user/${id}`);
    modal(`${mhead(u.name, ROLE[u.role])}<div class="stack">${row2('Country', esc(u.country || '-'))}${row2('Identity', `<span class="chip ${u.kyc_status === 'verified' ? 'ok' : 'warn'}">${esc(u.kyc_status)}</span>`)}${row2('Member since', esc(String(u.joined).slice(0, 10)))}${u.email ? row2('Email', esc(u.email)) : ''}${u.phone ? row2('Phone', esc(u.phone)) : ''}${u.disabled ? row2('Status', '<span class="chip bad">Suspended</span>') : ''}</div>
    ${u.projects ? `<h3 style="margin:16px 0 8px">Projects</h3>${u.projects.length ? `<div class="stack">${u.projects.map(p => `<div class="row between"><a href="#" class="link" data-act="openproj" data-id="${p.id}">${esc(p.name)}</a><span class="chip">${esc(KIND[p.kind] || p.kind)}</span></div>`).join('')}</div>` : '<p class="muted">None.</p>'}` : u.shared_projects && u.shared_projects.length ? `<h3 style="margin:16px 0 8px">Shared projects</h3><div class="stack">${u.shared_projects.map(n => `<div>${esc(n)}</div>`).join('')}</div>` : ''}
    ${st.user.role === 'admin' ? `<div class="row" style="margin-top:14px"><button class="btn" data-act="edituser" data-id="${u.id}">Edit</button></div>` : ''}`, true);
  }

  Object.assign(A_extra = {}, {
    vprofile: el => vendorProfile(el.dataset.id).catch(e => toast('Not available', e.message, true)),
    uprofile: el => userProfile(el.dataset.id).catch(e => toast('Not available', e.message, true)),
    openproj: el => { closeModal(); go('project', el.dataset.id); },
    openfile: async el => { try { const l = await call('GET', `/files/${el.dataset.id}/link`); window.open((window.JP_BASE || '') + l.url, '_blank', 'noopener,noreferrer'); } catch (e) { toast('Cannot open file', e.message, true); } },
    editev: async el => {
      formModal('editev', 'Edit evidence', '', [{ k: 'kind', label: 'Kind', type: 'select', opts: [['photo', 'Photo or video'], ['receipt', 'Receipt'], ['delivery_note', 'Delivery note'], ['voucher', 'Voucher code']], value: el.dataset.kind }, { k: 'note', label: 'Note', type: 'textarea', value: el.dataset.note }], 'Save',
        async v => { await call('PATCH', `/evidence/${el.dataset.id}`, { kind: v.kind, note: v.note }); ok('Evidence updated'); });
    },
    delev: async el => { if (await ask('Remove this evidence?', 'It cannot be removed once the milestone is approved.', 'Remove', true)) { try { await call('DELETE', `/evidence/${el.dataset.id}`); closeModal(); toast('Evidence removed'); refresh(true); } catch (e) { toast('Cannot remove', e.message, true); } } },
  });
  X.ev = (e, m) => (['PLANNED', 'SUBMITTED', 'VERIFIED'].includes(m.status) && e.id ? ` <button class="btn sm" data-act="editev" data-id="${e.id}" data-kind="${esc(e.kind || 'photo')}" data-note="${esc(e.note || '')}">Edit</button> <button class="btn sm danger" data-act="delev" data-id="${e.id}">Remove</button>` : '');

  /* ---- global search (press / or Ctrl+K) ---- */
  const GROUP = { project: 'Projects', milestone: 'Milestones', vendor: 'Vendors', person: 'People', payment: 'Payments', evidence: 'Evidence', stray: 'Unmatched payments' };
  const hl = (text, q) => { const t = esc(text || ''); const ws = q.toLowerCase().split(/[\s,]+/).filter(w => w.length > 1).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')); return ws.length ? t.replace(new RegExp('(' + ws.join('|') + ')', 'ig'), '<mark>$1</mark>') : t; };
  let gsTimer = 0, gsSeq = 0;
  function openSearch() {
    if ($('#gs')) return;
    const d = document.createElement('div'); d.className = 'gs'; d.id = 'gs'; d.setAttribute('role', 'dialog'); d.setAttribute('aria-label', 'Search');
    d.innerHTML = '<div class="gs-box"><input id="gs-q" type="search" placeholder="Search projects, vendors, payments, people, references…" autocomplete="off" maxlength="80" aria-label="Search"><div class="gs-list" id="gs-list" role="listbox"><div class="gs-group">Try a project name, a vendor, “Nyeri”, an M-Pesa receipt, JP12 or an amount like 50,000</div></div><div class="gs-foot"><span><kbd>↑</kbd> <kbd>↓</kbd> move</span><span><kbd>Enter</kbd> open</span><span><kbd>Esc</kbd> close</span></div></div>';
    document.body.appendChild(d); const inp = $('#gs-q'); inp.focus();
    d.addEventListener('mousedown', e => { if (e.target === d) closeSearch(); });
    inp.addEventListener('input', () => { clearTimeout(gsTimer); gsTimer = setTimeout(() => runSearch(inp.value.trim()), 180); });
    inp.addEventListener('keydown', e => {
      const items = [...d.querySelectorAll('.gs-item')]; let i = items.findIndex(x => x.getAttribute('aria-selected') === 'true');
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (!items.length) return; items[i]?.setAttribute('aria-selected', 'false'); i = (i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; items[i].setAttribute('aria-selected', 'true'); items[i].scrollIntoView({ block: 'nearest' }); }
      else if (e.key === 'Enter') { e.preventDefault(); (items[i] || items[0])?.click(); }
    });
  }
  function closeSearch() { const d = $('#gs'); if (d) d.remove(); }
  async function runSearch(q) {
    const list = $('#gs-list'); if (!list) return;
    if (!q) { list.innerHTML = ''; return; }
    const seq = ++gsSeq;
    try {
      const r = await call('GET', '/search?q=' + encodeURIComponent(q));
      if (seq !== gsSeq || !$('#gs-list')) return;
      if (!r.results.length) { list.innerHTML = `<div class="gs-group">No results for “${esc(q)}”</div>`; return; }
      let last = '', n = 0;
      list.innerHTML = r.results.map(x => { const g = x.type !== last ? `<div class="gs-group">${GROUP[x.type] || x.type}</div>` : ''; last = x.type;
        return g + `<button class="gs-item" role="option" aria-selected="${n++ === 0}" data-act="gsgo" data-type="${esc(x.type)}" data-id="${esc(x.id)}" data-pid="${esc(x.project_id ?? '')}"><span><div class="t">${hl(x.title, q)}</div><div class="s">${hl(x.sub, q)}</div></span></button>`; }).join('');
    } catch (e) { if (seq === gsSeq && $('#gs-list')) $('#gs-list').innerHTML = `<div class="gs-group">${esc(e.message || 'Search failed')}</div>`; }
  }
  document.addEventListener('keydown', e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
    if (!st.user) return;
    if ((e.key === 'k' && (e.ctrlKey || e.metaKey)) || (e.key === '/' && !typing)) { e.preventDefault(); openSearch(); }
    else if (e.key === 'Escape' && $('#gs')) closeSearch();
  });
  Object.assign(A_extra, {
    gsearch: () => openSearch(),
    gsgo: el => {
      const { type, id, pid } = el.dataset; closeSearch();
      if (type === 'vendor') return A_extra.vprofile({ dataset: { id } });
      if (type === 'person') return A_extra.uprofile({ dataset: { id } });
      if (type === 'stray') return goTop('a-mpesa');
      if (pid) return go('project', pid);
    },
  });

  /* ---- admin: all M-Pesa transactions ---- */
  const TYPE = { stk: ['STK push', 'info'], paybill: ['Paybill', 'info'], stray: ['Unmatched', 'warn'], payout: ['Payout', 'brand'] };
  let mpf = { kind: '', q: '' };
  NAV.admin.splice(NAV.admin.length - 3, 0, ['a-mpesa', 'M-Pesa']);
  PAGES['a-mpesa'] = async () => {
    const d = await call('GET', `/admin/mpesa/transactions?kind=${encodeURIComponent(mpf.kind)}&q=${encodeURIComponent(mpf.q)}`), t = d.totals;
    const chips = [['', 'All'], ['stk', 'STK push'], ['paybill', 'Paybill'], ['stray', 'Unmatched'], ['payout', 'Payouts']].map(([k, l]) => `<button class="btn sm ${mpf.kind === k ? 'primary' : ''}" data-act="mpkind" data-k="${k}">${l}</button>`).join(' ');
    return `<div class="page-head"><div><h1>M-Pesa transactions</h1><p>Collections, stray payments and payouts in one list. Mode: <b>${esc(t.provider)}</b>${t.simulator ? ' · Daraja simulator on' : ''}.</p></div><div class="row"><button class="btn" data-act="mpc2b">Register C2B URLs</button><button class="btn primary" data-act="mpsim">Simulate paybill payment</button></div></div>
    <div class="grid g3" style="margin-bottom:16px"><div class="card flat"><div class="muted small">Collected</div><b class="num">${kes(t.collected_kes)}</b></div><div class="card flat"><div class="muted small">Paid out to vendors</div><b class="num">${kes(t.paid_out_kes)}</b></div><div class="card flat"><div class="muted small">Waiting</div><b class="num">${t.pending}</b></div></div>
    <div class="row" style="margin-bottom:12px">${chips}<input id="mp-q" type="search" placeholder="Receipt, phone, reference…" value="${esc(mpf.q)}" style="max-width:260px" aria-label="Filter transactions"></div>` +
      table(['When', 'Type', 'Reference', 'Receipt', 'Phone / vendor', '>Amount', 'Status', ''], d.rows.map(x => [ago(x.at), `<span class="chip ${TYPE[x.type][1]}">${TYPE[x.type][0]}</span>`, `<span class="small">${esc(x.ref || '-')}</span>`, esc(x.receipt || '-'), esc(x.vendor || x.phone || '-'), kes(x.amount_kes),
        `<span class="chip ${['succeeded', 'allocated'].includes(x.status) ? 'ok' : ['failed', 'refunded'].includes(x.status) ? 'bad' : 'warn'}" title="${esc(x.note || '')}">${esc(x.status)}</span>`, x.can_recheck ? `<button class="btn sm" data-act="mprecheck" data-id="${x.id}">Check status</button>` : (x.project_id ? `<button class="btn sm" data-act="openproj" data-id="${x.project_id}">Project</button>` : '')]), 'No M-Pesa transactions yet');
  };
  document.addEventListener('input', e => { if (e.target.id === 'mp-q') { clearTimeout(gsTimer); gsTimer = setTimeout(() => { mpf.q = e.target.value.trim(); refresh(true); setTimeout(() => { const i = $('#mp-q'); if (i) { i.focus(); i.setSelectionRange(i.value.length, i.value.length); } }, 250); }, 350); } });
  Object.assign(A_extra, {
    mpkind: el => { mpf.kind = el.dataset.k; refresh(true); },
    mprecheck: async el => { try { const r = await call('POST', `/admin/fundings/${el.dataset.id}/recheck`); toast('Checked with M-Pesa', `Status: ${r.status} (code ${r.provider_code})`); refresh(true); } catch (e) { toast('Could not check', e.message, true); } },
    mpc2b: async () => { try { const r = await call('POST', '/admin/mpesa/register-c2b'); toast('C2B URLs registered', r.ResponseDescription || 'Done'); } catch (e) { toast('Could not register', e.message, true); } },
    mpsim: () => formModal('mpsim', 'Simulate a paybill payment', 'Calls Daraja\'s sandbox "simulate" API: a customer pays the paybill, then validation and confirmation reach our webhooks.', [{ k: 'acct', label: 'Account number (the JP… reference shown to the sender)', req: 1 }, { k: 'amt', label: 'Amount (KES, whole shillings)', type: 'number', min: 1, step: '1', req: 1 }, { k: 'ph', label: 'Customer phone', value: '254708374149', req: 1 }], 'Send payment',
      async v => { const r = await call('POST', '/admin/mpesa/simulate-c2b', { account: v.acct, amount: +v.amt, phone: v.ph }); closeModal(); toast(r.receipt ? 'Payment received: ' + r.receipt : 'Daraja said', r.validation === 'rejected' ? 'Rejected: no pending payment has that account number' : (r.ResponseDescription || r.errorMessage || '')); refresh(true); }),
  });
  /* plugins: other files add screens with `(window.JP_PLUGINS = window.JP_PLUGINS || []).push(api => {...})`; loaded before app.js */
  (window.JP_PLUGINS || []).forEach(fn => { try { fn({ ...U, call, formModal, ok, nz, forms, A: A_extra, chartCard, vendorProfile, userProfile, openSearch }); } catch (e) { console.error('plugin failed', e); } });
  Object.assign(A, A_extra);
  document.addEventListener('click', e => { const el = e.target.closest('[data-act]'); if (!el) return; if (el.tagName === 'A') e.preventDefault(); if (A[el.dataset.act]) A[el.dataset.act](el); });
};
