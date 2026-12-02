import assert from "node:assert/strict";
import { test } from "node:test";
import {
  search, get, lookup, allProducts, checkDigitOk, sizeLabel, categories, meta, lookupOnline, OnlineLookupError,
} from "./index.js";

test("prefix search finds Indomie first", () => assert.equal(search("indo")[0].brand, "Indomie"));
test("case and accents ignored", () => assert.equal(search("NESCAFE")[0].slug, "nescafe-classic"));
test("alias and brand search", () => {
  assert.equal(search("coke")[0].slug, "coca-cola-original-50cl");
  assert.equal(search("semovita")[0].slug, "golden-penny-semovita-1kg");
});
test("country filter", () => {
  const r = search("milk", { limit: 50, country: "gh" });
  assert.ok(r.length && r.every((p) => p.sold_in.includes("GH")));
});
test("size labels", () => {
  assert.equal(sizeLabel(get("indomie-instant-noodles-chicken-70g")), "70 g");
  assert.equal(sizeLabel(get("milo-chocolate-malt-drink")), "");
  assert.equal(sizeLabel({ size: { amount: 33, unit: "cl" }, pack_count: 6 }), "6 x 33 cl");
});
test("check digits", () => {
  assert.ok(checkDigitOk("4006381333931"));
  assert.ok(checkDigitOk("036000291452"));
  assert.ok(checkDigitOk("96385074"));
  assert.ok(!checkDigitOk("4006381333932"));
  assert.ok(!checkDigitOk("abc"));
});
test("unknown and invalid lookups", () => {
  assert.equal(lookup("4006381333931"), null);
  assert.equal(lookup("<script>"), null);
});
test("get, empty query, limits, no internal fields", () => {
  assert.equal(get("nope"), null);
  assert.deepEqual(search("  "), []);
  assert.equal(search("a", { limit: 3 }).length, 3);
  assert.equal("_search" in search("indo")[0], false);
});
test("bundle matches meta", () => {
  assert.equal(allProducts().length, meta.count);
  assert.ok(categories.some((c) => c.group === "Household"));
});

// ---------- lookupOnline with a fake fetch ----------
const fakeFetch = (answers, seen) => async (url, opts) => {
  seen.push({ url, opts });
  const host = new URL(url).host;
  const a = answers[host];
  if (a instanceof Error) throw a;
  if (a === undefined) return new Response("{}", { status: 404 });
  return new Response(typeof a === "string" ? a : JSON.stringify(a), { status: 200 });
};

test("online: invalid barcode rejected before any request", async () => {
  const seen = [];
  for (const bad of ["4006381333932", "123", "4006381333931/../x", "4006381333931?x=1"]) {
    await assert.rejects(lookupOnline(bad, { fetch: fakeFetch({}, seen) }), TypeError);
  }
  assert.equal(seen.length, 0);
});
test("online: finds, cleans, labels the licence", async () => {
  const seen = [];
  const hit = await lookupOnline("4006381333931", { fetch: fakeFetch({ "world.openfoodfacts.org": { status: 1, product: {
    product_name: "<img src=x onerror=alert(1)>Nutella‮", brands: "=cmd()Ferrero", quantity: "400 g",
    image_front_url: "https://images.openfoodfacts.org/images/products/400/front.jpg" } } }, seen) });
  assert.equal(hit.name, "img src=x onerror=alert(1)Nutella");
  assert.equal(hit.brand, "cmd()Ferrero");
  assert.equal(hit.license, "ODbL-1.0");
  assert.match(hit.attribution, /Open Database License/);
  assert.equal(seen[0].opts.redirect, "error");
  assert.equal(seen[0].opts.credentials, "omit");
});
test("online: foreign image hosts dropped", async () => {
  const hit = await lookupOnline("4006381333931", { fetch: fakeFetch({ "world.openfoodfacts.org": { status: 1, product: {
    product_name: "X", image_front_url: "https://evil.example/t.jpg" } } }, []) });
  assert.equal(hit.imageUrl, null);
});
test("online: falls through sources, null when unknown", async () => {
  const seen = [];
  assert.equal(await lookupOnline("036000291452", { fetch: fakeFetch({}, seen) }), null);
  assert.deepEqual(seen.map((s) => new URL(s.url).host),
    ["world.openfoodfacts.org", "world.openbeautyfacts.org", "world.openproductsfacts.org"]);
});
test("online: garbage and oversized answers ignored", async () => {
  const hit = await lookupOnline("036000291452", { fetch: fakeFetch({
    "world.openfoodfacts.org": "x".repeat(1_000_001),
    "world.openbeautyfacts.org": "not json",
    "world.openproductsfacts.org": { status: 1, product: { product_name: "Key Soap" } },
  }, []) });
  assert.equal(hit.source, "Open Products Facts");
});
test("online: unreachable throws", async () => {
  const down = new Error("offline");
  await assert.rejects(lookupOnline("036000291452", { fetch: fakeFetch({
    "world.openfoodfacts.org": down, "world.openbeautyfacts.org": down, "world.openproductsfacts.org": down }, []) }),
  OnlineLookupError);
});
