/* Landing page: language toggle, example project sheet, fee calculator, waitlist. No dependencies. */
(() => {
  'use strict';
  const $ = (s, r = document) => r.querySelector(s);
  const SW = {
    banner: 'Bado hatujazindua. Onyesho linatumia pesa za mchezo, na hakuna pesa halisi zinazohamishwa hapa.',
    nav_how: 'Jinsi inavyofanya kazi', nav_price: 'Gharama', nav_faq: 'Maswali', signin: 'Ingia',
    h1: 'Pesa zinazorudi nyumbani na kukamilisha kazi.',
    lede: 'Weka, badilisha na lipa kwa sarafu mbalimbali kwa ajili ya nyumba, biashara, mashamba, ada za shule na ununuzi wa familia nchini Kenya. Kila shilingi inasubiri kazi ionekane.',
    cta_join: 'Jiunge na orodha ya kusubiri', cta_demo: 'Jaribu onyesho',
    ex_title: 'Mfano wa mradi', ex_sub: 'Ujenzi wa nyumba kwa hatua 4', held: 'Zilizoshikiliwa', rel: 'Zilizotolewa',
    uses_h: 'Lipia chochote unachokuza nyumbani',
    p1: 'Hifadhi kwa kila mradi', p2: 'Ankara kwa kila malipo', p3: 'Ushahidi kabla ya kutoa',
    wl_ex: 'Mkoba wa mfano', wl_bal: 'Salio', wl_kes: 'Thamani ya takriban', wr1: 'Ujenzi wa nyumba, hatua 2', wr1s: 'imeshikiliwa', wr2: 'Ada ya shule, muhula 1', wr2s: 'imelipwa', wr3: 'Ununuzi wa familia', wr3s: 'vocha',
    t1: 'Nyumba', t2: 'Biashara', t3: 'Mashamba', t4: 'Shule', t5: 'Ununuzi wa familia',
    pr1: 'Ushahidi: picha za eneo, risiti, hati za uwasilishaji', pr2: 'Ushahidi: ankara za wasambazaji na hati za uwasilishaji', pr3: 'Ushahidi: risiti za pembejeo na picha za shamba', pr4: 'Ushahidi: taarifa ya ada ya shule', pr5: 'Ushahidi: rekodi ya duka na risiti ya kaunta',
    sh_h: 'Jaribu kutoa malipo', sh_p: 'Bonyeza kupitia mradi wa hatua. Pesa zinasonga tu ushahidi ukifika na wewe ukikubali.',
    u1: 'Nyumba na ujenzi', u1d: 'Mlipe fundi hatua kwa hatua, kwa picha na risiti.',
    u2: 'Kuanzisha biashara', u2d: 'Bidhaa, vifaa na ukarabati, vinalipwa kila kimoja kinapowasilishwa.',
    u3: 'Kilimo', u3d: 'Mbegu, mbolea na vibarua kwa awamu, kulingana na kila hatua ya msimu.',
    u4: 'Ada za shule', u4d: 'Hulipwa shuleni kwa nambari ya usajili ya mwanafunzi.',
    u5: 'Ununuzi wa familia', u5d: 'Vocha ya duka kuu ambayo familia yako hutumia kwenye kaunta.',
    how_h: 'Kutoka mkoba wako hadi mikononi mwao, kwa hatua nne',
    s1: 'Unafadhili mradi', s1d: 'Lipa kwa dirhamu, riyali, dola, pauni au shilingi.',
    s2: 'Tunashikilia pesa kwa usalama', s2d: 'Hakuna anayeweza kuzitumia bado, hata sisi.',
    s3: 'Kenya inaonyesha ushahidi', s3d: 'Picha, risiti, hati za uwasilishaji, au rekodi ya duka lenyewe.',
    s4: 'Unatoa malipo', s4d: 'Muuzaji analipwa kwa M-Pesa au benki, nawe unapata ankara.',
    calc_h: 'Angalia familia yako inapokea nini',
    calc_p: 'Namba zile zile tunazotumia unapolipa. Hakuna gharama zilizofichwa: sehemu yetu ni ada na kiasi kidogo chini ya kiwango cha soko.',
    c_send: 'Unatuma', c_pay: 'Lipa kwa', c_bank: 'Uhamisho wa benki', c_card: 'Kadi', c_recv: 'Familia yako inapokea',
    c_mid: 'Kiwango cha soko', c_our: 'Kiwango chetu', c_fee: 'Ada', c_tot: 'Gharama jumla',
    c_note: 'Makadirio tu. Bei kamili inaonyeshwa kabla ya kulipa.',
    st_h: 'Ununuzi wa familia, na risiti',
    st_p: 'Tuma vocha ya duka kuu. Familia yako inanunua, duka linaturipoti kila ununuzi, na familia inapakia risiti. Tunalipa duka tu rekodi zote zikilingana.',
    st_n: 'Hii inafanya kazi kwenye onyesho na maduka ya mfano. Hakuna duka lililosaini nasi bado.',
    tr_h: 'Kinachoweka pesa zako salama',
    tr1: 'Akaunti ya hifadhi tofauti kwa kila mradi.', tr2: 'Ushahidi kabla ya malipo, nawe unaamua wakati wa kutoa.',
    tr3: 'Ankara kwa kila malipo, na nyaraka zimeambatishwa.', tr4: 'Kuingia kwa hatua mbili na uthibitisho wa kitambulisho.',
    ho_h: 'Ambayo bado hayajakamilika',
    ho1: 'Hatujapata leseni bado. Majaribio halisi yatapitia mshirika mwenye leseni, nasi tutakutajia ni nani.',
    ho2: 'Hakuna pesa halisi zinazohamishwa leo.', ho3: 'Viwango vya kubadilisha fedha na ada ni mifano hadi tutakapozindua.',
    faq_h: 'Maswali',
    q1: 'JengaPay ina leseni?', a1: 'Bado. Leo ni onyesho linalofanya kazi kwa pesa za mchezo. Kabla pesa halisi hazijahamishwa tutafanya kazi kupitia mshirika mwenye leseni.',
    q2: 'Nani anaweza kuona mradi wangu?', a2: 'Wewe, watu unaowaalika (kama mwanafamilia anayepakia risiti), wauzaji unaowalipa, na wasimamizi wetu kwa msaada na ukaguzi wa ulaghai.',
    q3: 'Je, mkandarasi asipokamilisha kazi?', a3: 'Pesa za hatua usiyoidhinisha hazilipwi. Unaweza kukataa ushahidi na kuomba zaidi.',
    q4: 'Sarafu na njia gani za kulipa?', a4: 'Dirhamu, riyali, dola na shilingi kwenye onyesho, kwa uhamisho wa benki au kadi. Walio Kenya wanaweza kulipa kwa M-Pesa. Kadi ni za majaribio kwa sasa.',
    q5: 'Gharama ni kiasi gani?', a5: 'Ada ndogo pamoja na kiasi kidogo chini ya kiwango cha soko cha kubadilisha fedha. Vyote vinaonyeshwa kabla ya kulipa; kikokotoo hapo juu kinatumia namba za sasa.',
    q6: 'Data yangu inafanywa nini?', a6: 'Tunahifadhi tunachohitaji kuendesha malipo na kuthibitisha utambulisho. Notisi ya faragha iliyo hapa chini ni rasimu, na wakili ataipitia kabla ya uzinduzi.',
    w_h: 'Pata ufikiaji wa mapema', w_p: 'Tuambie unaishi wapi na unataka kulipia nini. Tunaandika mara moja, pilot itakapofunguliwa.',
    w_name: 'Jina lako', w_email: 'Barua pepe', w_ctry: 'Unaishi wapi?', w_int: 'Unataka kulipia nini?', w_oth: 'Kitu kingine',
    w_c: 'Kwa kujiunga unakubali', w_pn: 'notisi ya faragha (rasimu)', foot: 'Imejengwa Thika, Kenya.', priv: 'Faragha (rasimu)', terms: 'Masharti (rasimu)'
  };
  const MSG = {
    en: { ok: "You're on the list. We'll write when the pilot opens.", bad: 'Check your name and email, then try again.', limit: 'Too many sign-ups from this network. Try again later.', net: 'Could not reach the server. Try again.', wait: 'Waiting for proof', proof: 'Proof in. Your call', done: 'Released', b1: 'Family uploads photos and receipts', b2: 'You approve and release', b3: 'Start the example again', avg: 'Global average: about 6.4% (World Bank)', cost: 'Our cost', unavail: 'Rates are unavailable right now.', ann: (n) => `Stage ${n} released.` },
    sw: { ok: 'Umeorodheshwa. Tutakuandikia pilot itakapofunguliwa.', bad: 'Angalia jina na barua pepe, kisha jaribu tena.', limit: 'Wengi wamejiunga kutoka mtandao huu. Jaribu tena baadaye.', net: 'Imeshindwa kufikia seva. Jaribu tena.', wait: 'Inasubiri ushahidi', proof: 'Ushahidi umefika. Uamuzi wako', done: 'Imetolewa', b1: 'Familia inapakia picha na risiti', b2: 'Unaidhinisha na kutoa malipo', b3: 'Anza mfano upya', avg: 'Wastani wa dunia: takriban 6.4% (Benki ya Dunia)', cost: 'Gharama yetu', unavail: 'Viwango havipatikani kwa sasa.', ann: (n) => `Hatua ya ${n} imetolewa.` }
  };
  let lang = 'en';
  const nodes = [...document.querySelectorAll('[data-i]')];
  nodes.forEach((n) => { n.dataset.en = n.textContent; });
  const T = () => MSG[lang];

  function setLang(l, save) {
    lang = l;
    document.documentElement.lang = l;
    nodes.forEach((n) => { n.textContent = l === 'sw' && SW[n.dataset.i] ? SW[n.dataset.i] : n.dataset.en; });
    document.querySelectorAll('[data-lang]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === l)));
    renderSheet(); renderCalc(); document.dispatchEvent(new CustomEvent('jp:lang'));
    if (save) { try { localStorage.setItem('jp_lang', l); } catch (e) { /* private mode: fine */ } }
  }
  document.querySelectorAll('[data-lang]').forEach((b) => b.addEventListener('click', () => setLang(b.dataset.lang, true)));

  /* ---- the example project sheet ---- */
  const STAGES = [
    { en: 'Foundation', sw: 'Msingi', amt: 800000 }, { en: 'Walls to lintel', sw: 'Kuta hadi lenta', amt: 1200000 },
    { en: 'Roof', sw: 'Paa', amt: 1400000 }, { en: 'Finishing', sw: 'Umaliziaji', amt: 800000 }
  ];
  let released = 1, proofIn = false, fresh = -1;   // stage 1 is already paid when the page loads
  const kes = (n) => 'KES ' + Math.round(n).toLocaleString('en-KE');
  function renderSheet() {
    const total = STAGES.reduce((a, s) => a + s.amt, 0), paid = STAGES.slice(0, released).reduce((a, s) => a + s.amt, 0);
    $('#stages').innerHTML = STAGES.map((s, i) => {
      const st = i < released ? 'done' : i === released ? (proofIn ? 'proof' : 'wait') : 'wait';
      const label = st === 'done' ? '' : st === 'proof' ? T().proof : (i === released ? T().wait : '');
      return `<li data-s="${st}"><span class="nm">${s[lang]}</span><span class="am">${kes(s.amt)}</span>` +
        (st === 'done' ? `<span class="stamp${i === fresh ? ' new' : ''}">${T().done}</span>` : `<span class="stt">${label}</span>`) + '</li>';
    }).join('');
    $('#t-held').textContent = kes(total - paid); $('#t-rel').textContent = kes(paid);
    $('#meter').style.width = (100 * paid / total) + '%';
    $('#step').textContent = released >= STAGES.length ? T().b3 : proofIn ? T().b2 : T().b1;
    fresh = -1;
  }
  $('#step').addEventListener('click', () => {
    if (released >= STAGES.length) { released = 1; proofIn = false; }
    else if (!proofIn) proofIn = true;
    else { proofIn = false; fresh = released; released += 1; $('#live').textContent = T().ann(released); }
    renderSheet();
  });

  /* ---- calculator ---- */
  let R = null;
  const ccySel = $('#c-ccy'), amt = $('#c-amt'), method = $('#c-method');
  function renderCalc() {
    const out = $('#c-out');
    if (!R) { out.textContent = '-'; return; }
    const a = parseFloat(amt.value), c = ccySel.value, mid = R.rates_to_kes[c];
    if (!a || a <= 0 || !mid) { out.textContent = 'KES -'; return; }
    const our = mid * (1 - R.spread_bps / 10000), feeBps = R.fee_bps[method.value] ?? 100;
    const feeSrc = a * feeBps / 10000, net = (a - feeSrc) * our;
    out.textContent = kes(net);
    $('#c-mid').textContent = `1 ${c} = ${mid.toFixed(2)} KES`;
    $('#c-our').textContent = `1 ${c} = ${our.toFixed(2)} KES`;
    $('#c-fee').textContent = `${c} ${feeSrc.toLocaleString('en', { maximumFractionDigits: 2 })} (${(feeBps / 100).toFixed(2)}%)`;
    const pct = (R.spread_bps + feeBps) / 100;
    $('#c-tot').textContent = `${pct.toFixed(2)}%`;
    $('#c-bar').style.width = Math.min(100, pct / 6.4 * 100) + '%';
    $('#c-avg').textContent = `${T().cost} ${pct.toFixed(2)}%. ${T().avg}`;
    if (R.attribution) { let a = $('#c-credit'); if (!a) { a = document.createElement('a'); a.id = 'c-credit'; a.rel = 'noopener nofollow'; a.target = '_blank'; a.className = 'credit'; $('#c-note').after(a); } a.href = R.attribution.url; a.textContent = R.attribution.text; }
    if (R.as_of) $('#c-note').textContent = `${(lang === 'sw' ? SW.c_note : $('#c-note').dataset.en)} ${new Date(R.as_of).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}.`;
  }
  $('#calc').addEventListener('submit', (e) => e.preventDefault());
  [ccySel, amt, method].forEach((el) => el.addEventListener('input', renderCalc));
  fetch('/public/rates').then((r) => r.json()).then((d) => {
    R = d; document.dispatchEvent(new CustomEvent('jp:rates', { detail: d }));
    ccySel.innerHTML = Object.keys(d.rates_to_kes).sort().map((c) => `<option>${c}</option>`).join('');
    ccySel.value = d.rates_to_kes.AED ? 'AED' : ccySel.options[0].value;
    renderCalc();
  }).catch(() => { $('#c-note').textContent = T().unavail; });

  /* ---- waitlist ---- */
  const COUNTRIES = ['United Arab Emirates', 'Saudi Arabia', 'Qatar', 'Kuwait', 'Oman', 'Bahrain', 'United Kingdom', 'United States', 'Canada', 'Australia', 'Germany', 'Other'];
  const form = $('#wl');
  form.country.innerHTML = COUNTRIES.map((c) => `<option>${c}</option>`).join('');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const msg = $('#w-msg'), btn = form.querySelector('button');
    if (!form.name.value.trim() || form.name.value.trim().length < 2 || !form.email.checkValidity() || !form.email.value) { msg.textContent = T().bad; return; }
    btn.disabled = true; msg.textContent = '';
    try {
      const r = await fetch('/waitlist', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: form.name.value.trim(), email: form.email.value.trim(), country: form.country.value, interest: form.interest.value, lang, website: form.website.value }) });
      if (r.ok) { msg.textContent = T().ok; form.reset(); } else msg.textContent = r.status === 429 ? T().limit : T().bad;
    } catch (err) { msg.textContent = T().net; }
    btn.disabled = false;
  });

  let saved = null;
  try { saved = localStorage.getItem('jp_lang'); } catch (e) { /* ignore */ }
  setLang(saved === 'sw' || (!saved && /^sw/i.test(navigator.language || '')) ? 'sw' : 'en', false);
})();
