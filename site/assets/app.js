// ShelfLib site. No dependencies, no build step.
//
// Every record is text written by contributors, so nothing here ever sets innerHTML:
// all data reaches the page through textContent or attribute setters.
(() => {
  "use strict";

  const REPO_FALLBACK = "https://github.com/TalvaneHQ/shelflib";
  const BRANCH = "main";
  const PAGE_SIZE = 60;
  // Every ISO 3166-1 alpha-2 code. Must match COUNTRY_CODES in tools/validate.py.
  const COUNTRY_CODES = (
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ " +
    "BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM " +
    "DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS " +
    "GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN " +
    "KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ " +
    "MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM " +
    "PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV " +
    "SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI " +
    "VN VU WF WS YE YT ZA ZM ZW"
  ).split(" ");
  const UNITS = ["g", "kg", "ml", "cl", "l", "pcs", "sheets", "m"];
  const GTIN_TYPES = { 8: "EAN-8", 12: "UPC-A", 13: "EAN-13", 14: "GTIN-14" };

  const db = { products: [], bySlug: new Map(), byGtin: new Map(), cats: new Map(), repo: REPO_FALLBACK, ready: false,
    sources: [], external: [], extByGtin: new Map(), externalState: "loading" };
  // Set by whatever is on screen so it can repaint in place when the imported records arrive,
  // without rebuilding the page, so typing, caret and scroll are left alone.
  let onExternalReady = null, repaintPalette = null;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

  // ---------- small DOM helpers ----------
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  function svg(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    return el;
  }
  function icon(id, size = 18) {
    const s = svg("svg", { width: size, height: size, "aria-hidden": "true" });
    s.append(svg("use", { href: "#" + id }));
    return s;
  }
  // A box is what a record shows until someone gives it a pack photo.
  function box(product, cls = "") {
    const src = product && thumbOf(product);
    const el = h("span", { class: "box " + cls });
    if (src) el.append(h("img", { src, alt: "", loading: "lazy", decoding: "async", width: 44, height: 44 }));
    else el.append(icon("i-box", 44));
    return el;
  }
  let toastTimer;
  function toast(message) {
    const el = $("#toast");
    el.textContent = message;
    el.classList.add("is-on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-on"), 2200);
  }

  // ---------- barcodes ----------
  // Digits from a scan or typed text: spaces and dashes removed, ASCII digits only.
  const digitsOf = (value) => {
    const t = String(value ?? "").replace(/[\s-]/g, "");
    return /^[0-9]+$/.test(t) ? t : null;
  };
  function checkDigitOk(code) {
    if (!code || !GTIN_TYPES[code.length]) return false;
    const d = [...code].map(Number);
    const total = d.slice(0, -1).reverse().reduce((s, n, i) => s + n * (i % 2 === 0 ? 3 : 1), 0);
    return (10 - (total % 10)) % 10 === d[d.length - 1];
  }
  const gtin14 = (code) => code.padStart(14, "0");
  // Mirrors barcode_problems in tools/validate.py, in words a contributor can act on.
  function barcodeProblem(raw) {
    const typed = String(raw ?? "").trim();
    if (!typed) return "Type the number printed under the bars.";
    const code = digitsOf(typed);
    if (!code) return "Use digits only, exactly as printed under the bars.";
    if (!GTIN_TYPES[code.length]) return `That is ${code.length} digits. Product barcodes have 8, 12, 13 or 14.`;
    if (/^0+$/.test(code)) return "A barcode of only zeros is not real.";
    if ((code.length === 13 || code.length === 12) && code[0] === "2") return "Numbers starting with 2 are a shop's own labels for weighed goods, not product barcodes.";
    if (!checkDigitOk(code)) return "The last digit does not match the others. Check each digit against the pack.";
    return "";
  }

  // EAN-13 / UPC-A / EAN-8 bars, drawn as SVG. GTIN-14 (ITF-14) is shown as digits only.
  const L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"];
  const G = ["0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111"];
  const R = ["1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100"];
  const PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];
  function barcodeSvg(codeIn) {
    let code = codeIn;
    if (!code || !checkDigitOk(code) || code.length === 14) return null;
    if (code.length === 12) code = "0" + code;
    let bits, guards, groups;
    const quiet = code.length === 13 ? 11 : 7;
    if (code.length === 13) {
      const first = +code[0];
      const left = [...code.slice(1, 7)].map((d, i) => (PARITY[first][i] === "L" ? L : G)[+d]).join("");
      const right = [...code.slice(7)].map((d) => R[+d]).join("");
      bits = "101" + left + "01010" + right + "101";
      guards = [[0, 3], [45, 50], [92, 95]];
      groups = [[code[0], -6], ...[...code.slice(1, 7)].map((d, i) => [d, 3 + 7 * i + 3.5]), ...[...code.slice(7)].map((d, i) => [d, 50 + 7 * i + 3.5])];
    } else {
      bits = "101" + [...code.slice(0, 4)].map((d) => L[+d]).join("") + "01010" + [...code.slice(4)].map((d) => R[+d]).join("") + "101";
      guards = [[0, 3], [31, 36], [64, 67]];
      groups = [...[...code.slice(0, 4)].map((d, i) => [d, 3 + 7 * i + 3.5]), ...[...code.slice(4)].map((d, i) => [d, 36 + 7 * i + 3.5])];
    }
    const width = quiet + bits.length + 7;
    const el = svg("svg", { viewBox: `0 0 ${width} 66`, role: "img", "aria-label": `Barcode ${codeIn}` });
    const inGuard = (i) => guards.some(([a, b]) => i >= a && i < b);
    for (let i = 0; i < bits.length;) {
      if (bits[i] !== "1") { i++; continue; }
      let j = i;
      while (j < bits.length && bits[j] === "1" && inGuard(j) === inGuard(i)) j++;
      el.append(svg("rect", { x: quiet + i, y: 0, width: j - i, height: inGuard(i) ? 56 : 50, fill: "#111" }));
      i = j;
    }
    for (const [digit, at] of groups) {
      const t = svg("text", { x: quiet + at, y: 63, "text-anchor": "middle", "font-size": 9, fill: "#111", "font-family": "ui-monospace, Menlo, Consolas, monospace" });
      t.textContent = digit;
      el.append(t);
    }
    return el;
  }
  function barcodeBlock(code) {
    const drawn = barcodeSvg(code);
    const type = GTIN_TYPES[code.length] || "Barcode";
    return drawn
      ? h("div", { class: "barcode" }, drawn, h("span", { class: "barcode__type", text: type }))
      : h("div", { class: "barcode barcode--plain" }, h("b", { text: code }), h("span", { class: "barcode__type", text: type }));
  }

  // ---------- data ----------
  // Must match normalise_for_search in tools/common.py and the packages.
  const normalise = (text) =>
    String(text ?? "").normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase()
      .replace(/[^0-9a-z]+/g, " ").trim().split(/\s+/).filter(Boolean).join(" ");

  function score(query, words, term, isName) {
    const bonus = isName ? 5 : 0;
    if (term === query) return 100 + bonus;
    if (term.startsWith(query)) return 80 + bonus;
    const termWords = term.split(" ");
    if (words.every((qw) => termWords.some((tw) => tw.startsWith(qw)))) return 60 + bonus;
    if (term.includes(query)) return 30 + bonus;
    return 0;
  }
  // Returns [{ product, score, at, code }]. Digits search barcodes; anything else searches names.
  function search(query, pool = db.products) {
    const digits = digitsOf(query);
    if (digits && digits.length >= 3) {
      const hits = [];
      const bare = digits.replace(/^0+/, "");
      for (const product of pool) {
        for (const b of product.barcodes || []) {
          if (b.code === digits || b.gtin14.replace(/^0+/, "") === bare) { hits.push({ product, score: 100, at: 0, code: b.code }); break; }
          if (b.code.startsWith(digits) || b.gtin14.startsWith(digits)) { hits.push({ product, score: 80, at: 0, code: b.code }); break; }
        }
      }
      hits.sort((a, b) => b.score - a.score || a.product.name.localeCompare(b.product.name));
      return hits;
    }
    const q = normalise(query);
    if (!q) return [];
    const words = q.split(" ");
    const hits = [];
    for (const product of pool) {
      let best = 0, at = 0;
      product._search.forEach((term, i) => {
        const s = score(q, words, term, i === 0);
        if (s > best) { best = s; at = i; }
      });
      if (best) hits.push({ product, score: best, at });
    }
    hits.sort((a, b) => b.score - a.score || a.product.name.localeCompare(b.product.name));
    return hits;
  }
  const lookup = (raw) => {
    const code = digitsOf(raw);
    return code && checkDigitOk(code) ? db.byGtin.get(gtin14(code)) || null : null;
  };

  let regionNames = null;
  try { regionNames = new Intl.DisplayNames(["en"], { type: "region" }); } catch (e) { /* older browser: show codes */ }
  const countryName = (code) => {
    try { return (regionNames && regionNames.of(code)) || code; } catch (e) { return code; }
  };
  const whereText = (p) => (p.sold_in && p.sold_in.length ? p.sold_in.map(countryName).join(", ") : "Not recorded");
  const catName = (slug) => (db.cats.get(slug) || { name: slug }).name;
  function sizeLabel(p) {
    if (!p || !p.size) return "";
    const text = `${Number(p.size.amount)} ${p.size.unit}`;
    return p.pack_count ? `${p.pack_count} x ${text}` : text;
  }
  const hasBarcode = (p) => !!(p.barcodes && p.barcodes.length);
  const hasPhoto = (p) => !!(p.images && p.images.length);

  // Image URLs in the API are absolute. Map them back to this site's own images/ folder so the
  // page never loads a picture from anywhere else.
  function localImage(url) {
    const m = /\/(images\/[a-z0-9-]+\/[a-z0-9-]+\.webp)$/.exec(String(url || ""));
    return m ? m[1] : null;
  }
  const thumbOf = (p) => (p.images && p.images[0] ? localImage(p.images[0].urls && p.images[0].urls.thumb) : null);

  async function load() {
    const get = async (path) => {
      const res = await fetch(path, { credentials: "omit" });
      if (!res.ok) throw new Error(path + " " + res.status);
      return res.json();
    };
    const [products, cats, meta] = await Promise.all([
      get("api/v1/products.json"), get("api/v1/categories.json"), get("api/v1/meta.json"),
    ]);
    db.products = products
      .map((p) => {
        const names = [p.name, ...(p.aliases || []).map((a) => a.name)];
        if (p.brand && !normalise(p.name).includes(normalise(p.brand))) names.push(p.brand);
        return { ...p, barcodes: p.barcodes || [], _search: names.map(normalise) };
      })
      .sort((a, b) => a.name.localeCompare(b.name));
    db.bySlug = new Map(db.products.map((p) => [p.slug, p]));
    db.byGtin = new Map(db.products.flatMap((p) => p.barcodes.map((b) => [b.gtin14, p])));
    db.cats = new Map(cats.map((c) => [c.slug, { name: c.name, group: c.group }]));
    if (typeof meta.homepage === "string" && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+$/.test(meta.homepage)) {
      db.repo = meta.homepage;
    }
    db.ready = true;
  }

  // Imported records sit beside the catalogue and load after it. A failure leaves them empty.
  async function loadExternal() {
    try {
      const get = async (path) => {
        const res = await fetch(path, { credentials: "omit" });
        if (!res.ok) throw new Error(path + " " + res.status);
        return res.json();
      };
      const [sources, external] = await Promise.all([get("api/v1/sources.json"), get("api/v1/external/products.json")]);
      if (!Array.isArray(sources) || !Array.isArray(external)) throw new Error("unexpected shape");
      db.sources = sources;
      db.external = external
        .filter((r) => r && typeof r.name === "string" && r.barcode && /^\d{14}$/.test(r.barcode.gtin14))
        .map((r) => {
          const names = [r.name];
          if (r.brand && !normalise(r.name).includes(normalise(r.brand))) names.push(r.brand);
          return { ...r, barcodes: [r.barcode], images: r.image ? [r.image] : [], _search: names.map(normalise) };
        });
      db.extByGtin = new Map(db.external.map((r) => [r.barcode.gtin14, r]));
      db.externalState = "ready";
    } catch (e) {
      db.sources = []; db.external = []; db.extByGtin = new Map();
      db.externalState = "failed";
    }
    const { path } = parseRoute();
    // Pages that only read the imported set are rebuilt without moving scroll or focus.
    if (path === "/credits" || path.startsWith("/b/") || path.startsWith("/x/")) route({ soft: true });
    // The catalogue and the palette repaint their own results in place.
    if (onExternalReady) onExternalReady();
    if (repaintPalette) repaintPalette();
  }
  const searchExternal = (query, limit = 20) =>
    db.externalState === "ready" ? search(query, db.external).slice(0, limit) : [];

  // ---------- shell: nav, theme, mobile drawer ----------
  function buildNav() {
    const counts = new Map();
    for (const p of db.products) counts.set(p.category, (counts.get(p.category) || 0) + 1);
    $("#count-all").textContent = db.products.length;
    const groups = new Map();
    for (const [slug, c] of db.cats) {
      if (!counts.get(slug)) continue;
      if (!groups.has(c.group)) groups.set(c.group, []);
      groups.get(c.group).push(h("li", null,
        h("a", { class: "nav__item", href: "#/c/" + slug, "data-nav": "/c/" + slug, title: c.name },
          h("span", { text: c.name }), h("span", { class: "nav__count", text: counts.get(slug) }))));
    }
    $("#nav-groups").replaceChildren(...[...groups].flatMap(([group, items]) => [
      h("h2", { class: "nav__group", text: group }), h("ul", { class: "nav__list" }, items)]));
    for (const id of ["#repo-link", "#foot-repo"]) $(id).href = db.repo;

    const productList = $("#product-list");
    for (const p of db.products) productList.append(h("option", { value: p.name + (sizeLabel(p) ? `, ${sizeLabel(p)}` : "") }));
    const countryList = $("#country-list");
    for (const name of COUNTRY_CODES.map(countryName).sort((a, b) => a.localeCompare(b))) {
      countryList.append(h("option", { value: name }));
    }
    const select = $("#n-category");
    for (const [group] of groups) {
      select.append(h("optgroup", { label: group },
        [...db.cats].filter(([, c]) => c.group === group).map(([slug, c]) => h("option", { value: slug, text: c.name }))));
    }
    // Departments with no products yet still belong in the form.
    for (const [slug, c] of db.cats) {
      if (!counts.get(slug)) {
        let og = [...select.querySelectorAll("optgroup")].find((g) => g.label === c.group);
        if (!og) { og = h("optgroup", { label: c.group }); select.append(og); }
        og.append(h("option", { value: slug, text: c.name }));
      }
    }

    const n = db.products.length;
    const noCode = db.products.filter((p) => !hasBarcode(p)).length;
    const noPhoto = db.products.filter((p) => !hasPhoto(p)).length;
    const unchecked = db.products.filter((p) => !p.verified).length;
    $("#need-barcode-count").textContent = noCode ? `${noCode} of ${n} records still need one.` : "";
    $("#need-photo-count").textContent = noPhoto ? `${noPhoto} of ${n} records still have none.` : "";
    $("#need-check-count").textContent = unchecked ? `${unchecked} are waiting.` : "";
  }
  function markNav(path) {
    for (const a of $$("[data-nav]")) {
      if (a.dataset.nav === path) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    }
  }

  function initTheme() {
    const root = document.documentElement;
    const btn = $("#theme-btn");
    const isDark = () => root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    const paint = () => {
      $("#theme-icon").setAttribute("href", isDark() ? "#i-sun" : "#i-moon");
      btn.setAttribute("aria-label", isDark() ? "Switch to light theme" : "Switch to dark theme");
    };
    btn.addEventListener("click", () => {
      const next = isDark() ? "light" : "dark";
      root.dataset.theme = next;
      try { localStorage.setItem("shelflib-theme", next); } catch (e) { /* not saved; still applies now */ }
      paint();
    });
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paint);
    paint();
  }

  let closeDrawer = () => {};
  function initDrawer() {
    const side = $("#side"), btn = $("#menu-btn"), scrim = $("#scrim");
    closeDrawer = () => { if (side.classList.contains("is-open")) set(false); };
    const set = (open) => {
      side.classList.toggle("is-open", open);
      scrim.hidden = !open;
      btn.setAttribute("aria-expanded", String(open));
      btn.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
      btn.firstElementChild.firstElementChild.setAttribute("href", open ? "#i-close" : "#i-menu");
    };
    btn.addEventListener("click", () => set(!side.classList.contains("is-open")));
    scrim.addEventListener("click", () => set(false));
    side.addEventListener("click", (e) => { if (e.target.closest("a")) set(false); });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && side.classList.contains("is-open")) { set(false); btn.focus(); }
    });
  }

  // ---------- router ----------
  function parseRoute() {
    const raw = location.hash.replace(/^#/, "") || "/";
    const cut = raw.indexOf("?");
    let path = cut < 0 ? raw : raw.slice(0, cut);
    try { path = decodeURIComponent(path); } catch (e) { path = "/"; }
    path = path.replace(/\/+$/, "") || "/";
    return { path, query: new URLSearchParams(cut < 0 ? "" : raw.slice(cut + 1)) };
  }
  let firstRoute = true;
  function route(opts) {
    const soft = !!(opts && opts.soft === true); // the hashchange event is not an options object
    const { path, query } = parseRoute();
    const view = $("#view");
    onExternalReady = null;
    if (!soft) closeDrawer();
    view.replaceChildren();
    for (const s of $$("[data-view]")) s.hidden = true;
    let title = "", nav = path, m;

    if (path === "/" || (m = /^\/c\/([a-z-]+)$/.exec(path))) {
      const cat = m && db.cats.has(m[1]) ? m[1] : null;
      if (m && !cat) title = notFound(view, "No department called “" + m[1] + "”.");
      else { title = cat ? catName(cat) : ""; renderCatalogue(view, cat, query); }
    } else if ((m = /^\/p\/([a-z0-9-]+)$/.exec(path))) {
      const product = db.bySlug.get(m[1]);
      if (product) { title = product.name; nav = "/c/" + product.category; renderProduct(view, product); }
      else title = notFound(view, "No record called “" + m[1] + "” yet.", m[1].replace(/-/g, " "));
    } else if ((m = /^\/b\/([0-9]{1,20})$/.exec(path))) {
      const product = lookup(m[1]);
      if (product) { location.replace("#/p/" + product.slug); return; }
      const known = !barcodeProblem(m[1]) && db.extByGtin.get(gtin14(digitsOf(m[1])));
      if (known) { location.replace("#/x/" + known.barcode.gtin14); return; }
      title = !barcodeProblem(m[1]) && db.externalState === "loading" ? lookingUp(view) : unknownBarcode(view, m[1]);
      nav = "/";
    } else if ((m = /^\/x\/([0-9]{14})$/.exec(path))) {
      const rec = db.extByGtin.get(m[1]);
      if (rec) renderImported(view, rec), title = rec.name;
      else title = db.externalState === "loading" ? lookingUp(view) : notFound(view, "No imported record has the barcode " + m[1] + ".");
      nav = "/";
    } else if (path === "/credits") {
      title = "Credits"; renderCredits(view);
    } else {
      let key = path, arg = null;
      if ((m = /^(\/contribute\/(?:photo|check|barcode))\/([a-z0-9-]+)$/.exec(path))) { key = m[1]; arg = m[2]; }
      const section = $$("[data-view]").find((s) => s.dataset.view === key);
      if (section) {
        section.hidden = false;
        title = section.dataset.title;
        nav = key;
        enterForm(key, arg, query);
        section.style.animation = "none"; void section.offsetWidth; section.style.animation = "";
        const at = query.get("at");
        if (at && /^[a-z-]+$/.test(at)) requestAnimationFrame(() => { const t = document.getElementById(at); if (t) t.scrollIntoView(); });
      } else title = notFound(view, "This page does not exist.");
    }

    document.title = title ? `${title} · ShelfLib` : "ShelfLib: an open catalogue of shop products and barcodes";
    markNav(nav);
    if (!firstRoute && !soft && !parseRoute().query.get("at")) {
      window.scrollTo(0, 0);
      $("#main").focus({ preventScroll: true });
    }
    firstRoute = false;
  }
  // ---------- credits ----------
  const dateInWords = (iso) => {
    const d = typeof iso === "string" && /^\d{4}-\d{2}-\d{2}/.test(iso) ? new Date(iso.slice(0, 10) + "T00:00:00Z") : null;
    if (!d || isNaN(d)) return "";
    return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(d);
  };
  const httpsLink = (url, label) => typeof url === "string" && url.startsWith("https://")
    ? h("a", { href: url, rel: "noopener", text: label }) : null;
  function renderCredits(view) {
    const credits = [...new Set(db.products.flatMap((p) => (p.images || []).map((i) => i.credit)).filter(Boolean))]
      .sort((a, b) => a.localeCompare(b));
    const n = db.products.length;
    const fact = (label, node) => node ? [h("dt", { text: label }), h("dd", null, node)] : [];

    let imported;
    if (db.externalState === "loading") imported = h("p", { class: "credits__state", role: "status", text: "Loading the list of sources." });
    else if (db.externalState === "failed") imported = h("p", { class: "credits__state", text: "The list of sources could not be loaded. Reload the page to try again." });
    else imported = h("div", null, db.sources.map((s) => {
      const when = dateInWords(s.fetched);
      return h("section", { class: "source", "aria-labelledby": "src-" + s.key },
        h("h3", { id: "src-" + s.key, text: s.name }),
        h("dl", { class: "facts" },
          fact("Records", s.records ? s.records.toLocaleString("en-GB") : "Nothing imported yet"),
          fact("Data licence", s.license_name || s.license),
          fact("Photo licence", s.image_license),
          fact("What was taken", s.what),
          fact("Fetched", when),
          fact("Checked", "Not checked by ShelfLib")),
        h("p", { class: "source__links" }, httpsLink(s.url, "Visit " + s.name), httpsLink(s.license_url, "Read the licence"), httpsLink(s.image_license_url, "Read the photo licence")));
    }));

    view.append(h("div", { class: "page page--doc credits" },
      h("h1", { text: "Credits" }),
      h("p", { class: "lead", text: "Where the records on ShelfLib come from, and what you may do with them." }),
      h("h2", { text: "ShelfLib's own catalogue" }),
      h("p", null, h("strong", { text: n }), " products, added by contributors. CC0: use freely, no credit needed."),
      h("p", { text: credits.length ? "Photos by " + credits.join(", ") + "." : "There are no photos yet." }),
      h("h2", { text: "Imported records" }),
      h("p", { text: "These come from other open projects. They keep their own licence and nobody at ShelfLib has checked them." }),
      imported,
      h("p", { class: "credits__rule", text: "If you show or keep an imported record, show its attribution line." })));
  }

  function lookingUp(view) {
    view.append(h("div", { class: "page" }, h("div", { class: "empty", role: "status" },
      box(null), h("h1", { text: "Looking it up" }), h("p", { text: "Checking the imported records for this barcode." }))));
    return "Looking it up";
  }

  // ---------- imported records ----------
  // Everything here came from outside ShelfLib: text goes in with textContent only, the photo
  // only from this site's own images/ folder, links only when they start with https://.
  function renderImported(view, r) {
    const size = sizeLabel(r) || (typeof r.quantity === "string" ? r.quantity : "");
    const src = r.image && localImage(r.image.urls && r.image.urls.medium);
    const fact = (label, node) => node ? [h("dt", { text: label }), h("dd", null, node)] : [];
    const code = r.barcode.code;
    view.append(h("div", { class: "page page--doc imported" },
      h("nav", { class: "crumbs", "aria-label": "Breadcrumb" },
        h("a", { href: "#/", text: "Catalogue" }), h("span", { "aria-hidden": "true", text: "/" }), h("span", { text: "Imported record" })),
      h("h1", { text: r.name }),
      h("p", { class: "imported__flag" }, h("strong", { text: `Imported from ${r.source}, not checked` }),
        " Nobody at ShelfLib has compared this with a pack. Treat it as a suggestion and confirm it."),
      h("dl", { class: "facts" },
        fact("Brand", r.brand),
        fact("Size", size ? h("span", { class: "num", text: size }) : null),
        fact("Barcode", h("ul", { class: "bc-list" }, h("li", null, h("span", { class: "bc", text: code }), h("small", { text: r.barcode.type })))),
        fact("Sold in", whereText(r))),
      src ? h("figure", { class: "imported__photo" },
        h("img", { src, alt: r.name, loading: "lazy", decoding: "async" }),
        h("figcaption", null, `Photo: ${r.image.credit}. `,
          httpsLink(r.image.license_url, r.image.license) || r.image.license, ". Resized.")) : null,
      h("h2", { text: "Where it comes from" }),
      h("p", { text: r.attribution }),
      h("p", null, `Licence: ${r.license}. This is not ShelfLib's CC0 data. `, h("a", { href: "#/credits", text: "Credits" }), " explains the terms."),
      h("p", null, httpsLink(r.source_url, `See it on ${r.source}`)),
      h("div", { class: "form-end" },
        h("a", { class: "btn btn--primary", href: "#/contribute/product?barcode=" + encodeURIComponent(code) }, icon("i-plus"), "Have the pack? Add it to ShelfLib"))));
  }

  function notFound(view, message, suggestion) {
    view.append(h("div", { class: "page" },
      h("div", { class: "empty" },
        box(null),
        h("h1", { text: "Nothing on this shelf" }),
        h("p", { text: message }),
        h("div", { class: "form-end" },
          h("a", { class: "btn btn--primary", href: "#/" }, "Browse the catalogue"),
          suggestion && h("a", { class: "btn", href: "#/contribute/product?name=" + encodeURIComponent(suggestion) }, "Add it")))));
    return "Not found";
  }
  function unknownBarcode(view, code) {
    const problem = barcodeProblem(code);
    view.append(h("div", { class: "page" },
      h("div", { class: "empty" },
        box(null),
        h("h1", { text: problem ? "That is not a product barcode" : "Not on our shelves yet" }),
        h("p", null, problem || "No product in ShelfLib has the barcode ", problem ? null : h("strong", { class: "bc", text: code }), problem ? null : ". If you have the pack in your hand, you can fix that in a minute."),
        !problem && h("div", { class: "form-end" },
          h("a", { class: "btn btn--primary", href: "#/contribute/barcode?code=" + code }, "Add it to a product in ShelfLib"),
          h("a", { class: "btn", href: "#/contribute/product?barcode=" + code }, icon("i-plus"), "Add a new product")))));
    return "Unknown barcode";
  }

  // ---------- catalogue ----------
  function renderCatalogue(view, cat, query) {
    const need = ["barcode", "photo", "check"].includes(query.get("need")) ? query.get("need") : "";
    const st = {
      q: query.get("q") || "",
      country: COUNTRY_CODES.includes(query.get("country")) ? query.get("country") : "",
      need, shown: PAGE_SIZE,
    };
    const pool = cat ? db.products.filter((p) => p.category === cat) : db.products;
    const countries = [...new Set(pool.flatMap((p) => p.sold_in || []))]
      .sort((a, b) => countryName(a).localeCompare(countryName(b)));

    const input = h("input", {
      class: "input", type: "search", id: "filter", autocomplete: "off", spellcheck: "false", enterkeyhint: "search",
      placeholder: cat ? "Search or scan in " + catName(cat).toLowerCase() : "Search “indo”, “peak milk”, or scan a barcode",
      "aria-label": "Search by name or barcode", "aria-describedby": "scan-hint", value: st.q,
    });
    const select = h("select", { class: "input", "aria-label": "Where it is sold" },
      h("option", { value: "", text: "Sold anywhere" }),
      countries.map((c) => h("option", { value: c, text: "Sold in " + countryName(c), selected: c === st.country })));
    const chips = {
      barcode: h("button", { class: "chip", type: "button" }, icon("i-check", 16), "Needs a barcode"),
      photo: h("button", { class: "chip", type: "button" }, icon("i-check", 16), "Needs a photo"),
      check: h("button", { class: "chip", type: "button" }, icon("i-check", 16), "Not yet checked"),
    };
    const countEl = h("span", { role: "status" });
    const clearBtn = h("button", { type: "button", text: "Clear filters" });
    const scanBox = h("div");
    const list = h("ul", { class: "rows-list" });
    const more = h("div", { class: "more" });
    const imported = h("section", { class: "imported-group", "aria-labelledby": "imported-title", hidden: true });

    const n = pool.length;
    // The page's CSP forbids style attributes, so the bar length goes through the CSSOM.
    const bar = (pct) => { const i = h("i"); i.style.setProperty("--pct", pct + "%"); return h("span", { class: "kpi__bar" }, i); };
    const kpi = (label, value, total, hint, href) => {
      const pct = total ? Math.round((value / total) * 100) : 0;
      return h(href ? "a" : "div", { class: "kpi" + (total && pct < 50 ? " kpi--low" : ""), href },
        h("span", { class: "eyebrow", text: label }),
        h("span", { class: "kpi__value" }, String(value), total != null ? h("small", { text: `/ ${total}` }) : null),
        bar(total != null ? pct : 100),
        h("span", { class: "kpi__hint", text: hint }));
    };
    const withCode = pool.filter(hasBarcode).length, withPhoto = pool.filter(hasPhoto).length, checked = pool.filter((p) => p.verified).length;
    const base = cat ? "#/c/" + cat : "#/";

    view.append(h("div", { class: "page" },
      h("div", { class: "cat-head" },
        h("div", null,
          h("p", { class: "eyebrow", text: cat ? (db.cats.get(cat) || {}).group : "Stock list" }),
          h("h1", { text: cat ? catName(cat) : "Shop products" }),
          h("p", { class: "lead", text: cat
            ? `${n} of the ${db.products.length} products in ShelfLib.`
            : `${n} products with brands, sizes, barcodes and freely reusable pack photos. Use them in any POS or inventory app, or add what is missing.` })),
        h("div", { class: "cat-head__actions" },
          !cat && h("a", { class: "btn", href: "#/docs/quickstart" }, "Use it in your app"),
          h("a", { class: "btn btn--primary", href: "#/contribute/product" }, icon("i-plus"), "Add a product"))),
      h("div", { class: "kpis" },
        kpi("Products", n, null, cat ? catName(cat) : "Across all departments"),
        kpi("With barcode", withCode, n, n - withCode ? `${n - withCode} need one` : "All done", n - withCode ? base + "?need=barcode" : null),
        kpi("With photo", withPhoto, n, n - withPhoto ? `${n - withPhoto} need one` : "All done", n - withPhoto ? base + "?need=photo" : null),
        kpi("Checked", checked, n, n - checked ? `${n - checked} waiting` : "All done", n - checked ? base + "?need=check" : null)),
      h("div", { class: "filterbar" },
        h("div", { class: "filter-input" }, icon("i-scan"), input), select, chips.barcode, chips.photo, chips.check),
      h("p", { class: "scan-hint", id: "scan-hint" }, "Typing digits searches barcodes. Scanned a full barcode? Press ", h("kbd", { text: "Enter" }), " to open it."),
      scanBox,
      h("div", { class: "result-line" }, countEl, clearBtn),
      h("div", { class: "stock__head", "aria-hidden": "true" },
        h("span"), h("span", { text: "Product" }), h("span", { text: "Size" }), h("span", { text: "Barcode" }),
        h("span", { class: "col-dept", text: cat ? "Sold in" : "Department" }), h("span", { text: "Status" })),
      list, more, imported));

    function matches() {
      let rows = st.q.trim() ? search(st.q, pool) : pool.map((product) => ({ product, at: 0 }));
      if (st.country) rows = rows.filter(({ product }) => !(product.sold_in && product.sold_in.length) || product.sold_in.includes(st.country));
      if (st.need === "barcode") rows = rows.filter(({ product }) => !hasBarcode(product));
      if (st.need === "photo") rows = rows.filter(({ product }) => !hasPhoto(product));
      if (st.need === "check") rows = rows.filter(({ product }) => !product.verified);
      return rows;
    }
    function paint() {
      const rows = matches();
      const filtered = !!(st.q.trim() || st.country || st.need);
      input.classList.toggle("is-digits", !!digitsOf(st.q) && st.q.trim().length > 0);
      for (const [k, chip] of Object.entries(chips)) chip.setAttribute("aria-pressed", String(st.need === k));
      countEl.textContent = filtered
        ? `${rows.length} of ${pool.length} ${pool.length === 1 ? "product" : "products"}`
        : `${pool.length} ${pool.length === 1 ? "product" : "products"}, A to Z`;
      clearBtn.hidden = !filtered;
      list.replaceChildren(...rows.slice(0, st.shown).map((r) => h("li", null, rowFor(r.product, r.at, st.q, !cat, r.code))));
      more.replaceChildren();
      if (rows.length > st.shown) {
        const left = rows.length - st.shown;
        more.append(h("button", { class: "btn", type: "button", onclick: () => { st.shown += PAGE_SIZE; paint(); } },
          `Show ${Math.min(PAGE_SIZE, left)} more`));
      }
      const scanned = paintScan(rows);
      const ext = paintImported();
      if (!rows.length && !scanned) {
        const name = st.q.trim();
        const digits = digitsOf(name);
        list.append(h("li", null, h("div", { class: "empty" },
          box(null),
          h("h2", { text: ext && digits ? "Not in the ShelfLib catalogue" : ext ? `Nothing called “${name}” in the catalogue` : digits ? `No barcode starting ${digits}` : name ? `Nothing called “${name}” yet` : "Nothing matches these filters" }),
          h("p", { text: ext ? "Imported records match, below. Nobody at ShelfLib has checked them. If you have the pack, you can add it."
            : digits
            ? "Keep typing the full number, or press Enter if you scanned it."
            : name ? "Check the spelling, or try another name or the brand. If it is truly missing, you can add it in a few minutes." : "Remove a filter to see more products." }),
          h("div", { class: "form-end" },
            name && !digits && h("a", { class: "btn btn--primary", href: "#/contribute/product?name=" + encodeURIComponent(name) }, icon("i-plus"), `Add “${name}”`),
            h("button", { class: "btn", type: "button", onclick: reset }, "Clear filters")))));
      }
      const p = new URLSearchParams();
      if (st.q.trim()) p.set("q", st.q.trim());
      if (st.country) p.set("country", st.country);
      if (st.need) p.set("need", st.need);
      const qs = p.toString();
      history.replaceState(null, "", "#" + (cat ? "/c/" + cat : "/") + (qs ? "?" + qs : ""));
    }
    // Imported matches sit under the catalogue results, labelled so they cannot pass for checked records.
    function paintImported() {
      imported.replaceChildren();
      let hits = !cat && st.q.trim() && !st.need ? searchExternal(st.q, 1000) : [];
      if (st.country) hits = hits.filter(({ product }) => !(product.sold_in && product.sold_in.length) || product.sold_in.includes(st.country));
      hits = hits.slice(0, 20);
      imported.hidden = !hits.length;
      if (!hits.length) return false;
      const digits = digitsOf(st.q);
      imported.append(
        h("h2", { id: "imported-title", text: "Imported, not checked" }),
        h("p", { class: "imported-group__note", text: "From other open projects, under their own licences. Nobody at ShelfLib has checked these." }),
        h("ul", { class: "rows-list" }, hits.map(({ product: r }) => h("li", null,
          h("a", { class: "row row--imported", href: "#/x/" + r.barcode.gtin14 },
            box(r),
            h("span", null,
              h("span", { class: "row__name" }, digits ? r.name : marked(r.name, st.q)),
              h("span", { class: "row__brand" }, r.brand || h("span", { class: "dash", text: "No brand" }),
                h("span", { class: "bc-inline", text: " · " + r.source }))),
            h("span", { class: "row__size" }, sizeLabel(r) || r.quantity || h("span", { class: "dash", text: "–" })),
            h("span", { class: "row__bc" }, digits ? marked(r.barcode.code, digits) : r.barcode.code),
            h("span", { class: "row__cell row__cell--dept", text: r.source }),
            h("span", { class: "row__status" }, h("span", { class: "tag", text: "Imported" })))))));
      return true;
    }
    // A full, valid barcode that no product has: say so, and offer the two ways to fix it.
    function paintScan(rows) {
      scanBox.replaceChildren();
      const code = digitsOf(st.q);
      if (!code || barcodeProblem(code) || rows.some((r) => r.score === 100)) return false;
      if (lookup(code)) return false; // known, but filtered out of this department
      scanBox.append(h("div", { class: "scan-result" },
        h("p", null, h("strong", { text: code }), ` is a valid ${GTIN_TYPES[code.length]} barcode, but no product in ShelfLib has it yet.`),
        h("a", { class: "btn btn--primary btn--sm", href: "#/contribute/barcode?code=" + code }, "Add it to a product"),
        h("a", { class: "btn btn--sm", href: "#/contribute/product?barcode=" + code }, "Add a new product")));
      return true;
    }
    function reset() {
      Object.assign(st, { q: "", country: "", need: "", shown: PAGE_SIZE });
      input.value = ""; select.value = "";
      paint(); input.focus();
    }
    input.addEventListener("input", () => { st.q = input.value; st.shown = PAGE_SIZE; paint(); });
    input.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      const found = lookup(input.value);
      if (found) { e.preventDefault(); location.hash = "#/p/" + found.slug; return; }
      const code = digitsOf(input.value);
      const ext = code && !barcodeProblem(code) && db.extByGtin.get(gtin14(code));
      if (ext) { e.preventDefault(); location.hash = "#/x/" + ext.barcode.gtin14; }
    });
    select.addEventListener("change", () => { st.country = select.value; st.shown = PAGE_SIZE; paint(); });
    for (const [k, chip] of Object.entries(chips)) {
      chip.addEventListener("click", () => { st.need = st.need === k ? "" : k; st.shown = PAGE_SIZE; paint(); });
    }
    clearBtn.addEventListener("click", reset);
    onExternalReady = paint;
    paint();
  }

  // Wrap the part of `text` that matches the typed query in <mark>, when it can be found as typed.
  function marked(text, q) {
    const needle = q.trim().toLowerCase();
    const i = needle ? text.toLowerCase().indexOf(needle) : -1;
    if (i < 0) return [text];
    return [text.slice(0, i), h("mark", { text: text.slice(i, i + needle.length) }), text.slice(i + needle.length)];
  }
  function rowFor(p, at, q, showDept, matchedCode) {
    const aliases = (p.aliases || []).map((a) => a.name);
    const sub = [p.brand, at > 0 && at <= aliases.length ? "also " + aliases[at - 1] : null].filter(Boolean).join(" · ");
    const code = matchedCode || (p.barcodes[0] && p.barcodes[0].code);
    const digits = digitsOf(q);
    return h("a", { class: "row", href: "#/p/" + p.slug },
      box(p),
      h("span", null,
        h("span", { class: "row__name" }, digits ? p.name : marked(p.name, q)),
        h("span", { class: "row__brand" }, sub || h("span", { class: "dash", text: "No brand" }),
          sizeLabel(p) ? h("span", { class: "bc-inline", text: " · " + sizeLabel(p) }) : null,
          code ? h("span", { class: "bc-inline", text: " · " + code }) : null)),
      h("span", { class: "row__size" }, sizeLabel(p) || h("span", { class: "dash", text: "–" })),
      h("span", { class: "row__bc" },
        code ? (digits ? marked(code, digits) : code) : h("span", { class: "tag tag--need", text: "No barcode" }),
        p.barcodes.length > 1 ? h("span", { class: "more-bc", text: `+${p.barcodes.length - 1}` }) : null),
      h("span", { class: "row__cell row__cell--dept", text: showDept ? catName(p.category) : whereText(p) }),
      h("span", { class: "row__status" }, p.verified
        ? h("span", { class: "tag tag--ok" }, icon("i-check", 14), "Checked")
        : h("span", { class: "tag", text: "Unchecked" })));
  }

  // ---------- product page ----------
  function renderProduct(view, p) {
    const base = new URL(".", location.href.split("#")[0]).href;
    const images = (p.images || []).map((img) => ({ ...img, src: localImage(img.urls && img.urls.medium) })).filter((i) => i.src);
    const code = p.barcodes[0] && p.barcodes[0].code;
    const snippets = {
      URL: code ? `${base}api/v1/barcodes/${code}.json` : `${base}api/v1/products/${p.slug}.json`,
      Python: code
        ? `import shelflib\n\nproduct = shelflib.lookup("${code}")\nproduct.name        # ${JSON.stringify(p.name)}`
        : `import shelflib\n\nproduct = shelflib.get("${p.slug}")\nproduct.name        # ${JSON.stringify(p.name)}`,
      JavaScript: code
        ? `import { lookup } from "shelflib";\n\nconst product = lookup("${code}");\nproduct.name;       // ${JSON.stringify(p.name)}`
        : `import { get } from "shelflib";\n\nconst product = get("${p.slug}");\nproduct.name;       // ${JSON.stringify(p.name)}`,
    };
    const codeEl = h("code", { id: "product-code", text: snippets.URL });
    const tabs = h("div", { class: "tabs", role: "tablist", "aria-label": "Language" },
      Object.keys(snippets).map((name, i) => h("button", {
        type: "button", role: "tab", "aria-selected": String(i === 0), "aria-controls": "product-code", tabindex: i === 0 ? "0" : "-1", text: name,
        onclick: (e) => selectTab(e.currentTarget),
        onkeydown: (e) => {
          if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
          const all = [...tabs.children], next = all[(all.indexOf(e.currentTarget) + (e.key === "ArrowRight" ? 1 : all.length - 1)) % all.length];
          selectTab(next); next.focus();
        },
      })));
    function selectTab(btn) {
      for (const b of tabs.children) { b.setAttribute("aria-selected", String(b === btn)); b.tabIndex = b === btn ? 0 : -1; }
      codeEl.textContent = snippets[btn.textContent];
    }
    const clean = { ...p }; delete clean._search;

    const fact = (label, node) => node ? [h("dt", { text: label }), h("dd", null, node)] : [];
    const pills = (items) => items && items.length ? h("div", { class: "pills" }, items.map((x) => h("span", { class: "pill", text: x }))) : null;
    const dept = db.cats.get(p.category) || { name: p.category, group: "" };

    view.append(h("div", { class: "page product" },
      h("article", null,
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" },
          h("a", { href: "#/", text: "Catalogue" }), h("span", { "aria-hidden": "true", text: "/" }),
          h("a", { href: "#/c/" + p.category, text: dept.name })),
        h("div", { class: "shelf-label" },
          h("div", { class: "shelf-label__band" }, h("span", { text: `ShelfLib · ${dept.group}` }), h("span", { text: p.slug })),
          h("div", { class: "shelf-label__body" },
            box(p, "box--lg"),
            h("div", null,
              h("h1", { text: p.name }),
              h("p", { class: "shelf-label__brand", text: [p.brand, p.manufacturer && p.manufacturer !== p.brand ? `made by ${p.manufacturer}` : null].filter(Boolean).join(", ") || "Unbranded" })),
            h("div", { class: "shelf-label__size" },
              h("b", { text: sizeLabel(p) || "–" }),
              h("span", { text: sizeLabel(p) ? (p.pack_count ? "multipack" : "net quantity") : "size not recorded" }))),
          h("div", { class: "shelf-label__codes" },
            p.barcodes.length
              ? [...p.barcodes.map((b) => barcodeBlock(b.code)),
                 h("a", { class: "btn btn--quiet btn--sm", href: "#/contribute/barcode/" + p.slug }, icon("i-plus", 16), "Add another barcode")]
              : h("div", { class: "no-barcode" },
                  h("span", { class: "no-barcode__bars", "aria-hidden": "true" }),
                  h("div", null,
                    h("p", null, h("strong", { text: "No barcode yet" }),
                      `Without one, shops cannot scan ${p.name}. If you have a pack, copy the number under its bars.`),
                    h("a", { class: "btn btn--primary btn--sm", href: "#/contribute/barcode/" + p.slug }, "Add the barcode"))))),
        p.description ? h("p", { class: "dish__desc product__desc", text: p.description }) : null,
        h("dl", { class: "facts" },
          fact("Brand", p.brand),
          fact("Manufacturer", p.manufacturer),
          fact("Size", sizeLabel(p) ? h("span", { class: "num", text: sizeLabel(p) }) : null),
          fact("Barcodes", p.barcodes.length ? h("ul", { class: "bc-list" }, p.barcodes.map((b) =>
            h("li", null, h("span", { class: "bc", text: b.code }), h("small", { text: b.type })))) : null),
          fact("Department", h("a", { href: "#/c/" + p.category, text: dept.name })),
          fact("Sold in", whereText(p)),
          fact("Other names", pills((p.aliases || []).map((a) => a.name + (a.language ? ` (${a.language})` : "")))),
          fact("Tags", pills(p.tags))),

        h("h2", { text: images.length > 1 ? "Pack photos" : "Pack photo" }),
        images.length
          ? h("div", { class: "photos" }, images.map((img) => h("figure", null,
              h("img", { src: img.src, alt: img.alt || p.name, loading: "lazy", decoding: "async" }),
              h("figcaption", { text: `${img.kind === "photo" ? "Photo" : "Illustration"} by ${img.credit}. ${img.license === "CC0-1.0" ? "CC0" : "Public domain"}.` }))))
          : h("div", { class: "photo-slot" },
              box(null),
              h("div", null,
                h("p", null, h("strong", { text: "This shelf space is empty" }),
                  `No one has photographed a pack of ${p.name} yet. A straight-on photo of the front helps shopkeepers spot it at a glance.`),
                h("a", { class: "btn btn--primary", href: "#/contribute/photo/" + p.slug }, "Add a photo"))),

        h("h2", { text: "Use it in your app" }),
        h("div", { class: "code" },
          h("div", { class: "code__bar" }, tabs, h("button", { class: "code__copy", type: "button", "data-copy": "#product-code", text: "Copy" })),
          h("pre", { tabindex: "0" }, codeEl)),
        h("details", { class: "raw" },
          h("summary", { text: "The full record as JSON" }),
          h("div", { class: "code" },
            h("div", { class: "code__bar" }, h("span", { text: `api/v1/products/${p.slug}.json` }),
              h("button", { class: "code__copy", type: "button", "data-copy": "#product-json", text: "Copy" })),
            h("pre", { tabindex: "0" }, h("code", { id: "product-json", text: JSON.stringify(clean, null, 2) }))))),

      h("aside", { class: "rail", "aria-label": "About this record" },
        h("div", { class: "rail__box" },
          h("h2", { class: "rail__title", text: hasBarcode(p) && hasPhoto(p) && p.verified ? "This record is complete" : "Help finish this record" }),
          h("ul", { class: "todo" },
            todo(hasBarcode(p), hasBarcode(p) ? "Has a barcode" : "No barcode yet", hasBarcode(p) ? "Another printing? " : "Have a pack? ",
              "#/contribute/barcode/" + p.slug, hasBarcode(p) ? "Add it" : "Add the barcode"),
            todo(hasPhoto(p), hasPhoto(p) ? "Has a pack photo" : "No photo yet", hasPhoto(p) ? "Better ones are welcome. " : null,
              "#/contribute/photo/" + p.slug, hasPhoto(p) ? "Add another" : "Add a photo"),
            todo(p.verified, p.verified ? "Checked against a real pack" : "Not yet checked", p.verified ? "Spotted a mistake? " : "Have the pack in hand? ",
              "#/contribute/check/" + p.slug, p.verified ? "Report it" : "Check it"))),
        h("div", { class: "rail__links" },
          h("a", { href: `${db.repo}/blob/${BRANCH}/data/products/${p.slug}.yaml`, rel: "noopener" }, "Source file on GitHub", icon("i-out", 16)),
          h("a", { href: `${db.repo}/edit/${BRANCH}/data/products/${p.slug}.yaml`, rel: "noopener" }, "Edit it yourself", icon("i-out", 16)),
          h("a", { href: `api/v1/products/${p.slug}.json` }, "Raw JSON", icon("i-out", 16))))));
  }
  const todo = (done, title, lead, href, linkText) =>
    h("li", { class: done ? "done" : "" }, h("span", { class: "dot" }, done ? icon("i-check", 12) : null),
      h("span", null, h("strong", { text: title }), lead, h("a", { href, text: linkText })));

  // ---------- form helpers ----------
  // Tidy text the way the repo checks expect: NFC, one line, no invisible characters.
  const cleanText = (s) => String(s ?? "").normalize("NFC").replace(/[\p{Cc}\p{Cf}\p{Co}\p{Cs}]/gu, " ").replace(/\s+/g, " ").trim();
  // Mirrors text_problems in tools/common.py, in words a contributor can act on.
  function textProblem(s) {
    if (/[<>]/.test(s)) return "Remove the angle brackets (< and >).";
    if (/\b(javascript|vbscript|data)\s*:/i.test(s)) return "Remove “data:” or “javascript:” from the text.";
    if (/\{\{|\}\}|\{%|%\}|\$\{/.test(s)) return "Remove the curly-brace code, such as {{ or ${.";
    if (/&#?[a-z0-9]+;/i.test(s)) return "Write the character itself instead of a code like &amp;.";
    if (/^[=+\-@]/.test(s)) return "It cannot start with =, +, - or @.";
    return "";
  }
  function setMsg(input, message, node, good) {
    const field = input.closest(".field");
    const ids = (input.getAttribute("aria-describedby") || "").split(" ");
    const msg = document.getElementById(ids.find((id) => id.endsWith("-msg")) || "");
    if (!msg) return;
    const target = msg.classList.contains("field__msg--count") ? msg.firstElementChild : msg;
    const text = message || good || "";
    target.replaceChildren(...(text ? [text, node ? " " : "", node || ""] : []));
    if (field) field.classList.toggle("is-bad", !!message);
    if (message) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
  }
  const splitList = (value) => [...new Set(String(value).split(",").map(cleanText).filter(Boolean))];
  const productLabel = (p) => p.name + (sizeLabel(p) ? `, ${sizeLabel(p)}` : "");

  // A text box that collects several picks as removable tokens.
  function tokenField({ input, box: tokens, resolve, label, max, missing, cls = "" }) {
    const picked = new Map();
    function paint() {
      tokens.replaceChildren(...[...picked].map(([value, text]) => h("button", {
        class: "token " + cls, type: "button", "aria-label": `Remove ${text}`,
        onclick: () => { picked.delete(value); paint(); input.focus(); api.onchange(); },
      }, text, icon("i-close", 16))));
    }
    function tryAdd(strict) {
      const typed = cleanText(input.value);
      if (!typed) { setMsg(input, ""); return; }
      const value = resolve(typed, strict);
      if (!value) { if (strict) setMsg(input, missing(typed)); return; }
      if (picked.size >= max && !picked.has(value)) { setMsg(input, `That is the limit: ${max}.`); return; }
      picked.set(value, label(value));
      input.value = ""; setMsg(input, ""); paint(); api.onchange();
    }
    input.addEventListener("input", () => tryAdd(false));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); tryAdd(true); } });
    input.addEventListener("blur", () => tryAdd(true));
    const api = {
      values: () => [...picked.keys()],
      set: (values) => { picked.clear(); for (const v of values) picked.set(v, label(v)); paint(); },
      onchange: () => {},
    };
    return api;
  }
  const countryByName = new Map();
  function resolveCountry(typed, strict) {
    if (!countryByName.size) for (const c of COUNTRY_CODES) countryByName.set(normalise(countryName(c)), c);
    const key = normalise(typed);
    if (countryByName.has(key)) return countryByName.get(key);
    if (/^[a-z]{2}$/.test(key) && strict && COUNTRY_CODES.includes(key.toUpperCase())) return key.toUpperCase();
    if (!strict) return null;
    const starts = [...countryByName].filter(([name]) => name.startsWith(key));
    return starts.length === 1 ? starts[0][1] : null;
  }
  function resolveProduct(typed, strict) {
    const key = normalise(typed);
    if (!key) return null;
    const exact = db.products.find((p) => normalise(productLabel(p)) === key || p._search.includes(key));
    if (exact) return exact.slug;
    const byCode = lookup(typed);
    if (byCode) return byCode.slug;
    if (!strict) return null;
    const hits = search(typed);
    return hits.length === 1 || (hits[0] && hits[0].score >= 80 && (!hits[1] || hits[1].score < 80)) ? hits[0].product.slug : null;
  }

  // YAML scalars: plain when obviously safe, otherwise JSON-quoted (valid YAML double-quoted).
  const yamlStr = (s) =>
    /^[A-Za-z][A-Za-z0-9 ,.'()/&-]*$/.test(s) && !/^(true|false|null|yes|no|on|off|y|n)$/i.test(s) ? s : JSON.stringify(s);
  function toYaml(rec) {
    const out = [`name: ${yamlStr(rec.name)}`];
    if (rec.brand) out.push(`brand: ${yamlStr(rec.brand)}`);
    out.push(`category: ${rec.category || "# choose one"}`);
    if (rec.size) out.push("size:", `  amount: ${rec.size.amount}`, `  unit: ${rec.size.unit}`);
    if (rec.pack_count) out.push(`pack_count: ${rec.pack_count}`);
    out.push(rec.barcodes.length ? "barcodes:" : "barcodes: []");
    for (const c of rec.barcodes) out.push(`- ${JSON.stringify(c)}`); // always quoted: leading zeros matter
    if (rec.aliases.length) {
      out.push("aliases:");
      for (const a of rec.aliases) { out.push(`- name: ${yamlStr(a.name)}`); if (a.language) out.push(`  language: ${yamlStr(a.language)}`); }
    }
    const list = (key, items, fmt = yamlStr) => { if (items.length) { out.push(key + ":"); for (const x of items) out.push("- " + fmt(x)); } };
    list("sold_in", rec.sold_in, (x) => x);
    if (rec.description) out.push(`description: ${yamlStr(rec.description)}`);
    list("tags", rec.tags, (x) => x);
    out.push("images: []", "verified: false");
    return out.join("\n") + "\n";
  }
  // Mirrors the slugs in data/products: name words, then the size, e.g. gino-tomato-paste-70g.
  function slugFor(name, size) {
    const suffix = size ? "-" + (String(size.amount).replace(".", "-") + size.unit).toLowerCase() : "";
    let base = normalise(name).replace(/ /g, "-");
    const room = 60 - suffix.length;
    if (base.length > room) base = base.slice(0, room).replace(/-[^-]*$/, "") || base.slice(0, room);
    return base ? base + suffix : "";
  }

  function handOff(form, panel, link, url) {
    link.href = url;
    window.open(url, "_blank", "noopener");
    form.hidden = true;
    panel.hidden = false;
    panel.focus({ preventScroll: true });
    panel.scrollIntoView({ block: "start", behavior: "smooth" });
  }
  function focusFirstBad(form) {
    const bad = $('[aria-invalid="true"]', form);
    if (bad) { bad.focus(); bad.scrollIntoView({ block: "center", behavior: "smooth" }); }
  }
  // A single-product picker used by the barcode, photo and check forms.
  function productPicker(input, onpick) {
    let slug = null;
    const check = (strict) => {
      const typed = cleanText(input.value);
      const found = typed ? resolveProduct(typed, strict) : null;
      if (found) {
        slug = found;
        if (strict) input.value = productLabel(db.bySlug.get(found));
        setMsg(input, "");
      } else {
        slug = null;
        if (strict && typed) setMsg(input, `“${typed}” is not in ShelfLib yet.`, h("a", { href: "#/contribute/product?name=" + encodeURIComponent(typed), text: "Add it first" }));
        else if (!typed && strict) setMsg(input, "");
      }
      if (onpick) onpick(slug);
    };
    input.addEventListener("input", () => check(false));
    input.addEventListener("blur", () => check(true));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); check(true); } });
    return {
      get slug() { return slug; },
      set(value) { slug = db.bySlug.has(value) ? value : null; input.value = slug ? productLabel(db.bySlug.get(slug)) : ""; setMsg(input, ""); if (onpick) onpick(slug); },
      require() { check(true); if (!slug && !cleanText(input.value)) setMsg(input, "Choose a product from the list."); return slug; },
    };
  }

  // ---------- add a product ----------
  const DRAFT_KEY = "shelflib-draft-product";
  let productForm = null;
  function initProductForm() {
    const form = $("#product-form");
    const el = (id) => $("#n-" + id);
    const aliasBox = el("aliases");
    const aliasMsg = h("p", { class: "field__msg", id: "n-aliases-msg", "aria-live": "polite" });
    aliasBox.after(aliasMsg);
    const touched = new Set();

    function addAlias(name = "", language = "", focus = false) {
      if (aliasBox.children.length >= 20) return;
      const n = aliasBox.children.length + 1;
      const row = h("div", { class: "alias-row" },
        h("input", { class: "input", type: "text", maxlength: "80", autocomplete: "off", placeholder: "Other name", "aria-label": `Other name ${n}`, value: name }),
        h("input", { class: "input", type: "text", maxlength: "40", autocomplete: "off", placeholder: "Language (optional)", "aria-label": `Language of other name ${n}`, value: language }),
        h("button", { class: "icon-btn", type: "button", "aria-label": `Remove other name ${n}`, onclick: () => { row.remove(); update(); } }, icon("i-close", 18)));
      aliasBox.append(row);
      if (focus) row.firstElementChild.focus();
    }
    $("#n-alias-add").addEventListener("click", () => addAlias("", "", true));

    const countries = tokenField({
      input: el("country"), box: $("#n-country-tokens"), resolve: resolveCountry, label: countryName, max: 60,
      missing: (t) => `No country called “${t}”. Pick one from the list.`,
    });
    let codeError = "";
    const barcodes = tokenField({
      input: el("barcode"), box: $("#n-barcode-tokens"), max: 10, cls: "token--code", label: (c) => c,
      resolve: (typed, strict) => {
        const code = digitsOf(typed);
        // While typing, only take a complete, valid number; on Enter or leaving, explain problems.
        const problem = barcodeProblem(typed);
        if (problem) { codeError = strict ? problem : ""; return null; }
        const owner = db.byGtin.get(gtin14(code));
        if (owner) { codeError = `${code} is already on ${productLabel(owner)}.`; return null; }
        if (!strict && code.length < 13 && code.length !== 8 && code.length !== 12) return null;
        codeError = "";
        return code;
      },
      missing: () => codeError || "That is not a product barcode.",
    });
    countries.onchange = barcodes.onchange = () => update();

    function read() {
      const errors = new Map();
      const name = cleanText(el("name").value);
      const brand = cleanText(el("brand").value);
      const amountRaw = el("amount").value.trim();
      const amount = amountRaw === "" ? null : Number(amountRaw);
      const unit = UNITS.includes(el("unit").value) ? el("unit").value : "g";
      const packRaw = el("pack").value.trim();
      const pack = packRaw === "" ? null : Number(packRaw);
      const size = amount != null && Number.isFinite(amount) && amount > 0 ? { amount, unit } : null;
      if (amountRaw !== "" && !size) errors.set("amount", "Enter the amount as a number above 0, such as 70 or 1.5.");
      else if (amount > 100000) errors.set("amount", "That amount is too large. Check the unit.");
      else if (pack != null && (!Number.isInteger(pack) || pack < 2 || pack > 1000)) errors.set("amount", "Items in a multipack must be a whole number from 2 to 1000.");
      else if (pack != null && !size) errors.set("amount", "Enter the size of one item before the multipack count.");

      const slug = slugFor(name, size);
      let nameNode = null;
      if (!name) errors.set("name", "Enter the product name.");
      else if (name.length < 2) errors.set("name", "The name needs at least 2 characters.");
      else if (textProblem(name)) errors.set("name", textProblem(name));
      else if (!slug) errors.set("name", "Write the name in Latin letters. Other scripts can go under Other names.");
      else if (db.bySlug.has(slug)) {
        const same = db.bySlug.get(slug);
        errors.set("name", `${productLabel(same)} is already in ShelfLib.`);
        nameNode = h("a", { href: "#/p/" + same.slug, text: "Open it" });
      }
      if (brand && textProblem(brand)) errors.set("brand", textProblem(brand));

      const category = el("category").value;
      if (!db.cats.has(category)) errors.set("category", "Choose the department it belongs in.");

      const aliases = [];
      let aliasError = "";
      for (const row of aliasBox.children) {
        const [n, l] = $$("input", row).map((i) => cleanText(i.value));
        if (!n) { if (l) aliasError = "Enter the name that goes with each language, or remove the row."; continue; }
        const problem = textProblem(n) || textProblem(l) || (l && l.length < 2 ? "Write the language in full, such as Yoruba." : "");
        if (problem) aliasError = problem;
        if (n === name) { aliasError = "An other name cannot be the same as the main name."; continue; }
        if (!aliases.some((a) => a.name === n)) aliases.push(l ? { name: n, language: l } : { name: n });
      }
      if (aliasError) errors.set("aliases", aliasError);

      const description = cleanText(el("description").value);
      if (description.length > 300) errors.set("description", "Shorten it to 300 characters or fewer.");
      else if (textProblem(description)) errors.set("description", textProblem(description));

      const tags = [...new Set(splitList(el("tags").value).map((t) => normalise(t).replace(/ /g, "-")).filter(Boolean))];
      if (tags.length > 10) errors.set("tags", "Use 10 tags at most.");
      else if (tags.some((t) => t.length > 30)) errors.set("tags", "Keep each tag under 30 characters.");

      const record = {
        name, brand, category, size, pack_count: size && pack ? pack : null, barcodes: barcodes.values(),
        aliases, sold_in: countries.values(), description, tags,
      };
      return { record, slug, errors, nameNode };
    }

    function update(showAll = false) {
      const { record, slug, errors, nameNode } = read();
      const show = (key) => showAll || touched.has(key);
      setMsg(el("name"), show("name") || nameNode ? errors.get("name") || "" : "", nameNode);
      if (!errors.has("name") && record.name) {
        const near = search(record.name).filter((x) => x.score >= 60).slice(0, 3).map((x) => x.product);
        const msg = $("#n-name-msg");
        if (near.length) msg.replaceChildren("Similar in ShelfLib: ", ...near.flatMap((p, i) => [i ? ", " : "", h("a", { href: "#/p/" + p.slug, text: productLabel(p) })]), ". A different size is a different record, so carry on if yours is not one of these.");
      }
      setMsg(el("brand"), errors.get("brand") || "");
      setMsg(el("category"), show("category") ? errors.get("category") || "" : "");
      setMsg(el("amount"), errors.get("amount") || "");
      aliasMsg.textContent = show("aliases") ? errors.get("aliases") || "" : "";
      aliasMsg.classList.toggle("is-bad", !!aliasMsg.textContent);
      setMsg(el("description"), errors.get("description") || "");
      $("#n-description-count").textContent = `${cleanText(el("description").value).length} / 300`;
      setMsg(el("tags"), show("tags") ? errors.get("tags") || "" : "");

      $("#pv-name").textContent = record.name || "Your product";
      $("#pv-size").textContent = sizeLabel(record);
      $("#pv-brand").textContent = record.brand || "";
      $("#pv-dept").textContent = db.cats.has(record.category) ? catName(record.category) : "Department";
      $("#pv-barcode").replaceChildren(...(record.barcodes[0] ? [barcodeBlock(record.barcodes[0])] : []));
      $("#pv-file").textContent = `data/products/${slug || "your-product"}.yaml`;
      $("#pv-yaml").textContent = toYaml({ ...record, name: record.name || "Your product" });
      saveDraft(record);
      return { record, slug, errors };
    }
    function saveDraft(record) {
      try {
        const empty = !record.name && !record.category && !record.description && !record.aliases.length && !record.barcodes.length;
        if (empty) localStorage.removeItem(DRAFT_KEY);
        else localStorage.setItem(DRAFT_KEY, JSON.stringify({ ...record, tagsRaw: el("tags").value, packRaw: el("pack").value }));
      } catch (e) { /* drafts are a convenience only */ }
    }
    function fill(d) {
      el("name").value = typeof d.name === "string" ? d.name : "";
      el("brand").value = typeof d.brand === "string" ? d.brand : "";
      el("category").value = db.cats.has(d.category) ? d.category : "";
      if (d.size && Number(d.size.amount) > 0) { el("amount").value = String(Number(d.size.amount)); el("unit").value = UNITS.includes(d.size.unit) ? d.size.unit : "g"; }
      el("pack").value = /^[0-9]{1,4}$/.test(String(d.packRaw || "")) ? d.packRaw : "";
      aliasBox.replaceChildren();
      for (const a of Array.isArray(d.aliases) ? d.aliases : []) if (a && typeof a.name === "string") addAlias(a.name, typeof a.language === "string" ? a.language : "");
      countries.set((d.sold_in || []).filter((c) => COUNTRY_CODES.includes(c)));
      barcodes.set((d.barcodes || []).filter((c) => !barcodeProblem(c) && !db.byGtin.has(gtin14(c))));
      el("description").value = typeof d.description === "string" ? d.description : "";
      el("tags").value = typeof d.tagsRaw === "string" ? d.tagsRaw : "";
    }

    form.addEventListener("input", () => update());
    form.addEventListener("focusout", (e) => {
      const key = (e.target.id || "").replace(/^n-/, "") || (e.target.closest("#n-aliases") ? "aliases" : "");
      if (key) { touched.add(key); update(); }
    });
    form.addEventListener("reset", () => setTimeout(() => {
      touched.clear(); aliasBox.replaceChildren(); countries.set([]); barcodes.set([]); update(); el("name").focus();
    }));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (cleanText(el("barcode").value)) { el("barcode").dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" })); if (el("barcode").getAttribute("aria-invalid")) { el("barcode").focus(); return; } }
      const { record, slug, errors } = update(true);
      if (errors.size) { focusFirstBad(form); if (errors.has("aliases") && errors.size === 1) aliasBox.querySelector("input").focus(); return; }
      const url = `${db.repo}/new/${BRANCH}/data/products?filename=${encodeURIComponent(slug + ".yaml")}&value=${encodeURIComponent(toYaml(record))}`;
      try { localStorage.removeItem(DRAFT_KEY); } catch (err) { /* nothing to clear */ }
      handOff(form, $("#product-handoff"), $("#product-handoff-link"), url);
    });
    $("#product-again").addEventListener("click", () => { $("#product-handoff").hidden = true; form.hidden = false; form.reset(); });

    try { const d = JSON.parse(localStorage.getItem(DRAFT_KEY) || "null"); if (d && typeof d === "object") fill(d); } catch (e) { /* ignore a broken draft */ }
    update();
    productForm = {
      form,
      prefill: (name, code) => {
        if (name && !el("name").value) { el("name").value = name; touched.add("name"); }
        const owner = code && db.byGtin.get(gtin14(code));
        if (owner) setMsg(el("barcode"), `${code} is already on ${productLabel(owner)}.`, h("a", { href: "#/p/" + owner.slug, text: "Open it" }));
        else if (code && !barcodeProblem(code)) barcodes.set([...new Set([...barcodes.values(), code])]);
        update();
      },
    };
  }

  // ---------- add a barcode ----------
  let barcodePicker = null, photoPicker = null, checkPicker = null;
  function initBarcodeForm() {
    const form = $("#barcode-form");
    const codeInput = $("#b-code");
    const paintPreview = () => {
      const p = barcodePicker && barcodePicker.slug ? db.bySlug.get(barcodePicker.slug) : null;
      $("#bp-name").textContent = p ? p.name : "Product";
      $("#bp-size").textContent = p ? sizeLabel(p) : "";
      $("#bp-slug").textContent = p ? p.slug : "choose a product";
      const code = digitsOf(codeInput.value);
      $("#bp-barcode").replaceChildren(...(code && !barcodeProblem(code) ? [barcodeBlock(code)] : []));
    };
    barcodePicker = productPicker($("#b-product"), () => { checkCode(false); paintPreview(); });
    function checkCode(strict) {
      const typed = codeInput.value;
      const code = digitsOf(typed);
      let problem = barcodeProblem(typed);
      if (!strict && problem && code && code.length < 13) problem = ""; // still typing
      if (!problem && code) {
        const owner = db.byGtin.get(gtin14(code));
        if (owner && owner.slug === (barcodePicker && barcodePicker.slug)) problem = "This barcode is already on this product.";
        else if (owner) problem = `This barcode already belongs to ${productLabel(owner)}.`;
      }
      const good = !problem && code && checkDigitOk(code) ? `${code.length} digits, ${GTIN_TYPES[code.length]}, check digit correct.` : "";
      setMsg(codeInput, problem, problem && /already belongs/.test(problem) ? h("a", { href: "#/p/" + db.byGtin.get(gtin14(code)).slug, text: "Open it" }) : null, good);
      paintPreview();
      return !problem;
    }
    codeInput.addEventListener("input", () => checkCode(false));
    codeInput.addEventListener("blur", () => { if (codeInput.value.trim()) checkCode(true); });
    codeInput.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); checkCode(true); } });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const slug = barcodePicker.require();
      const ok = checkCode(true);
      if (!slug || !ok) { focusFirstBad(form); return; }
      const p = db.bySlug.get(slug);
      const code = digitsOf(codeInput.value);
      const q = new URLSearchParams({ template: "add-barcode.yml", title: `Barcode: ${productLabel(p)}`, product: slug, barcode: code });
      handOff(form, $("#barcode-handoff"), $("#barcode-handoff-link"), `${db.repo}/issues/new?${q}`);
    });
    $("#barcode-again").addEventListener("click", () => {
      $("#barcode-handoff").hidden = true; form.hidden = false; barcodePicker.set(null); codeInput.value = ""; setMsg(codeInput, ""); paintPreview(); $("#b-product").focus();
    });
    paintPreview();
    return { setCode: (code) => { codeInput.value = code; checkCode(true); }, paint: paintPreview };
  }
  let barcodeForm = null;

  // ---------- add a photo ----------
  function initPhotoForm() {
    const form = $("#photo-form");
    photoPicker = productPicker($("#p-product"));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const slug = photoPicker.require();
      const credit = cleanText($("#p-credit").value);
      const alt = cleanText($("#p-alt").value);
      setMsg($("#p-credit"), !credit ? "Enter the name to credit." : credit.length < 2 ? "The credit needs at least 2 characters." : textProblem(credit));
      setMsg($("#p-alt"), textProblem(alt));
      if ($('[aria-invalid="true"]', form)) { focusFirstBad(form); return; }
      const p = db.bySlug.get(slug);
      const q = new URLSearchParams({
        template: "add-photo.yml", title: `Photo: ${productLabel(p)}`, product: slug,
        kind: form.elements.kind.value, license: "CC0-1.0", credit,
      });
      if (alt) q.set("alt", alt);
      handOff(form, $("#photo-handoff"), $("#photo-handoff-link"), `${db.repo}/issues/new?${q}`);
    });
    for (const id of ["#p-credit", "#p-alt"]) $(id).addEventListener("input", (e) => setMsg(e.target, ""));
    $("#photo-again").addEventListener("click", () => {
      $("#photo-handoff").hidden = true; form.hidden = false; photoPicker.set(null); $("#p-alt").value = ""; $("#p-product").focus();
    });
  }

  // ---------- check a record ----------
  function initCheckForm() {
    const form = $("#check-form");
    const rec = $("#c-record");
    checkPicker = productPicker($("#c-product"), (slug) => {
      const p = slug && db.bySlug.get(slug);
      rec.hidden = !p;
      if (!p) return;
      const line = (label, value) => value ? h("p", null, label + ": ", h("span", { text: value })) : null;
      rec.replaceChildren(
        h("b", { text: p.name }),
        line("Brand", p.brand),
        line("Size", sizeLabel(p)),
        line("Barcodes", p.barcodes.map((b) => b.code).join(", ") || "none yet"),
        line("Department", catName(p.category)),
        line("Sold in", whereText(p)),
        line("Other names", (p.aliases || []).map((a) => a.name).join(", ")),
        h("p", null, h("a", { href: "#/p/" + p.slug, text: "Open the full record" })));
    });
    const changing = () => form.elements.verdict.value === "change";
    form.addEventListener("change", () => { $("#c-change-field").hidden = !changing(); });
    $("#c-change").addEventListener("input", (e) => setMsg(e.target, ""));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const slug = checkPicker.require();
      const change = $("#c-change").value.normalize("NFC").trim();
      setMsg($("#c-change"), changing() && change.length < 5 ? "Say what should change, so the maintainer can act on it." : "");
      if ($('[aria-invalid="true"]', form)) { focusFirstBad(form); return; }
      const p = db.bySlug.get(slug);
      const q = new URLSearchParams({
        template: "check-record.yml", title: `${changing() ? "Correction" : "Checked"}: ${productLabel(p)}`, product: slug,
        verdict: changing() ? "Something needs changing" : "It matches the pack",
      });
      if (changing()) q.set("changes", change);
      const know = cleanText($("#c-know").value);
      if (know) q.set("knowledge", know);
      handOff(form, $("#check-handoff"), $("#check-handoff-link"), `${db.repo}/issues/new?${q}`);
    });
    $("#check-again").addEventListener("click", () => {
      $("#check-handoff").hidden = true; form.hidden = false; checkPicker.set(null); $("#c-change").value = ""; $("#c-product").focus();
    });
  }

  function enterForm(key, arg, query) {
    const code = digitsOf(query.get("code") || query.get("barcode") || "");
    if (key === "/contribute/product") {
      $("#product-handoff").hidden = true; productForm.form.hidden = false;
      productForm.prefill(cleanText(query.get("name") || "").slice(0, 100), code && code.length <= 14 ? code : null);
    }
    if (key === "/contribute/barcode") {
      $("#barcode-handoff").hidden = true; $("#barcode-form").hidden = false;
      if (arg) barcodePicker.set(arg);
      if (code && code.length <= 14) barcodeForm.setCode(code);
      barcodeForm.paint();
    }
    if (key === "/contribute/photo") { $("#photo-handoff").hidden = true; $("#photo-form").hidden = false; if (arg) photoPicker.set(arg); }
    if (key === "/contribute/check") { $("#check-handoff").hidden = true; $("#check-form").hidden = false; if (arg) checkPicker.set(arg); }
  }

  // ---------- search palette ----------
  const PAGES = [
    ["Add a barcode", "Contribute", "#/contribute/barcode"],
    ["Add a photo", "Contribute", "#/contribute/photo"],
    ["Add a product", "Contribute", "#/contribute/product"],
    ["Check a record", "Contribute", "#/contribute/check"],
    ["Quickstart", "Developers", "#/docs/quickstart"],
    ["API reference", "Developers", "#/docs/api"],
    ["Credits", "About", "#/credits"],
  ];
  function initPalette() {
    const dialog = $("#palette"), input = $("#palette-input"), list = $("#palette-list");
    let options = [], active = 0;
    const isMac = /Mac|iPhone|iPad/.test(navigator.platform || "");
    $("#search-key").textContent = isMac ? "⌘K" : "Ctrl K";

    function open() {
      if (dialog.open) return;
      input.value = ""; paint(); dialog.showModal(); input.focus();
    }
    function go(href) { dialog.close(); location.hash = href; }
    function paint() {
      const q = input.value.trim();
      const digits = digitsOf(q);
      const kids = []; options = [];
      const add = (href, node) => { node.id = "pal-" + options.length; node.addEventListener("click", () => go(href)); options.push({ href, node }); kids.push(node); };
      const group = (text) => kids.push(h("li", { class: "palette__label", role: "presentation", text }));
      if (q) {
        const hits = search(q).slice(0, 8);
        if (hits.length) group(digits ? "Barcodes" : "Products");
        for (const { product: p, at, code } of hits) {
          add("#/p/" + p.slug, h("li", { class: "palette__opt", role: "option" }, box(p),
            h("span", { class: "palette__main" }, h("b", { text: p.name }),
              h("span", { text: code ? code : at > 0 && p.aliases && p.aliases[at - 1] ? "Also called " + p.aliases[at - 1].name : (p.brand || catName(p.category)) })),
            h("span", { class: "palette__side num", text: sizeLabel(p) })));
        }
        const extHits = searchExternal(q, 5);
        if (extHits.length) group("Imported, not checked");
        for (const { product: r } of extHits) {
          add("#/x/" + r.barcode.gtin14, h("li", { class: "palette__opt", role: "option" }, box(r),
            h("span", { class: "palette__main" }, h("b", { text: r.name }),
              h("span", { text: digits ? r.barcode.code : r.brand || r.barcode.code })),
            h("span", { class: "palette__side", text: r.source })));
        }
        const exact = hits.some((x) => x.score >= 100) || extHits.some((x) => x.score >= 100);
        const pages = digits ? [] : PAGES.filter(([title]) => normalise(title).includes(normalise(q)));
        const offerCode = !exact && digits && !barcodeProblem(digits);
        if (pages.length || offerCode || (!exact && !digits)) group(hits.length ? "More" : digits ? "No product has this barcode yet" : "Nothing called that yet");
        if (offerCode) {
          add("#/b/" + digits, h("li", { class: "palette__opt", role: "option" },
            h("span", { class: "box" }, icon("i-plus", 18)), h("span", { class: "palette__main" }, h("b", { text: `Add barcode ${digits}` }), h("span", { text: "To a product, or as a new one" }))));
        } else if (!exact && !digits) {
          add("#/contribute/product?name=" + encodeURIComponent(q), h("li", { class: "palette__opt", role: "option" },
            h("span", { class: "box" }, icon("i-plus", 18)), h("span", { class: "palette__main" }, h("b", { text: `Add “${q}” to ShelfLib` }), h("span", { text: "It takes a few minutes" }))));
        }
        for (const [title, kind, href] of pages) add(href, pageOpt(title, kind));
      } else {
        group("Go to");
        for (const [title, kind, href] of PAGES) add(href, pageOpt(title, kind));
      }
      list.replaceChildren(...kids);
      setActive(0);
    }
    const pageOpt = (title, kind) => h("li", { class: "palette__opt", role: "option" },
      h("span", { class: "box" }, icon("i-chev", 18)), h("span", { class: "palette__main" }, h("b", { text: title })), h("span", { class: "palette__side", text: kind }));
    function setActive(i) {
      if (!options.length) { input.removeAttribute("aria-activedescendant"); return; }
      active = (i + options.length) % options.length;
      options.forEach((o, n) => o.node.setAttribute("aria-selected", String(n === active)));
      input.setAttribute("aria-activedescendant", options[active].node.id);
      options[active].node.scrollIntoView({ block: "nearest" });
    }
    input.addEventListener("input", paint);
    repaintPalette = () => { if (dialog.open) paint(); };
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") { e.preventDefault(); setActive(active + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setActive(active - 1); }
      else if (e.key === "Enter" && options[active]) { e.preventDefault(); go(options[active].href); }
    });
    list.addEventListener("mousemove", (e) => {
      const opt = e.target.closest(".palette__opt");
      const i = options.findIndex((o) => o.node === opt);
      if (i >= 0 && i !== active) setActive(i);
    });
    dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
    $("#palette-close").addEventListener("click", () => dialog.close());
    $("#search-btn").addEventListener("click", open);
    document.addEventListener("keydown", (e) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
      if ((e.key === "k" || e.key === "K") && (e.metaKey || e.ctrlKey)) { e.preventDefault(); open(); }
      else if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); open(); }
    });
  }

  // ---------- quickstart demo and docs ----------
  function initDocs() {
    const base = new URL(".", location.href.split("#")[0]).href;
    $("#api-base").textContent = base;
    $("#qs-barcode").textContent =
      "const digits = scanned.replace(/\\D/g, \"\");     // keep digits only\n" +
      `const res = await fetch(\`${base}api/v1/barcodes/\${digits}.json\`);\n` +
      "let product = res.ok ? await res.json() : null;   // null: not in ShelfLib yet\n" +
      "// product.name, product.size, product.images[0]?.urls.thumb\n\n" +
      "// Not there? Try the imported records. Show them as a suggestion, with their attribution.\n" +
      `const alt = product ? null : await fetch(\`${base}api/v1/external/barcodes/\${digits}.json\`);\n` +
      "const imported = alt && alt.ok ? await alt.json() : null;\n" +
      "// imported.name, imported.attribution, imported.checked (always false)";
    $("#qs-fetch").textContent =
      `const res = await fetch("${base}api/v1/search-index.json");\n` +
      "const index = await res.json();          // load once, then keep it\n\n" +
      'const typed = "indo";\n' +
      "const hits = index.filter((p) =>\n" +
      "  p.search.some((term) => term.startsWith(typed)) ||\n" +
      "  p.barcodes.some((gtin) => gtin.replace(/^0+/, \"\").startsWith(typed))\n" +
      ");\n" +
      '// hits[0] -> { slug, name, brand: "Indomie", size: "70 g", thumb, ... }';

    const input = $("#demo-input"), list = $("#demo-list"), out = $("#demo-out");
    let hits = [], active = 0;
    function pick({ product: p }) {
      out.replaceChildren("Added ", h("strong", { text: productLabel(p) }), " to the stock list. Your app saves the slug ", h("code", { text: p.slug }), ".");
      input.value = ""; paint();
    }
    function paint() {
      hits = search(input.value).slice(0, 5);
      active = 0;
      list.replaceChildren(...hits.map((hit, i) => h("li", {
        class: "demo__opt", role: "option", id: "demo-" + i, "aria-selected": String(i === 0), onclick: () => pick(hit),
      }, box(hit.product),
        h("span", null, hit.product.name, h("small", { text: [sizeLabel(hit.product), hit.code].filter(Boolean).join(" · ") })),
        h("code", { text: hit.product.slug }))));
      input.setAttribute("aria-expanded", String(hits.length > 0));
      if (hits.length) input.setAttribute("aria-activedescendant", "demo-0"); else input.removeAttribute("aria-activedescendant");
      const code = digitsOf(input.value);
      if (code && !hits.length && !barcodeProblem(code)) {
        out.replaceChildren(h("strong", { class: "bc", text: code }), " is not in ShelfLib yet. Your app could call lookupOnline() here, or offer to add it.");
      }
    }
    input.addEventListener("input", paint);
    input.addEventListener("keydown", (e) => {
      if (!hits.length) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        active = (active + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length;
        [...list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === active)));
        input.setAttribute("aria-activedescendant", "demo-" + active);
      } else if (e.key === "Enter") { e.preventDefault(); pick(hits[active]); }
    });
  }

  function initCopy() {
    document.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-copy]");
      if (!btn) return;
      const source = $(btn.dataset.copy);
      try { await navigator.clipboard.writeText(source.textContent); toast("Copied"); }
      catch (err) { toast("Could not copy. Select the text instead."); }
    });
  }

  // ---------- start ----------
  function showLoading() {
    $("#view").replaceChildren(h("div", { class: "page", "aria-busy": "true" },
      h("h1", { text: "Shop products" }),
      h("div", { class: "skeleton", "aria-hidden": "true" }, Array.from({ length: 8 }, () => h("i")))));
  }
  function showLoadError() {
    $("#view").replaceChildren(h("div", { class: "page" }, h("div", { class: "empty" },
      box(null),
      h("h1", { text: "The catalogue did not load" }),
      h("p", { text: "Check your connection and try again. If you opened this page as a file, serve the built dist folder instead." }),
      h("div", { class: "form-end" }, h("button", { class: "btn btn--primary", type: "button", onclick: start }, "Try again")))));
  }
  let wired = false;
  async function start() {
    showLoading();
    try { await load(); } catch (e) { showLoadError(); return; }
    if (!wired) {
      wired = true;
      buildNav(); initProductForm(); barcodeForm = initBarcodeForm(); initPhotoForm(); initCheckForm(); initPalette(); initDocs(); initCopy();
      window.addEventListener("hashchange", route);
    }
    route();
    loadExternal();
  }
  initTheme();
  initDrawer();
  start();
})();
