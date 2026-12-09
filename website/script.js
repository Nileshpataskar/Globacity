/* Links from window.SITE (set in index.html), scroll reveal, nav state and the card spotlight. */
(() => {
  const S = window.SITE || {};
  const $$ = (q) => document.querySelectorAll(q);

  // Links -------------------------------------------------------------------
  for (const a of $$('[data-link="admin"]')) a.href = S.adminUrl || '#contact';
  for (const a of $$('[data-link="app"]')) {
    a.href = S.appUrl || '#contact';
    if (S.appUrl) { a.target = '_blank'; a.rel = 'noopener'; }
  }
  const email = document.querySelector('[data-link="email"]');
  const wa = document.querySelector('[data-link="whatsapp"]');
  if (S.contactEmail) { email.href = `mailto:${S.contactEmail}?subject=${encodeURIComponent('GlobaCity demo')}`; email.hidden = false; }
  if (S.whatsapp) { wa.href = `https://wa.me/${String(S.whatsapp).replace(/\D/g, '')}`; wa.hidden = false; }
  if (S.contactEmail || S.whatsapp) document.getElementById('contact-fallback').hidden = true;
  document.getElementById('year').textContent = new Date().getFullYear();

  // Demo video ----------------------------------------------------------------
  if (S.videoUrl) {
    const box = document.getElementById('video');
    if (/\.(mp4|webm|mov)(\?|$)/i.test(S.videoUrl)) {
      box.innerHTML = `<video src="${S.videoUrl}" controls playsinline preload="metadata"></video>`;
    } else {
      const yt = S.videoUrl.match(/(?:youtu\.be\/|v=|embed\/)([\w-]{11})/);
      const vm = S.videoUrl.match(/vimeo\.com\/(?:video\/)?(\d+)/);
      const src = yt ? `https://www.youtube.com/embed/${yt[1]}?rel=0` : vm ? `https://player.vimeo.com/video/${vm[1]}` : S.videoUrl;
      box.innerHTML = `<iframe src="${src}" title="GlobaCity demo" allow="autoplay; fullscreen; picture-in-picture" allowfullscreen></iframe>`;
    }
  }

  // Amounts cycle through currencies: the same product, anywhere -----------------
  const money = [...$$('[data-money]')];
  const CURRENCIES = ['USD', 'EUR', 'GBP', 'INR', 'SGD', 'AED', 'AUD'];
  const fmt = (el, cur) => {
    const n = Number(el.dataset.money);
    const opts = { style: 'currency', currency: cur, currencyDisplay: 'narrowSymbol' };
    if ('compact' in el.dataset) Object.assign(opts, { notation: 'compact', maximumFractionDigits: 1 });
    try { return new Intl.NumberFormat('en', opts).format(n); } catch (_) { return `${cur} ${n}`; }
  };
  let ci = 0;
  money.forEach((el) => { el.textContent = fmt(el, CURRENCIES[0]); });
  if (money.length && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    setInterval(() => {
      ci = (ci + 1) % CURRENCIES.length;
      money.forEach((el) => el.classList.add('swap'));
      setTimeout(() => money.forEach((el) => { el.textContent = fmt(el, CURRENCIES[ci]); el.classList.remove('swap'); }), 350);
    }, 2800);
  }

  // Reveal on scroll ------------------------------------------------------------
  const items = $$('.reveal');
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (!e.isIntersecting) continue;
        // Stagger siblings that appear together.
        const sibs = [...e.target.parentElement.children].filter((c) => c.classList.contains('reveal'));
        e.target.style.transitionDelay = `${Math.min(sibs.indexOf(e.target), 6) * 70}ms`;
        e.target.classList.add('in');
        io.unobserve(e.target);
      }
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    items.forEach((el) => io.observe(el));
  } else {
    items.forEach((el) => el.classList.add('in'));
  }

  // Nav background once scrolled ---------------------------------------------
  const nav = document.querySelector('.nav');
  const onScroll = () => nav.classList.toggle('scrolled', window.scrollY > 30);
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  // Spotlight that follows the cursor on cards --------------------------------
  for (const el of $$('.glow')) {
    el.addEventListener('pointermove', (e) => {
      const r = el.getBoundingClientRect();
      el.style.setProperty('--mx', `${e.clientX - r.left}px`);
      el.style.setProperty('--my', `${e.clientY - r.top}px`);
    });
  }
})();
