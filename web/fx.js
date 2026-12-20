/* App polish, no dependencies: show/hide password with a rule meter, card glow, number count-up. */
(() => {
  'use strict';
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const EYE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 3l18 18M10.6 6.1A10 10 0 0 1 12 6c6.4 0 10 6 10 6a17 17 0 0 1-3.2 3.9M6.2 7.6A17 17 0 0 0 2 12s3.6 7 10 7c1.7 0 3.2-.4 4.5-1M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';
  const NEW_PW = /^(x-nw|x-pw)$/;      // fields that set a password; sign-in and "current password" fields get only the eye

  function wrap(inp) {
    if (inp.dataset.pw) return;
    inp.dataset.pw = '1';
    const focused = document.activeElement === inp, pos = focused ? inp.selectionStart : 0;
    const box = document.createElement('span'); box.className = 'pw';
    inp.before(box); box.append(inp);
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'pw-eye'; b.setAttribute('aria-label', 'Show password'); b.setAttribute('aria-pressed', 'false'); b.innerHTML = EYE;
    b.addEventListener('click', () => {
      const show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      b.setAttribute('aria-pressed', String(show)); b.setAttribute('aria-label', show ? 'Hide password' : 'Show password'); b.innerHTML = show ? EYE_OFF : EYE;
      inp.focus();
    });
    box.append(b);
    const isNew = NEW_PW.test(inp.id) || (inp.id === 'a-pw' && inp.getAttribute('autocomplete') === 'new-password');
    if (isNew) {
      inp.setAttribute('minlength', '10'); inp.setAttribute('maxlength', '128');
      const m = document.createElement('div'); m.className = 'pw-meter'; m.setAttribute('aria-live', 'polite');
      m.innerHTML = '<i><b></b></i><span></span>';
      box.after(m);
      const upd = () => {
        const n = inp.value.length, ok = n >= 10;
        m.dataset.ok = ok ? '1' : '0';
        m.querySelector('b').style.width = Math.min(100, n * 10) + '%';
        m.querySelector('span').textContent = n === 0 ? '10+ characters' : ok ? 'Long enough' : `${10 - n} more to go`;
      };
      inp.addEventListener('input', upd); upd();
    }
    if (focused) { inp.focus(); try { inp.setSelectionRange(pos, pos); } catch (e) { /* ignore */ } }
  }

  /* soft glow that follows the pointer over cards */
  if (matchMedia('(hover: hover)').matches) {
    document.addEventListener('pointermove', (e) => {
      const c = e.target.closest && e.target.closest('.card'); if (!c) return;
      const r = c.getBoundingClientRect(); c.style.setProperty('--mx', (e.clientX - r.left) + 'px'); c.style.setProperty('--my', (e.clientY - r.top) + 'px');
    }, { passive: true });
  }

  /* count big numbers up once when they appear */
  const NUM = /^([^\d-]*)(-?[\d,]+(?:\.\d+)?)(.*)$/;
  function countUp(el) {
    if (calm || el.dataset.cu) return;
    el.dataset.cu = '1';
    const m = NUM.exec(el.textContent.trim()); if (!m || el.children.length) return;
    const to = parseFloat(m[2].replace(/,/g, '')), dec = (m[2].split('.')[1] || '').length;
    if (!isFinite(to) || Math.abs(to) < 10) return;
    const t0 = performance.now(), dur = 600, f = (v) => v.toLocaleString('en', { minimumFractionDigits: dec, maximumFractionDigits: dec });
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = m[1] + f(to * e) + m[3];
      if (k < 1) requestAnimationFrame(tick); else el.textContent = m[1] + m[2] + m[3];
    };
    requestAnimationFrame(tick);
  }

  function scan(root) {
    if (!root.querySelectorAll) return;
    root.querySelectorAll('input[type=password]:not([data-pw])').forEach(wrap);
    root.querySelectorAll('.kv .v').forEach(countUp);
  }
  new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => { if (n.nodeType === 1) scan(n); }))).observe(document.body, { childList: true, subtree: true });
  scan(document);
})();
