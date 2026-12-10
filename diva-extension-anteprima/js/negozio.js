/* ==========================================================================
   NEGOZIO — Diva Extension (blocco separato)
   Legge data/prodotti.json e costruisce:
     1) la griglia con filtri di negozio.html      -> <div id="shop-grid">
     2) l'anteprima "Negozio" della homepage        -> <div id="shop-teaser-grid">
     3) il pop-up della homepage                    -> <div id="dv-shop-popup">
   Non modifica galleria né fascia slideshow.
   ========================================================================== */
(function () {
  'use strict';

  var DATA_URL = 'data/prodotti.json';
  var PLACEHOLDER_IMG = 'images/prodotti/placeholder.webp';
  var PHONE_WA = '393520092831';            // WhatsApp del salone (352 009 2831)
  var SHOP_URL = 'negozio.html';
  var POPUP_DELAY_MS = 6000;                // comparsa dopo ~6 s ...
  var POPUP_SCROLL_RATIO = 0.5;             // ... oppure al 50% di scorrimento
  var POPUP_KEY = 'divaShopPopupClosed';    // sessionStorage: chiuso in questa visita
  var POPUP_MAX_PRODUCTS = 3;

  /* ---------- utilità ---------- */
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function formatPrice(p) {
    if (p === null || p === undefined || p === '') return '€ --,--';
    var n = typeof p === 'number' ? p : parseFloat(String(p).replace(',', '.'));
    if (isNaN(n)) return '€ ' + p;
    return '€ ' + n.toLocaleString('it-IT', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  var WA_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.3-.4.3-.4.7-1.3.1-.2 0-.3 0-.4l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5c-.2 0-.4.1-.7.3-.2.3-.9.9-.9 2.1s.9 2.4 1 2.6a9.3 9.3 0 0 0 3.6 3.2c1.3.6 1.9.6 2.5.5.4-.1 1.5-.6 1.7-1.2.2-.6.2-1.1.1-1.2z"/></svg>';

  function whatsappHref(p) {
    var name = p.nome || 'un prodotto';
    var msg = 'Ciao Diva Extension! Vorrei informazioni sul prodotto "' + name + '"' +
      (p.categoria ? ' (' + p.categoria + ')' : '') + ' del negozio.';
    return 'https://wa.me/' + PHONE_WA + '?text=' + encodeURIComponent(msg);
  }

  /* ---------- scheda prodotto ---------- */
  function productCard(p, opts) {
    opts = opts || {};
    var hasImg = !!(p.immagine && String(p.immagine).trim());
    var src = hasImg ? p.immagine : PLACEHOLDER_IMG;
    var alt = hasImg ? (p.immagineAlt || p.nome || '') : '';
    var badge = '';
    if (p.disponibile === false) badge = '<span class="dv-prod-badge">Presto disponibile</span>';
    else if (opts.showFeatured && p.inEvidenza) badge = '<span class="dv-prod-badge is-featured">In evidenza</span>';
    return '<article class="dv-prod" data-id="' + esc(p.id) + '" data-categoria="' + esc(p.categoria) + '">' +
      '<div class="dv-prod-media"><img src="' + esc(src) + '" alt="' + esc(alt) + '"' + (hasImg ? '' : ' aria-hidden="true"') + ' loading="lazy" decoding="async" class="' + (hasImg ? '' : 'is-placeholder') + '">' + badge + '</div>' +
      '<div class="dv-prod-body">' +
        '<span class="dv-prod-cat">' + esc(p.categoria) + '</span>' +
        '<h3 class="dv-prod-name">' + esc(p.nome) + '</h3>' +
        (p.descrizione ? '<p class="dv-prod-desc">' + esc(p.descrizione) + '</p>' : '') +
        '<div class="dv-prod-foot">' +
          '<span class="dv-prod-price">' + esc(formatPrice(p.prezzo)) + '</span>' +
          '<a class="dv-prod-btn" href="' + esc(whatsappHref(p)) + '" target="_blank" rel="noopener noreferrer" aria-label="Richiedi info su ' + esc(p.nome) + ' su WhatsApp">' + WA_ICON + 'Richiedi info</a>' +
        '</div>' +
      '</div>' +
    '</article>';
  }

  function featured(list, max) {
    var f = list.filter(function (p) { return p.inEvidenza; });
    if (f.length < max) {
      list.forEach(function (p) { if (f.length < max && f.indexOf(p) === -1) f.push(p); });
    }
    return f.slice(0, max);
  }

  /* ---------- 1) pagina negozio ---------- */
  function initShopPage(data) {
    var grid = document.getElementById('shop-grid');
    if (!grid) return;
    var filters = document.getElementById('shop-filters');
    var count = document.getElementById('shop-count');
    var products = data.prodotti || [];
    var cats = (data.categorie || []).slice();
    products.forEach(function (p) { if (p.categoria && cats.indexOf(p.categoria) === -1) cats.push(p.categoria); });

    var current = 'tutti';
    var param = new URLSearchParams(location.search).get('categoria');
    if (param) {
      var match = cats.filter(function (c) { return c.toLowerCase() === param.toLowerCase(); })[0];
      if (match) current = match;
    }

    function renderFilters() {
      if (!filters) return;
      var all = ['tutti'].concat(cats);
      filters.innerHTML = all.map(function (c) {
        var label = c === 'tutti' ? 'Tutti' : c;
        return '<button type="button" class="shop-chip" data-cat="' + esc(c) + '" aria-pressed="' + (c === current ? 'true' : 'false') + '">' + esc(label) + '</button>';
      }).join('');
    }
    function renderGrid() {
      var list = current === 'tutti' ? products : products.filter(function (p) { return p.categoria === current; });
      grid.innerHTML = list.length
        ? list.map(function (p) { return productCard(p, { showFeatured: false }); }).join('')
        : '<p class="shop-empty">Nessun prodotto in questa categoria per ora. Contattaci per saperne di più.</p>';
      if (count) count.textContent = list.length + (list.length === 1 ? ' prodotto' : ' prodotti');
    }
    if (filters) {
      filters.addEventListener('click', function (e) {
        var b = e.target.closest('.shop-chip');
        if (!b) return;
        current = b.getAttribute('data-cat');
        filters.querySelectorAll('.shop-chip').forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); });
        renderGrid();
      });
    }
    renderFilters();
    renderGrid();
  }

  /* ---------- 2) anteprima homepage ---------- */
  function initTeaser(data) {
    var grid = document.getElementById('shop-teaser-grid');
    if (!grid) return;
    var list = featured(data.prodotti || [], 3);
    grid.innerHTML = list.map(function (p) { return productCard(p); }).join('');
  }

  /* ---------- 3) pop-up homepage ---------- */
  function initPopup(data) {
    var popup = document.getElementById('dv-shop-popup');
    if (!popup) return;
    var params = new URLSearchParams(location.search);
    var force = params.get('popup') === '1';
    var closedBefore = false;
    try { closedBefore = sessionStorage.getItem(POPUP_KEY) === '1'; } catch (e) {}
    if (closedBefore && !force) return;

    var box = popup.querySelector('.dv-popup-products');
    var list = featured(data.prodotti || [], POPUP_MAX_PRODUCTS);
    if (!list.length) return;
    box.innerHTML = list.map(function (p) { return productCard(p); }).join('');
    box.setAttribute('data-count', String(list.length));

    var card = popup.querySelector('.dv-popup-card');
    var lastFocus = null;
    var opened = false;
    var timer = null;

    function focusables() {
      return Array.prototype.filter.call(
        card.querySelectorAll('a[href],button:not([disabled]),[tabindex]:not([tabindex="-1"])'),
        function (el) { return el.offsetParent !== null; });
    }
    function open() {
      if (opened) return;
      opened = true;
      clearTimeout(timer);
      window.removeEventListener('scroll', onScroll);
      lastFocus = document.activeElement;
      popup.hidden = false;
      document.body.classList.add('dv-popup-open');
      // forza il reflow per far partire la transizione
      void popup.offsetWidth;
      popup.classList.add('is-visible');
      var closeBtn = popup.querySelector('.dv-popup-close');
      (closeBtn || card).focus({ preventScroll: true });
    }
    function close() {
      if (popup.hidden) return;
      popup.classList.remove('is-visible');
      document.body.classList.remove('dv-popup-open');
      try { sessionStorage.setItem(POPUP_KEY, '1'); } catch (e) {}
      var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      setTimeout(function () { popup.hidden = true; }, reduce ? 0 : 380);
      if (lastFocus && lastFocus.focus) lastFocus.focus({ preventScroll: true });
    }
    function onScroll() {
      var doc = document.documentElement;
      var max = doc.scrollHeight - window.innerHeight;
      if (max > 0 && (window.scrollY || window.pageYOffset) / max >= POPUP_SCROLL_RATIO) open();
    }

    popup.addEventListener('click', function (e) {
      if (e.target.closest('[data-popup-close]')) close();
    });
    document.addEventListener('keydown', function (e) {
      if (popup.hidden) return;
      if (e.key === 'Escape' || e.key === 'Esc') { e.preventDefault(); close(); return; }
      if (e.key === 'Tab') {
        var f = focusables();
        if (!f.length) { e.preventDefault(); card.focus(); return; }
        var first = f[0], last = f[f.length - 1];
        if (e.shiftKey && (document.activeElement === first || !card.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && (document.activeElement === last || !card.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
      }
    });

    if (force) { open(); return; }
    timer = setTimeout(open, POPUP_DELAY_MS);
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  /* ---------- avvio ---------- */
  function showDataError() {
    var grid = document.getElementById('shop-grid');
    if (grid) grid.innerHTML = '<p class="shop-empty">I prodotti non sono al momento disponibili. Chiamaci al <a href="tel:+393520092831">352 009 2831</a>.</p>';
    var teaser = document.getElementById('negozio-anteprima');
    if (teaser) teaser.hidden = true;
  }

  document.addEventListener('DOMContentLoaded', function () {
    var needsData = document.getElementById('shop-grid') || document.getElementById('shop-teaser-grid') || document.getElementById('dv-shop-popup');
    if (!needsData) return;
    fetch(DATA_URL, { cache: 'no-cache' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        initShopPage(data);
        initTeaser(data);
        initPopup(data);
      })
      .catch(function (err) {
        console.warn('Negozio: impossibile caricare ' + DATA_URL, err);
        showDataError();
      });
  });
})();
