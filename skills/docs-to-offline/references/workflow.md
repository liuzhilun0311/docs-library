# Setup And Recovery

## New checkout

Run commands in the documentation repository:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe skills/docs-to-offline/scripts/docs_to_offline.py doctor
```

On Windows, Microsoft Edge is tried first. On other platforms, or if Edge is
unavailable, install Playwright Chromium:

```sh
python -m playwright install chromium
```

For Linux PDF output install a CJK font family such as Noto Sans CJK. The
renderers use system fonts with Chinese fallbacks. Set `DOCS_BROWSER_CHANNEL`
only to select a Playwright browser channel explicitly.

Run `seed` to reconstruct inputs from the published bilingual HTML. The first
`update` also does this automatically if the cache is absent:

```text
<python> <skill>/scripts/docs_to_offline.py --root <project> seed
```

If migrating the original archived crawler data, `seed --legacy-root PATH`
imports its source pages, local assets, and existing translation dictionaries.
This option requires `legacy_dir` in the corresponding site configuration.

## Translation handoff

The default provider is `cache`: no translation API is called. For new text:

1. Open `.cache/<site>/pending-translations.json`.
2. Fill each nonempty `translation` using the glossary.
3. Import that file and resume the candidate without another crawl:

```text
<python> <skill>/scripts/docs_to_offline.py --root <project> --site orca translations --import-file <file>
<python> <skill>/scripts/docs_to_offline.py --root <project> --site orca resume
```

Overrides in `configs/overrides/<site>.json` take precedence over cached
translations. They are suitable for reviewed wording that should be versioned.

`update --translator google` or `resume --translator google` optionally uses the
same public Google Translate web endpoint as the initial archive. It requires
network access, can be rate limited or change without notice, and is not a
credentialed Google Cloud translation integration. It is opt-in. Its output
still requires review of terminology and representative pages.

## Commands

All global options precede the command.

| Command | Behavior |
| --- | --- |
| `doctor` | Check interpreter dependencies and launch the browser |
| `seed` | Recover persistent cache from bilingual HTML |
| `check` | Crawl and report differences; do not replace published artifacts |
| `update` | Crawl, translate changed text, build, validate, then replace artifacts |
| `resume` | Build the last fetched candidate after translating missing text |
| `build` | Regenerate artifacts from current cached snapshots |
| `validate` | Check existing HTML and PDFs |
| `translations --import-file PATH` | Import reviewed translations for one site |

`check` saves `.cache/<site>/last-check.json`. Exit status 2 means incomplete
crawl, missing translations, or failed validation; read the reported file and
`.work/<run>/run-summary.json`. Do not publish a failed run.

The crawler inspects configured sitemaps and follows documentation links,
obeys robots.txt, limits concurrency and retries, and stops at `max_pages`.
The `known_missing` list records confirmed broken source links. Recheck their
current response before expanding it.

## Site configuration

Edit `configs/sites.json`. Each site supplies a unique ID, brand, docs root,
article and navigation XPath selectors, sitemap URLs, output directory, filename
stem, limits, and exclusions. Use a relative output directory inside the project.
Both adapters currently expect server-rendered HTML with one article and h1.

For JavaScript-only or blocked sites, inspect a representative page with
Scrapling's browser tools first. Add a verified adapter or report the blocker;
do not treat an HTTP 200 challenge page as documentation.

After adding a site, run a scoped crawl and inspect the extracted content before
generating or publishing a complete archive. The generic configuration is not a
promise that every documentation framework works without adjustment.

## Publishing

The repository's `index.html` provides reading and PDF links. GitHub Pages can
publish the `main` branch root. PDF files may remain in the repository at this
scale; frequent binary updates can instead be attached to versioned Releases.

Do not upload `.cache`, `.work`, virtual environments, credentials, or the old
task archive. Content provenance and translation status belong in the README
and catalog, not in generated document prose.
