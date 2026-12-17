/* Two-factor authentication UI: login code step (window.JP_MFA), Profile security section, admin Unlock.
   Loaded before extras.js/app.js; registers through JP_PLUGINS. */
(function () {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (s, r) => (r || document).querySelector(s);

  /* ---- login: second step (app.js calls begin/submit) ---- */
  window.JP_MFA = {
    begin(token, form) {
      form.dataset.mode = 'mfa'; form.dataset.token = token;
      form.innerHTML = `<div class="err" id="autherr" hidden></div>
        <p class="muted small" style="margin:0 0 12px" id="mfa-intro">Open your authenticator app and enter the 6-digit code for JengaPay.</p>
        <div class="field"><label for="a-code" id="mfa-label">Authentication code</label><input id="a-code" required autocomplete="one-time-code" inputmode="numeric" maxlength="32" autofocus placeholder="123 456"></div>
        <button class="btn primary" style="width:100%" type="submit">Verify and sign in</button>
        <div class="row between" style="margin-top:12px"><button type="button" class="btn sm ghost" id="mfa-rec">Use a recovery code</button><button type="button" class="btn sm ghost" id="mfa-back">Back</button></div>`;
      let rec = false;
      $('#mfa-rec', form).addEventListener('click', e => {
        rec = !rec; const i = $('#a-code', form);
        i.value = ''; i.inputMode = rec ? 'text' : 'numeric'; i.placeholder = rec ? 'abcde-12345' : '123 456'; i.focus();
        $('#mfa-label', form).textContent = rec ? 'Recovery code' : 'Authentication code';
        $('#mfa-intro', form).textContent = rec ? 'Enter one of the recovery codes you saved when you turned on two-factor. Each code works once.' : 'Open your authenticator app and enter the 6-digit code for JengaPay.';
        e.target.textContent = rec ? 'Use my authenticator app' : 'Use a recovery code';
      });
      $('#mfa-back', form).addEventListener('click', () => { const t = $('[data-act="authtab"][data-m="login"]'); if (t) t.click(); });
      setTimeout(() => { const i = $('#a-code', form); if (i) i.focus(); }, 0);
    },
    submit: form => window.JP_API.login2fa(form.dataset.token, $('#a-code', form).value.trim()),
  };

  (window.JP_PLUGINS = window.JP_PLUGINS || []).push(api => {
    const { PAGES, A, call, formModal, modal, closeModal, mhead, toast, refresh } = api;
    const group4 = s => String(s).replace(/\s+/g, '').replace(/(.{4})/g, '$1 ').trim();
    const copy = async text => {
      try { await navigator.clipboard.writeText(text); return true; } catch (e) {}
      const t = document.createElement('textarea'); t.value = text; t.style.position = 'fixed'; t.style.opacity = '0'; document.body.appendChild(t); t.select();
      let ok = false; try { ok = document.execCommand('copy'); } catch (e) {} t.remove(); return ok;
    };

    /* ---- profile: security section ---- */
    const origMe = PAGES.me;
    PAGES.me = async () => {
      const html = await origMe(); let s = { enabled: false, recovery_left: 0 };
      try { s = await call('GET', '/me/2fa'); } catch (e) { return html; }
      const sec = `<div id="tf-sec" style="margin-top:18px;padding-top:16px;border-top:1px solid var(--border, rgba(127,127,127,.25))">
        <div class="row between" style="gap:10px"><h3 style="margin:0">Two-factor authentication</h3><span class="chip ${s.enabled ? 'ok' : 'warn'}">${s.enabled ? 'On' : 'Off'}</span></div>
        <p class="muted small" style="margin:8px 0 12px">${s.enabled ? `A code from your authenticator app is needed every time you sign in. Recovery codes left: <b>${s.recovery_left}</b>${s.recovery_left <= 2 ? ' (running low: turn 2FA off and on again to get a new set)' : ''}.` : 'Add a second step at sign-in. Works with any authenticator app such as Google Authenticator, Authy or 1Password.'}</p>
        <button class="btn ${s.enabled ? 'danger' : 'primary'}" data-act="${s.enabled ? 'tfoff' : 'tfon'}">${s.enabled ? 'Turn off two-factor' : 'Turn on two-factor'}</button></div>`;
      return html.replace(/<\/div><\/div>$/, sec + '</div></div>');
    };

    function recoveryModal(codes) {
      const text = 'JengaPay recovery codes\nEach code works once. Keep them somewhere safe.\n\n' + codes.join('\n') + '\n';
      modal(`${mhead('Save your recovery codes', 'Shown only once')}<p class="muted small" style="margin-top:0">If you lose your phone, each of these codes signs you in once. Store them somewhere safe, not on the same phone.</p>
        <div id="tf-codes" class="card flat" style="display:grid;grid-template-columns:1fr 1fr;gap:8px 16px;font-family:ui-monospace,Menlo,Consolas,monospace;font-size:.95rem;margin:12px 0">${codes.map(c => `<span>${esc(c)}</span>`).join('')}</div>
        <div class="row" style="gap:8px;flex-wrap:wrap"><button class="btn" data-act="tfcopy" data-t="${esc(text)}">Copy codes</button><button class="btn" data-act="tfdl" data-t="${esc(text)}">Download as text</button><button class="btn primary" data-act="tfdone" style="margin-left:auto">I have saved them</button></div>`);
    }

    Object.assign(A, {
      tfon: async () => {
        let s; try { s = await call('POST', '/me/2fa/setup'); } catch (e) { return toast('Could not start setup', e.message, true); }
        formModal('tfenable', 'Turn on two-factor', 'Step 1: add JengaPay to your authenticator app. Step 2: enter the code it shows.', [
          { html: `<div class="field"><label>Setup key</label><div class="card flat" style="font-family:ui-monospace,Menlo,Consolas,monospace;font-size:1.05rem;letter-spacing:.04em;word-break:break-all" id="tf-key">${esc(group4(s.secret))}</div>
            <div class="hint">In your app choose "Enter a setup key" (time-based), account <b>JengaPay</b>. Or copy the link below, which some apps can open.</div>
            <div class="row" style="gap:8px;margin-top:8px"><input id="tf-uri" readonly value="${esc(s.otpauth_uri)}" aria-label="otpauth link" style="min-width:0;flex:1"><button type="button" class="btn sm" data-act="tfcopy" data-t="${esc(s.otpauth_uri)}">Copy link</button><button type="button" class="btn sm" data-act="tfcopy" data-t="${esc(s.secret)}">Copy key</button></div></div>` },
          { k: 'code', label: '6-digit code from your app', req: 1, ph: '123456', pattern: '[0-9 ]{6,7}' },
        ], 'Turn on', async v => {
          const r = await call('POST', '/me/2fa/enable', { code: v.code }); recoveryModal(r.recovery_codes);
        });
        const i = $('#x-code'); if (i) { i.setAttribute('inputmode', 'numeric'); i.setAttribute('autocomplete', 'one-time-code'); i.focus(); }
      },
      tfoff: () => formModal('tfdisable', 'Turn off two-factor', 'Enter your password and a current code (or a recovery code).', [
        { k: 'pw', label: 'Password', type: 'password', req: 1 }, { k: 'code', label: 'Authentication or recovery code', req: 1 },
      ], 'Turn off', async v => { await call('POST', '/me/2fa/disable', { password: v.pw, code: v.code }); closeModal(); toast('Two-factor turned off'); refresh(true); }, 1),
      tfcopy: async el => { toast((await copy(el.dataset.t)) ? 'Copied' : 'Could not copy', '', false); },
      tfdl: el => {
        const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([el.dataset.t], { type: 'text/plain' })); a.download = 'jengapay-recovery-codes.txt';
        document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      },
      tfdone: () => { closeModal(); toast('Two-factor is on'); refresh(true); },
      tfunlock: async el => { try { await call('POST', `/admin/users/${el.dataset.id}/unlock`); toast('Account unlocked'); refresh(true); } catch (e) { toast('Could not unlock', e.message, true); } },
    });

    /* ---- admin People: Locked chip + Unlock ---- */
    const origUsers = PAGES['a-users'];
    if (origUsers) PAGES['a-users'] = async () => {
      const html = await origUsers(); let us = [];
      try { us = await call('GET', '/admin/users'); } catch (e) { return html; }
      return us.filter(u => u.locked).reduce((h, u) => h
        .replace(new RegExp(`(data-act="uprofile" data-id="${u.id}"><b>[^<]*</b></a>)`), '$1 <span class="chip bad">Locked</span>')
        .replace(`<button class="btn sm" data-act="edituser" data-id="${u.id}">`, `<button class="btn sm primary" data-act="tfunlock" data-id="${u.id}">Unlock</button> <button class="btn sm" data-act="edituser" data-id="${u.id}">`), html);
    };
  });
})();
