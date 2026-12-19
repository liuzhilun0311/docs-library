"""CLI for incremental bilingual documentation archives."""

import argparse
import copy
import difflib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from lxml import html
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

from book_render import print_book
from content_store import (
    article_from, embed_media, fingerprint, normalize, page_filename, read_json,
    seed_legacy, seed_published, translate_article, write_article, write_json,
)
from single_render import create as create_html
from single_render import validate as validate_html


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def inside(root, relative):
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError(f"Path outside workspace: {relative}")
    return result


def site_cache(root, site):
    return inside(root, ".cache/" + site)


def load_config(root):
    config = read_json(root / "configs/sites.json")
    if not config or not config.get("sites"):
        raise ValueError("Run in the docs-library checkout or supply --root")
    return config["sites"]


def launch_browser(playwright):
    channel = os.environ.get("DOCS_BROWSER_CHANNEL")
    if channel:
        return playwright.chromium.launch(headless=True, channel=channel)
    if sys.platform == "win32":
        try:
            return playwright.chromium.launch(headless=True, channel="msedge")
        except BrowserError:
            pass
    return playwright.chromium.launch(headless=True)


def ensure_seed(root, site, config):
    cache = site_cache(root, site)
    if not (cache / "current/crawl-manifest.json").exists():
        published = inside(root, config["output_dir"]) / (config["stem"] + ".html")
        if published.exists():
            seed_published(config, published, cache)
        else:
            write_json(cache / "current/crawl-manifest.json", {"pages": {}, "order": []})
            write_json(cache / "current/asset-manifest.json", {})
    return cache


def translations_for(root, site, cache):
    return {
        **read_json(cache / "translations.json", {}),
        **read_json(root / "configs/overrides" / (site + ".json"), {}),
    }


def import_translations(root, site, path):
    cache = site_cache(root, site)
    incoming = read_json(path)
    if isinstance(incoming, dict) and isinstance(incoming.get("items"), list):
        incoming = {item["source"]: item["translation"] for item in incoming["items"]}
    if not isinstance(incoming, dict) or not all(
        isinstance(key, str) and isinstance(value, str) and value.strip()
        for key, value in incoming.items()
    ):
        raise ValueError("Translation input must map source strings to nonempty translated strings")
    translations = read_json(cache / "translations.json", {})
    translations.update({normalize(key): value for key, value in incoming.items()})
    write_json(cache / "translations.json", translations)
    print(f"Imported {len(incoming)} translations for {site}", flush=True)


def google_translate(text, glossary):
    protected, restored = text, {}
    for index, term in enumerate(sorted(glossary, key=len, reverse=True)):
        marker = f"ZXQTERM{index:04}QXZ"
        protected, count = re.subn(r"(?<!\w)" + re.escape(term) + r"(?!\w)", marker, protected)
        if count:
            restored[marker] = glossary[term]
    query = urlencode({"client": "gtx", "sl": "en", "tl": "zh-CN", "dt": "t", "q": protected})
    request = Request("https://translate.googleapis.com/translate_a/single?" + query,
                      headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                payload = json.load(response)
            translated = "".join(item[0] or "" for item in payload[0] if item)
            for marker, term in restored.items():
                if marker not in translated:
                    raise ValueError("Translation provider changed a protected terminology marker")
                translated = translated.replace(marker, term)
            return normalize(translated)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def prepare_candidate(root, site, config, work, check_only=False, allow_removals=False):
    from crawl_site import crawl

    cache = ensure_seed(root, site, config)
    old = read_json(cache / "current/crawl-manifest.json")
    result = crawl(config, old["pages"], work)
    known_missing = set(config.get("known_missing", []))
    unexpected_missing = set(result["missing"]) - known_missing - old["pages"].keys()
    for path in sorted(unexpected_missing):
        result["failures"][path] = "Unexpected missing documentation link"
    removed = sorted(set(old["pages"]) & set(result["missing"]))
    changed, added, unchanged, normalized = [], [], [], {}
    for path, item in result["pages"].items():
        article = article_from(item["body"], config)
        digest = fingerprint(article, item["url"])
        normalized[path] = (article, digest)
        if path not in old["pages"]:
            added.append(path)
        elif old["pages"][path].get("hash") != digest:
            changed.append(path)
        else:
            unchanged.append(path)
    report = {
        "site": site, "checked_at": now(), "collected": len(result["pages"]),
        "added": sorted(added), "changed": sorted(changed), "removed": removed,
        "unchanged": len(unchanged), "failures": result["failures"],
        "known_missing": sorted(set(result["missing"]) & known_missing),
    }
    changes = {}
    for path in added + changed:
        new_article = normalized[path][0]
        old_record = old["pages"].get(path)
        old_text = ""
        if old_record:
            old_article = article_from(
                (cache / "current" / old_record["source"]).read_bytes(), config
            )
            old_text = old_article.text_content()
        changes[path] = "\n".join(difflib.unified_diff(
            old_text.splitlines(), new_article.text_content().splitlines(),
            fromfile="previous", tofile="fetched", lineterm=""
        ))
    write_json(work / "source-diffs.json", changes)
    write_json(cache / "last-check.json", report)
    print(json.dumps(report, ensure_ascii=False), flush=True)
    if check_only:
        return report
    if report["failures"]:
        raise ValueError("Crawl incomplete; published files and current snapshot were preserved")
    if removed and not allow_removals:
        raise ValueError("Removed pages need review; rerun with --accept-removals after checking last-check.json")
    candidate = cache / "candidate"
    candidate.mkdir(parents=True, exist_ok=True)
    records = {}
    for path in result["order"]:
        item = result["pages"][path]
        record = dict(old["pages"].get(path, {}))
        filename = record.get("output", page_filename(path))
        article, digest = normalized[path]
        record.update({"url": item["url"], "title": article.xpath(".//h1")[0].text_content(),
                       "source": "source-pages/" + filename, "output": filename,
                       "hash": digest, "status": 200})
        # Keep a previously reviewed Chinese page when the English source did not change.
        if path in unchanged and (cache / "current" / filename).exists():
            shutil.copy2(cache / "current" / filename, candidate / filename)
        embed_media(article, item["url"], cache / "media")
        write_article(candidate / record["source"], article)
        records[path] = record
    write_json(candidate / "crawl-manifest.json",
               {"pages": records, "order": result["order"], "checked_at": report["checked_at"],
                "translate_paths": added + changed})
    write_json(candidate / "asset-manifest.json", {})
    return report


def prepare_translations(root, site, config, source, translator):
    cache = site_cache(root, site)
    glossary = read_json(root / "configs/glossary.json", {})
    translations = translations_for(root, site, cache)
    manifest = read_json(source / "crawl-manifest.json")
    pending, articles = set(), {}
    for path, record in manifest["pages"].items():
        output = source / record["output"]
        if output.exists() and path not in manifest.get("translate_paths", []):
            continue
        article = article_from((source / record["source"]).read_bytes(), config)
        articles[path] = article
        _, missing = translate_article(article, translations, glossary)
        pending.update(missing)
    if pending and translator == "google":
        for index, text in enumerate(sorted(pending), 1):
            translations[text] = google_translate(text, glossary)
            write_json(cache / "translations.json", translations)
            print(f"Translated {index}/{len(pending)}", flush=True)
            time.sleep(0.2)
        pending.clear()
    pending_file = cache / "pending-translations.json"
    write_json(pending_file, {"site": site, "items": [
        {"source": text, "translation": ""} for text in sorted(pending)
    ]})
    if pending:
        raise ValueError(
            f"{len(pending)} untranslated text segments. Fill {pending_file}, import them with "
            "'translations --import-file PATH', then use resume. Published files were preserved."
        )
    for path, article in articles.items():
        translated, missing = translate_article(article, translations, glossary)
        if missing:
            raise ValueError("Translation coverage changed unexpectedly")
        write_article(source / manifest["pages"][path]["output"], translated)


def promote(root, output_dir, staged_files, work):
    destination = inside(root, output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    backup = work / "previous"
    backup.mkdir(exist_ok=True)
    previous = {}
    for staged in staged_files:
        target = destination / staged.name
        previous[target] = target.exists()
        if target.exists():
            shutil.copy2(target, backup / target.name)
    replaced = []
    try:
        for staged in staged_files:
            target = destination / staged.name
            os.replace(staged, target)
            replaced.append(target)
    except Exception:
        for target in reversed(replaced):
            if previous[target]:
                shutil.copy2(backup / target.name, target)
            else:
                target.unlink()
        raise


def refresh_index(root, catalog):
    path = root / "index.html"
    if not path.exists():
        return
    document = html.fromstring(path.read_bytes())
    for node in document.xpath("//*[@data-site]"):
        record = catalog.get("sites", {}).get(node.get("data-site"))
        if record:
            node.text = str(record["chapters"])
    path.write_bytes(b"<!DOCTYPE html>\n" + html.tostring(document, encoding="utf-8"))


def build(root, site, config, browser, work, candidate=False, translator="cache"):
    cache = ensure_seed(root, site, config)
    source = cache / ("candidate" if candidate else "current")
    manifest = read_json(source / "crawl-manifest.json")
    if not manifest or len(manifest["pages"]) < 2:
        raise ValueError("At least two chapters are required; fetch or seed this site first")
    prepare_translations(root, site, config, source, translator)
    work.mkdir(parents=True, exist_ok=True)
    target = work / (config["stem"] + ".html")
    _, count = create_html(source, config["brand"], config["stem"], target)
    validation = [validate_html(browser, target, count, work)]
    staged_files = [target]
    for lang in ("zh-CN", "en"):
        pdf = work / (config["stem"] + "-" + lang + ".pdf")
        validation.append(print_book(browser, source, config["brand"], lang,
                                     config["stem"], pdf, work))
        staged_files.append(pdf)
    write_json(work / "validation.json", validation)
    promote(root, config["output_dir"], staged_files, work)
    if candidate:
        shutil.copytree(source, cache / "current", dirs_exist_ok=True)
    catalog = read_json(root / "catalog.json", {"sites": {}})
    catalog["sites"][site] = {
        "brand": config["brand"], "source": config["base_url"], "chapters": count,
        "built_at": now(), "checked_at": manifest.get("checked_at"),
        "html": config["output_dir"] + "/" + config["stem"] + ".html",
        "pdf_zh": config["output_dir"] + "/" + config["stem"] + "-zh-CN.pdf",
        "pdf_en": config["output_dir"] + "/" + config["stem"] + "-en.pdf",
    }
    write_json(root / "catalog.json", catalog)
    refresh_index(root, catalog)
    print(f"Published validated local artifacts: {site}", flush=True)
    return validation


def validate_published(root, site, config, browser, work):
    import pymupdf
    cache = ensure_seed(root, site, config)
    count = len(read_json(cache / "current/crawl-manifest.json")["pages"])
    output = inside(root, config["output_dir"])
    report = validate_html(browser, output / (config["stem"] + ".html"), count, work)
    pdf_counts = {}
    for lang in ("zh-CN", "en"):
        with pymupdf.open(output / (config["stem"] + "-" + lang + ".pdf")) as pdf:
            bookmarks = [item for item in pdf.get_toc() if item[0] == 1][2:]
            if len(bookmarks) != count:
                raise ValueError("PDF chapter count does not match HTML")
            pdf_counts[lang] = len(pdf)
    report["pdf_pages"] = pdf_counts
    write_json(work / "validation.json", report)
    print(json.dumps(report, ensure_ascii=False), flush=True)


def with_browser(function, root, site, config, work, **kwargs):
    # Scrapling's synchronous Spider cannot run inside Playwright's event loop.
    with sync_playwright() as playwright:
        browser = launch_browser(playwright)
        try:
            return function(root, site, config, browser, work, **kwargs)
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Documentation repository root")
    parser.add_argument("--site", default="all", help="Configured site ID or all")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    seed = commands.add_parser("seed", help="Recover persistent inputs from an existing archive")
    seed.add_argument("--legacy-root", type=Path)
    check = commands.add_parser("check", help="Crawl and report source changes without publishing")
    update = commands.add_parser("update", help="Fetch, translate changes, validate and replace artifacts")
    update.add_argument("--accept-removals", action="store_true")
    update.add_argument("--translator", choices=("cache", "google"), default="cache")
    resume = commands.add_parser("resume", help="Finish a previously fetched candidate without recrawling")
    resume.add_argument("--translator", choices=("cache", "google"), default="cache")
    commands.add_parser("build", help="Rebuild current snapshots without a network crawl")
    commands.add_parser("validate")
    translations = commands.add_parser("translations")
    translations.add_argument("--import-file", type=Path, required=True)
    args = parser.parse_args()
    root = args.root.expanduser().resolve()
    if root.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("Outputs and caches must live outside the installed skill")
    configs = load_config(root)
    sites = list(configs) if args.site == "all" else [args.site]
    if any(site not in configs for site in sites):
        parser.error("Unknown site")
    if args.command == "doctor":
        print(json.dumps({"python": sys.executable, "workspace": str(root),
                          "dependencies": {name: bool(importlib.util.find_spec(name)) for name in
                                           ("scrapling", "lxml", "playwright", "pymupdf")}},
                         ensure_ascii=False), flush=True)
        with sync_playwright() as playwright:
            browser = launch_browser(playwright)
            print("Browser: " + browser.version)
            browser.close()
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    run_work = inside(root, ".work/" + stamp)
    run_work.mkdir(parents=True)
    results, failures = {}, {}
    for site in sites:
        config = configs[site]
        work = run_work / site
        work.mkdir()
        try:
            if args.command == "seed":
                cache = site_cache(root, site)
                if args.legacy_root:
                    count = seed_legacy(config, args.legacy_root / config["legacy_dir"], cache)
                else:
                    count = seed_published(
                        config, inside(root, config["output_dir"]) / (config["stem"] + ".html"), cache
                    )
                results[site] = {"seeded": count}
                print(f"Seeded {site}: {count} chapters", flush=True)
            elif args.command == "translations":
                if len(sites) != 1:
                    raise ValueError("Specify exactly one --site when importing translations")
                import_translations(root, site, args.import_file.resolve())
            elif args.command in ("check", "update"):
                report = prepare_candidate(root, site, config, work,
                                           check_only=args.command == "check",
                                           allow_removals=getattr(args, "accept_removals", False))
                results[site] = report
                if args.command == "check" and report["failures"]:
                    failures[site] = "Incomplete crawl; see last-check.json"
                if args.command == "update":
                    if report["added"] or report["changed"] or report["removed"]:
                        with_browser(build, root, site, config, work, candidate=True,
                                     translator=args.translator)
                    else:
                        cache = site_cache(root, site)
                        manifest = read_json(cache / "current/crawl-manifest.json")
                        manifest["checked_at"] = report["checked_at"]
                        write_json(cache / "current/crawl-manifest.json", manifest)
                        catalog = read_json(root / "catalog.json", {"sites": {}})
                        if site in catalog["sites"]:
                            catalog["sites"][site]["checked_at"] = report["checked_at"]
                            write_json(root / "catalog.json", catalog)
                        print(f"{site}: no source changes; existing artifacts retained", flush=True)
            elif args.command in ("build", "resume"):
                results[site] = with_browser(
                    build, root, site, config, work, candidate=args.command == "resume",
                    translator=getattr(args, "translator", "cache")
                )
            elif args.command == "validate":
                with_browser(validate_published, root, site, config, work)
        except Exception as error:
            failures[site] = str(error)
            print(f"{site}: {error}", file=sys.stderr, flush=True)
    write_json(run_work / "run-summary.json", {"results": results, "failures": failures})
    if failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
