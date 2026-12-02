// ShelfLib: an open catalogue of shop products, with barcodes and freely reusable pack photos.
// The data ships inside the package. No dependencies, no install scripts. Only lookupOnline()
// touches the network, and only when you call it.
import bundle from "./data/products.js";

const GTIN_TYPES = { 8: "EAN-8", 12: "UPC-A", 13: "EAN-13", 14: "GTIN-14" };

const normalise = (text) =>
  String(text ?? "")
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^0-9a-z]+/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .join(" ");

// Barcode digits from a scan or typed text: spaces and dashes removed, ASCII digits only.
const digitsOf = (value) => {
  const text = String(value ?? "").replace(/[\s-]/g, "");
  return /^[0-9]+$/.test(text) ? text : null;
};

/** True if barcode is an EAN-8, UPC-A, EAN-13 or GTIN-14 with a correct check digit. */
export function checkDigitOk(barcode) {
  const code = digitsOf(barcode);
  if (!code || !GTIN_TYPES[code.length]) return false;
  const d = [...code].map(Number);
  const body = d.slice(0, -1).reverse();
  const total = body.reduce((sum, n, i) => sum + n * (i % 2 === 0 ? 3 : 1), 0);
  return (10 - (total % 10)) % 10 === d[d.length - 1];
}

/** "70 g", "50 cl", "6 x 33 cl", or "" when the size is not recorded. */
export function sizeLabel(product) {
  const s = product && product.size;
  if (!s) return "";
  const text = `${Number(s.amount)} ${s.unit}`;
  return product.pack_count ? `${product.pack_count} x ${text}` : text;
}

const PRODUCTS = Object.freeze(
  bundle.products.map((p) => {
    const names = [p.name, ...(p.aliases || []).map((a) => a.name)];
    if (p.brand && !normalise(p.name).includes(normalise(p.brand))) names.push(p.brand);
    return Object.freeze({ ...p, _search: names.map(normalise) });
  }),
);
const BY_SLUG = new Map(PRODUCTS.map((p) => [p.slug, p]));
const BY_GTIN14 = new Map(PRODUCTS.flatMap((p) => (p.barcodes || []).map((b) => [b.gtin14, p])));

const strip = ({ _search, ...rest }) => rest;

function score(query, words, term, isName) {
  const bonus = isName ? 5 : 0;
  if (term === query) return 100 + bonus;
  if (term.startsWith(query)) return 80 + bonus;
  const termWords = term.split(" ");
  if (words.every((qw) => termWords.some((tw) => tw.startsWith(qw)))) return 60 + bonus;
  if (term.includes(query)) return 30 + bonus;
  return 0;
}

/**
 * Find products by name, other name, brand, or the first digits of a barcode.
 * search("indo") -> [{ slug: "indomie-instant-noodles-chicken-70g", ... }]
 */
export function search(query, { limit = 10, category, country } = {}) {
  const cc = country ? String(country).toUpperCase() : null;
  const pool = PRODUCTS.filter((p) =>
    (!category || p.category === category) && (!cc || !p.sold_in?.length || p.sold_in.includes(cc)));
  const max = Math.max(0, limit);

  const digits = digitsOf(query);
  if (digits && digits.length >= 3) {
    const hits = [];
    for (const p of pool) {
      const forms = (p.barcodes || []).flatMap((b) => [b.code, b.gtin14]);
      if (forms.some((f) => f === digits || f.replace(/^0+/, "") === digits.replace(/^0+/, ""))) hits.push([0, p]);
      else if (forms.some((f) => f.startsWith(digits))) hits.push([1, p]);
    }
    hits.sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name));
    return hits.slice(0, max).map(([, p]) => strip(p));
  }

  const q = normalise(query);
  if (!q) return [];
  const words = q.split(" ");
  const hits = [];
  for (const p of pool) {
    let best = 0;
    p._search.forEach((term, i) => { best = Math.max(best, score(q, words, term, i === 0)); });
    if (best) hits.push([best, p]);
  }
  hits.sort((a, b) => b[0] - a[0] || a[1].name.localeCompare(b[1].name));
  return hits.slice(0, max).map(([, p]) => strip(p));
}

/** One product by slug, or null. */
export function get(slug) {
  const p = BY_SLUG.get(slug);
  return p ? strip(p) : null;
}

/**
 * The product with this barcode, as scanned or typed, or null. Works offline.
 * Accepts every form a scanner reports, such as a UPC-A read as 13 digits.
 */
export function lookup(barcode) {
  const code = digitsOf(barcode);
  if (!code || !checkDigitOk(code)) return null;
  const p = BY_GTIN14.get(code.padStart(14, "0"));
  return p ? strip(p) : null;
}

/** Every product, sorted by name. */
export function allProducts() {
  return [...PRODUCTS].sort((a, b) => a.name.localeCompare(b.name)).map(strip);
}

export const categories = Object.freeze(bundle.categories.map((c) => Object.freeze({ ...c })));
export const meta = Object.freeze({ ...bundle.meta });

// ---------- opt-in online lookup ----------
// Results are NOT ShelfLib data: they come from Open Food Facts and its sister projects,
// under the Open Database License (ODbL), photos under CC BY-SA. Show `attribution`.

const SOURCES = {
  food: ["Open Food Facts", "world.openfoodfacts.org"],
  beauty: ["Open Beauty Facts", "world.openbeautyfacts.org"],
  products: ["Open Products Facts", "world.openproductsfacts.org"],
};
const IMAGE_HOSTS = new Set([
  "images.openfoodfacts.org", "static.openfoodfacts.org",
  "images.openbeautyfacts.org", "static.openbeautyfacts.org",
  "images.openproductsfacts.org", "static.openproductsfacts.org",
]);
const MAX_BYTES = 1_000_000;

export class OnlineLookupError extends Error {}

const clean = (value, limit = 160) => {
  if (typeof value !== "string") return null;
  const text = value.normalize("NFC")
    .replace(/[\p{Cc}\p{Cf}\p{Co}\p{Cs}]/gu, " ")
    .replace(/[<>]/g, "")
    .replace(/\s+/g, " ").trim()
    .replace(/^[=+\-@ ]+/, "");
  return text.slice(0, limit) || null;
};
const imageUrl = (value) => {
  if (typeof value !== "string" || value.length > 400) return null;
  const m = /^https:\/\/([a-z0-9.-]+)\/[A-Za-z0-9/._-]+\.(?:jpg|jpeg|png|webp)$/.exec(value);
  return m && IMAGE_HOSTS.has(m[1]) ? value : null;
};

/**
 * Ask Open Food Facts (and its sister projects) about a barcode ShelfLib does not know.
 * Opt-in, needs internet. Resolves to null if no source knows it. Throws TypeError for an
 * invalid barcode (before any request) and OnlineLookupError if no source could be reached.
 */
export async function lookupOnline(barcode, { timeoutMs = 5000, sources = ["food", "beauty", "products"], fetch: fetchFn = globalThis.fetch } = {}) {
  const code = digitsOf(barcode);
  if (!code || !checkDigitOk(code)) throw new TypeError(`not a valid barcode: ${JSON.stringify(String(barcode))}`);
  for (const s of sources) if (!SOURCES[s]) throw new TypeError(`unknown source ${s}`);
  let reached = false;
  for (const key of sources) {
    const [label, host] = SOURCES[key];
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetchFn(`https://${host}/api/v2/product/${code}.json?fields=code,product_name,brands,quantity,image_front_url`, {
        signal: ctrl.signal, redirect: "error", credentials: "omit", referrerPolicy: "no-referrer",
        headers: { Accept: "application/json" },
      });
      reached = true;
      if (!res.ok) continue;
      if (Number(res.headers.get("content-length") || 0) > MAX_BYTES) continue;
      const text = await res.text();
      if (text.length > MAX_BYTES) continue;
      let data;
      try { data = JSON.parse(text); } catch { continue; }
      const p = data && data.status === 1 && typeof data.product === "object" ? data.product : null;
      const name = p && clean(p.product_name);
      if (!name) continue;
      const sourceUrl = `https://${host}/product/${code}`;
      return {
        barcode: code, name,
        brand: clean(p.brands, 80), quantity: clean(p.quantity, 40), imageUrl: imageUrl(p.image_front_url),
        source: label, sourceUrl, license: "ODbL-1.0", imageLicense: "CC-BY-SA-3.0",
        attribution: `Product data from ${label} (${sourceUrl}), available under the Open Database License.`,
      };
    } catch {
      // unreachable, timed out or redirected: try the next source
    } finally {
      clearTimeout(timer);
    }
  }
  if (!reached) throw new OnlineLookupError("could not reach any source");
  return null;
}
