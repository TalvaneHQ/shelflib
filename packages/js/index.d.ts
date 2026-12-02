export interface ShelfImage {
  kind: "photo" | "illustration";
  license: "CC0-1.0" | "public-domain";
  credit: string;
  alt?: string;
  source_url?: string;
  urls: { thumb: string; medium: string; large: string };
}

export interface Barcode {
  /** As printed on the pack. */
  code: string;
  type: "EAN-8" | "UPC-A" | "EAN-13" | "GTIN-14";
  /** Zero-padded to 14 digits. Use this to compare barcodes. */
  gtin14: string;
}

export interface Product {
  slug: string;
  name: string;
  brand?: string;
  manufacturer?: string;
  category: string;
  size?: { amount: number; unit: "g" | "kg" | "ml" | "cl" | "l" | "pcs" | "sheets" | "m" };
  pack_count?: number;
  barcodes: Barcode[];
  aliases?: { name: string; language?: string }[];
  sold_in?: string[];
  description?: string;
  tags?: string[];
  images: ShelfImage[];
  verified: boolean;
}

export interface Category { slug: string; name: string; group: string }

export interface OnlineProduct {
  barcode: string;
  name: string;
  brand: string | null;
  quantity: string | null;
  imageUrl: string | null;
  source: "Open Food Facts" | "Open Beauty Facts" | "Open Products Facts";
  sourceUrl: string;
  license: "ODbL-1.0";
  imageLicense: "CC-BY-SA-3.0";
  /** Show this wherever you display or keep the result. */
  attribution: string;
}

export function search(
  query: string,
  options?: { limit?: number; category?: string; country?: string },
): Product[];
export function get(slug: string): Product | null;
export function lookup(barcode: string): Product | null;
export function allProducts(): Product[];
export function checkDigitOk(barcode: string): boolean;
export function sizeLabel(product: Product): string;
export const categories: readonly Readonly<Category>[];
export const meta: Readonly<Record<string, unknown>>;

export class OnlineLookupError extends Error {}
export function lookupOnline(
  barcode: string,
  options?: { timeoutMs?: number; sources?: ("food" | "beauty" | "products")[]; fetch?: typeof fetch },
): Promise<OnlineProduct | null>;
