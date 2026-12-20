/* Landing page motion and widgets: wallet card, rate ticker, use-case tabs, scroll reveals. No dependencies. */
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fmt = (n, d = 0) => n.toLocaleString('en', { maximumFractionDigits: d, minimumFractionDigits: d });
  let R = null;

  /* count a number up to its target */
  const tweens = new WeakMap();
  function count(el, to, d = 0, pre = '') {
    cancelAnimationFrame(tweens.get(el));
    const from = parseFloat(el.dataset.v || '0') || 0;
    el.dataset.v = to;
    if (calm) { el.textContent = pre + fmt(to, d); return; }
    const t0 = performance.now(), dur = 650;
    const tick = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = pre + fmt(from + (to - from) * e, d);
      if (k < 1) tweens.set(el, requestAnimationFrame(tick));
    };
    tweens.set(el, requestAnimationFrame(tick));
  }

  /* example wallet: example balances, converted at the live indicative rate once it loads */
  const BAL = { AED: 7340, USD: 2000, SAR: 7500, GBP: 1580, EUR: 1850 };
  let cur = 'AED';
  const pills = $('#w-ccys');
  function drawPills() {
    const list = Object.keys(BAL).filter((c) => !R || R.rates_to_kes[c]);
    if (!list.includes(cur)) cur = list[0];
    pills.innerHTML = list.map((c) => `<button type="button" role="tab" aria-selected="${c === cur}" data-c="${c}">${c}</button>`).join('');
  }
  function drawWallet() {
    count($('#w-bal'), BAL[cur], 0, cur + ' ');
    const mid = R && R.rates_to_kes[cur];
    count($('#w-kes'), mid ? BAL[cur] * mid : 0, 0, 'KES ');
    if (!mid) $('#w-kes').textContent = 'KES -';
  }
  pills.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-c]'); if (!b) return;
    cur = b.dataset.c; drawPills(); drawWallet(); pills.querySelector('[aria-selected=true]').focus();
  });
  drawPills(); drawWallet();

  /* tilt the wallet toward the pointer */
  const w = $('#wallet');
  if (!calm && matchMedia('(hover: hover)').matches) {
    const host = w.parentElement;
    host.addEventListener('pointermove', (e) => {
      const r = host.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
      w.style.setProperty('--ry', (x * 14 - 4).toFixed(1) + 'deg'); w.style.setProperty('--rx', (3 - y * 12).toFixed(1) + 'deg');
    });
    host.addEventListener('pointerleave', () => { w.style.removeProperty('--ry'); w.style.removeProperty('--rx'); });
  } else { const f = $('.flow'); if (calm && f && f.pauseAnimations) f.pauseAnimations(); }

  /* rate ticker, built from the same public rates as the calculator */
  document.addEventListener('jp:rates', (e) => {
    R = e.detail; drawPills(); drawWallet();
    const items = Object.entries(R.rates_to_kes).filter(([c]) => c !== 'KES').sort()
      .map(([c, v]) => `<span><b>${c}</b>${fmt(v, 2)} KES</span>`).join('');
    $('#tk').innerHTML = items + items;     // twice, so the loop is seamless
    const l = $('#w-live');
    if (R.as_of) { l.hidden = false; l.textContent = new Date(R.as_of).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }); }
  });

  /* use-case tabs */
  const ICON = [
    '<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    '<path d="M4 8h16l-1.5 11h-13zM9 8V6a3 3 0 0 1 6 0v2"/>',
    '<path d="M12 21v-9M12 12C12 7 8 5 4 5c0 4 2 7 8 7zM12 14c0-4 3-6 8-6 0 4-2 6-8 6z"/>',
    '<path d="M2 9l10-5 10 5-10 5zM6 11.5V16c0 1.5 3 3 6 3s6-1.5 6-3v-4.5"/>',
    '<path d="M3 4h2l2.4 10.5a1 1 0 0 0 1 .8h8.7a1 1 0 0 0 1-.8L20 8H6.2"/><circle cx="9" cy="19.5" r="1.4"/><circle cx="17" cy="19.5" r="1.4"/>'];
  const COL = ['#6c3df5', '#ff5a7a', '#06a874', '#e59a00', '#2a9fd6'];
  const tabs = [...document.querySelectorAll('#utabs [role=tab]')], panel = $('#upanel');
  function showUse(i, anim) {
    tabs.forEach((t, k) => t.setAttribute('aria-selected', String(k === i)));
    const src = [...document.querySelectorAll('.u-src span')].slice(i * 3, i * 3 + 3).map((s) => s.textContent);
    $('#u-t').textContent = src[0]; $('#u-d').textContent = src[1]; $('#u-p').textContent = src[2];
    $('#u-gl').innerHTML = `<svg viewBox="0 0 24 24">${ICON[i]}</svg>`;
    panel.style.setProperty('--accent', COL[i]);
    if (anim && !calm) { panel.classList.remove('swap'); void panel.offsetWidth; panel.classList.add('swap'); }
    panel.dataset.i = i;
  }
  tabs.forEach((t, i) => t.addEventListener('click', () => showUse(i, true)));
  $('#utabs').addEventListener('keydown', (e) => {
    const k = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (!k) return;
    const i = (tabs.findIndex((t) => t.getAttribute('aria-selected') === 'true') + k + tabs.length) % tabs.length;
    showUse(i, true); tabs[i].focus();
  });
  showUse(0, false);
  document.addEventListener('jp:lang', () => showUse(+panel.dataset.i || 0, false));

  /* scroll reveals and the "how it works" line drawing itself */
  const targets = document.querySelectorAll('.uses>*,.how>*,.try-in>*,.calc-in>*,.st-in,.trust .cols>div,.faq>*,.join-in>*');
  targets.forEach((n) => n.classList.add('rv'));
  const steps = $('.steps');
  if (!('IntersectionObserver' in window) || calm) { targets.forEach((n) => n.classList.add('in')); steps.style.setProperty('--p', 1); return; }
  const io = new IntersectionObserver((es) => es.forEach((e) => {
    if (!e.isIntersecting) return;
    e.target.classList.add('in'); io.unobserve(e.target);
    if (e.target.contains(steps) || e.target === steps) steps.style.setProperty('--p', 1);
  }), { threshold: .15 });
  targets.forEach((n) => io.observe(n));
})();
