/* Identity verification (KYC): sender card + wizard on the Profile page, banner on Your projects, admin review queue. */
(window.JP_PLUGINS = window.JP_PLUGINS || []).push(api => {
  const { st, NAV, PAGES, API, A, esc, ago, toast, call, formModal, ok, closeModal, head, empty, $ } = api;
  const DOC = [['national_id', 'National ID card'], ['passport', 'Passport'], ['alien_id', 'Alien ID (foreigner in Kenya)']];
  const DOCN = Object.fromEntries(DOC);
  const CHIP = { verified: ['ok', 'Verified'], pending: ['info', 'Under review'], unverified: ['warn', 'Not verified'] };
  const chip = s => { const [c, t] = CHIP[s] || ['warn', s]; return `<span class="chip ${c}">${t}</span>`; };
  let mine = null;
  const loadMine = async () => { try { mine = await call('GET', '/kyc/me'); } catch (e) { mine = null; } return mine; };

  /* ---- sender: profile card ---- */
  const origMe = PAGES.me;
  PAGES.me = async () => {
    const base = await origMe();
    if (st.user.role !== 'diaspora') return base;
    const m = await loadMine(); if (!m) return base;
    const rej = m.kyc_status === 'unverified' && m.status === 'rejected';
    const body = m.kyc_status === 'verified' ? '<p class="muted">Your identity is verified. Your higher sending limits are active.</p>'
      : m.kyc_status === 'pending' ? `<p class="muted">We received your photos${m.submission ? ' ' + esc(ago(m.submission.created_at)) : ''} and a person is checking them. You will get a notification when it is done.</p>`
        : `${rej ? `<div class="err" style="margin-bottom:10px"><b>Not approved:</b> ${esc(m.reason || 'Please send clearer photos.')}</div>` : ''}<p class="muted">Verify your identity to send larger amounts. It takes about two minutes.</p><div class="row" style="margin-top:10px"><button class="btn primary" data-act="kycstart">${rej ? 'Submit new photos' : 'Verify your identity'}</button></div>`;
    const card = `<div class="card" id="kyc-card" style="margin-top:16px"><div class="row between"><h3>Verify your identity</h3>${chip(m.kyc_status)}</div><div style="margin-top:8px">${body}</div></div>`;
    return base + card;
  };

  /* ---- sender: banner on projects page ---- */
  const origProjects = PAGES.projects;
  PAGES.projects = async () => {
    const html = await origProjects();
    if (st.user.role !== 'diaspora') return html;
    const m = await loadMine();
    if (!m || m.kyc_status !== 'unverified') return html;
    const note = m.status === 'rejected' ? 'Your last identity check was not approved.' : 'Verify your identity to raise your sending limit.';
    return `<div class="card flat row between" style="margin-bottom:14px;padding:10px 14px"><span class="small">${esc(note)}</span><button class="btn sm" data-act="kycstart">Verify now</button></div>` + html;
  };

  const fileHtml = (k, label, hint, accept) => ({ html: `<div class="field"><label for="x-${k}">${label}</label><input id="x-${k}" type="file" accept="${accept}"><div class="hint">${hint}</div></div>` });
  const wizard = () => formModal('kycform', 'Verify your identity',
    'Higher limits need a quick identity check. We keep only the photos you upload here. We do not record your ID number or date of birth. Only JengaPay reviewers can see them, and the files cannot be deleted while the check is pending or approved.',
    [{ k: 'doc', label: 'Document type', type: 'select', opts: DOC },
      fileHtml('kfront', 'Front of the document', 'Clear photo or PDF, up to 5 MB.', 'image/*,application/pdf'),
      fileHtml('kback', 'Back of the document (optional)', 'Skip for a passport.', 'image/*,application/pdf'),
      fileHtml('ksel', 'Selfie', 'A photo of your face (not a PDF).', 'image/*')],
    'Send for review', async v => {
      const f = $('#x-kfront').files[0], b = $('#x-kback').files[0], s = $('#x-ksel').files[0];
      if (!f || !s) throw new Error('Add the front of your document and a selfie');
      if (!/^image\//.test(s.type)) throw new Error('The selfie must be a photo, not a PDF');
      const fu = await API.upload(f), bu = b ? await API.upload(b) : null, su = await API.upload(s);
      await call('POST', '/kyc', { doc_type: v.doc, front_upload_id: fu.id, back_upload_id: bu ? bu.id : null, selfie_upload_id: su.id });
      ok('Sent for review. We will notify you.');
    });

  /* ---- admin: review queue ---- */
  NAV.admin.splice(3, 0, ['a-kyc', 'Identity']);
  PAGES['a-kyc'] = async () => {
    const rows = await call('GET', '/admin/kyc?status=pending');
    const btn = (id, l) => id ? `<button class="btn sm" data-act="openfile" data-id="${id}">${l}</button>` : '';
    const list = rows.length ? `<div class="stack">${rows.map(s => `<div class="card flat" data-kyc="${s.id}"><div class="row between"><div><b>${esc(s.name)}</b> <span class="muted small">${esc(s.email)} · ${esc(s.country || '-')}</span><div class="muted small">${esc(DOCN[s.doc_type] || s.doc_type)} · sent ${esc(ago(s.created_at))}</div></div>
      <div class="row">${btn(s.front_upload_id, 'Front')}${btn(s.back_upload_id, 'Back')}${btn(s.selfie_upload_id, 'Selfie')}<button class="btn sm primary" data-act="kycok" data-id="${s.id}">Approve</button><button class="btn sm danger" data-act="kycno" data-id="${s.id}" data-name="${esc(s.name)}">Reject</button></div></div></div>`).join('')}</div>`
      : empty('Nothing to review', '<p>New identity checks appear here.</p>');
    return head('Identity checks', 'Open each photo, compare the selfie with the document, then approve or reject with a reason.') + list;
  };

  Object.assign(A, {
    kycstart: wizard,
    kycok: async el => { try { await call('POST', `/admin/kyc/${el.dataset.id}/approve`); ok('Identity approved'); } catch (e) { toast('Could not approve', e.message, true); } },
    kycno: el => formModal('kycreject', 'Reject identity check', `Tell ${el.dataset.name} what to fix. They will see this reason.`,
      [{ k: 'reason', label: 'Reason (5 to 200 characters)', type: 'textarea', req: 1 }], 'Reject', async v => {
        if (v.reason.length < 5 || v.reason.length > 200) throw new Error('Reason must be 5 to 200 characters');
        await call('POST', `/admin/kyc/${el.dataset.id}/reject`, { reason: v.reason }); ok('Rejected');
      }, true),
  });
});
