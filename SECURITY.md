# Security

ShelfLib is used inside other people's apps, including point-of-sale and inventory systems, so one rule comes before everything else:
**nothing in ShelfLib should ever give anyone a way into an app that uses it.** This page
explains how that rule is enforced and how to report a problem.

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private "Report a vulnerability" button on
this repo (Security tab). We aim to reply within 3 working days.

## Why ShelfLib is low-risk to use

- **It is data, not a service.** The API is static JSON files on a CDN. There are no logins,
  no write endpoints, no cookies and no database to break into. Apps only ever read from it.
- **The packages are inert by default.** `shelflib` on PyPI and npm has zero runtime
  dependencies and no install scripts, and never evaluates data as code. `search`, `get` and
  `lookup` make no network calls.
- **The packages' one network feature is opt-in and fenced.** `lookup_online()` /
  `lookupOnline()` runs only when an app calls it. Before any request the barcode must be digits with a correct
  check digit, so nothing a user types can change the URL. Only three fixed HTTPS hosts (Open
  Food Facts, Open Beauty Facts, Open Products Facts) are contacted; redirects are refused;
  answers over 1 MB are dropped; only four fields are kept; text is stripped of control and
  invisible characters, angle brackets and formula starts; image links are kept only if they
  point at those projects' own image hosts. Tested with hostile answers in the package tests.
- **Nothing a contributor sends is ever executed.** Data files are parsed with a safe YAML
  loader that cannot create code objects, and refuses anchors (memory bombs) and duplicate keys.

## What every contribution is checked for (`tools/validate.py`)

Text fields (names, descriptions, aliases, credits):

- No HTML: `<` and `>` are refused, as are HTML entities.
- No script or data URLs (`javascript:`, `data:`, `vbscript:`).
- No template syntax (`{{ }}`, `{% %}`, `${ }`) that a careless app might render.
- No spreadsheet formulas (text starting with `=`, `+`, `-`, `@`), so exporting a stock list
  to Excel or Google Sheets cannot trigger a formula.
- No invisible or direction-changing Unicode characters that make text look different from
  what it is.
- Strict shape: only known fields, with length limits on everything.

Barcodes:

- Digits only (no letters, spaces or non-ASCII digits), a real GTIN length (8, 12, 13 or 14)
  and a correct check digit.
- Never on two products, in any zero-padded form. Never all zeros. Never a shop's own
  in-store number (starting with 2).
- Arriving through an issue, a barcode must pass all of this before anything is written.

Files and images:

- Only `.yaml` files in `data/products`, only real JPEG, PNG or WebP images (checked by their
  actual bytes, not their name) in `data/images`. No SVG, no symlinks, no hidden files,
  nothing else anywhere in `data/`.
- File names are restricted to lowercase letters, digits and dashes, so no path tricks.
- Size and pixel limits block oversized files and decompression bombs.
- Every image must decode fully. During the build, every image is **re-drawn from its pixels
  into a new WebP file**. Camera data, GPS location, comments, colour profiles and anything
  hidden after the image data are all dropped.
- `source_url` must be plain `https://` with no embedded username or password.
- AI-generated pack images are refused: a fake pack is a false promise to a shopper.

These checks are tested against real attack samples in `tests/test_security.py`.

## Imported records (`external/`)

ShelfLib also publishes records imported from Open Food Facts, Open Beauty Facts and Open
Products Facts. That data is untrusted.

The importer (`tools/import_off.py`) is fenced:

- A maintainer runs it by hand. CI never runs it, and the build and the tests never use the
  network. It is the only tool that fetches imported data.
- It contacts only three fixed HTTPS hosts (`world.openfoodfacts.org`,
  `world.openbeautyfacts.org`, `world.openproductsfacts.org`) and those projects' own image
  hosts. It ignores proxy settings in the environment.
- Redirects are refused.
- A search answer over 5 MB fails that source and leaves its folder untouched. A photo over
  2 MB is skipped and its record is kept.
- Each answer is parsed as JSON and anything else is rejected. Only a few named fields are kept.
- A source whose fetch fails keeps its folder as it was. The others are replaced in full. A busy
  server is retried twice, with 10 and 60 seconds between tries (or the time it asks for, at
  most 5 minutes). A notice that anonymous requests are limited is not retried. If every
  source fails, nothing changes.
- A source can instead be read from its bulk export file, which a maintainer downloads by hand
  and gives with `--export`. The importer never downloads it. The file is read as a stream of
  plain text, line by line. It is never executed and never unpacked to disk. Its rows go
  through the same checks as search answers, and a line over 1,000,000 characters is skipped.
  The hosts the importer contacts are the same as above.

Imported records then pass the same checks as contributions, in `tools/validate.py`:

- Names, brands and quantities pass the text checks above. Barcodes pass the barcode checks.
- Only the expected files may exist in `external/`: no symlinks, no hidden files. Each line is
  a JSON object with only known fields and length limits.
- A barcode on `external/exclude.yaml` is refused.
- Every photo must be a real JPEG that decodes fully, within the size and pixel limits. During
  the build it is **re-drawn from its pixels into a new WebP file**, like every other image.

The site shows imported text with `textContent` only, never `innerHTML`.

## How the project itself is protected

- Pull requests, including from forks, run with **read-only** permissions and no secrets.
- Publishing the API and the packages only happens from `main` or a version tag, after a
  maintainer has merged or tagged.
- Two workflows can write to `main` without a pull request: accepting a photo
  (`accept-photo.yml`) and accepting a barcode (`accept-barcode.yml`). Each starts only when a
  maintainer adds its label (`accept-photo`, `accept-barcode`) to an issue, and checks that the
  person who added it has write access. Opening or editing an issue starts nothing. The issue
  text is passed to the script as data and never run. The scripts accept only an existing
  product, and either one image uploaded to GitHub itself (no other site is fetched) or one
  barcode that passes every barcode check, then run every check on this page before anything
  is kept. Tested in `tests/test_photo_issue.py` and `tests/test_barcode_issue.py`.
- Package releases use **trusted publishing**: short-lived tokens issued per release, so
  there is no PyPI or npm password stored anywhere to steal. Releases also need a
  maintainer's approval in the `release` environment.
- npm packages are published with provenance, so anyone can verify they were built from this
  repo.
- Every GitHub Action is pinned to an exact commit, and build tools are pinned with hashes.
  Dependabot proposes updates weekly.
- `CODEOWNERS` requires maintainer review for every change, and core-maintainer review for
  tooling, CI and packages.

## Repository settings to turn on (maintainers)

- Branch protection on `main`: require pull requests, require the `Check` workflow to pass,
  require review from code owners, no force pushes.
- Settings, Actions: "Require approval for all outside collaborators" for workflows from forks.
- Environment `release`: required reviewers = core maintainers.
- On PyPI and npm: configure trusted publishing for `TalvaneHQ/shelflib`, workflow `release.yml`,
  environment `release`.
- Enable private vulnerability reporting, secret scanning and push protection.
- Two-factor authentication required for everyone in the org.

## Advice for apps using ShelfLib

ShelfLib's checks are strong, but treat any outside data as untrusted. Use your framework's
normal escaping when you display text (Django templates and React do this by default). Do not
mark ShelfLib text as "safe" or insert it with `innerHTML`. If you load images straight from
our CDN, a normal `<img>` tag is all you need.

Imported records (`api/v1/external/`) are unchecked: nobody at ShelfLib has compared them with
a pack. They pass the checks above, but a name can still be wrong. Show them as suggestions,
let the shopkeeper confirm, and show their attribution line.

Results from the optional online lookup come from outside ShelfLib and are not checked by our
contribution rules. The packages clean them as described above, but treat them with the same
care, and show their attribution.
