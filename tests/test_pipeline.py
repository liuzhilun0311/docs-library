import json
import sys
from pathlib import Path

import pytest
from lxml import html

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/docs-to-offline/scripts"
sys.path.insert(0, str(SCRIPTS))

from content_store import (
    article_from, doc_path, fingerprint, seed_published, translate_article,
    write_article, write_json,
)
from docs_to_offline import inside, prepare_candidate, prepare_translations, promote
from single_render import create


CONFIG = {
    "base_url": "https://example.com/docs", "article_xpath": "//article",
    "skip_prefixes": ["/docs/raw"], "nav_xpath": "//aside//a/@href",
}


def test_scope_rejects_sibling_domains_and_encoded_traversal():
    assert doc_path("/docs/install?lang=en#download", CONFIG) == "/docs/install"
    for value in ("https://evil.test/docs", "/docs-other", "/docs/%2e%2e/secrets",
                  "/docs/raw/page", "javascript:alert(1)", "/docs/file.pdf"):
        assert doc_path(value, CONFIG) is None


def test_hash_ignores_chrome_and_whitespace_but_detects_code_changes():
    first = article_from("<article><h1>Guide</h1><p>Use  Orca</p><pre><code>x = 1</code></pre>"
                         "<nav>Old navigation</nav></article>", CONFIG)
    second = article_from("<article><h1>Guide</h1><p>Use Orca</p><pre><code>x = 1</code></pre>"
                          "<nav>New navigation</nav></article>", CONFIG)
    assert fingerprint(first, CONFIG["base_url"]) == fingerprint(second, CONFIG["base_url"])
    second.xpath(".//code")[0].text = "x = 2"
    assert fingerprint(first, CONFIG["base_url"]) != fingerprint(second, CONFIG["base_url"])


def test_translation_preserves_code_and_catches_missing_prose():
    article = article_from("<article><h1>Guide</h1><p>Run <code>orca --help</code>"
                           " in this folder.</p><pre><code>echo HELLO</code></pre></article>", CONFIG)
    result, pending = translate_article(article, {"Guide": "指南", "Run": "运行"}, {})
    assert "in this folder." in pending
    assert [e.text_content() for e in result.xpath(".//code")] == ["orca --help", "echo HELLO"]
    assert result.xpath(".//p")[0].text == "运行 "


def test_path_configuration_cannot_escape_workspace(tmp_path):
    assert inside(tmp_path, "docs") == tmp_path / "docs"
    with pytest.raises(ValueError):
        inside(tmp_path, "../elsewhere")


def test_failed_promotion_rolls_back_existing_files(tmp_path, monkeypatch):
    import docs_to_offline
    output = tmp_path / "docs"
    output.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    staged = tmp_path / "stage"
    staged.mkdir()
    for name in ("a.html", "b.pdf"):
        (output / name).write_text("old")
        (staged / name).write_text("new")
    actual_replace = docs_to_offline.os.replace
    calls = []

    def failing_replace(source, destination):
        calls.append(source)
        if len(calls) == 2:
            raise OSError("simulated disk error")
        return actual_replace(source, destination)

    monkeypatch.setattr(docs_to_offline.os, "replace", failing_replace)
    with pytest.raises(OSError):
        promote(tmp_path, "docs", list(staged.iterdir()), work)
    assert (output / "a.html").read_text() == "old"
    assert (output / "b.pdf").read_text() == "old"


def test_published_single_html_can_recover_cache_and_links(tmp_path):
    source = tmp_path / "snapshot"
    source.mkdir()
    records = {}
    for path, suffix in (("/docs", "home"), ("/docs/install", "install")):
        english = article_from(
            f'<article><h1 id="{suffix}">Guide {suffix}</h1><p>Read '
            '<a href="https://example.com/docs/install#install">Install</a>'
            '</p><code>orca --help</code></article>', CONFIG
        )
        chinese = article_from(
            f'<article><h1 id="{suffix}">指南 {suffix}</h1><p>阅读 '
            '<a href="https://example.com/docs/install#install">安装</a>'
            '</p><code>orca --help</code></article>', CONFIG
        )
        records[path] = {"url": "https://example.com" + path, "title": suffix,
                         "source": suffix + "-en.html", "output": suffix + "-zh.html"}
        write_article(source / records[path]["source"], english)
        write_article(source / records[path]["output"], chinese)
    write_json(source / "crawl-manifest.json", {"pages": records, "order": list(records)})
    write_json(source / "asset-manifest.json", {})
    published = tmp_path / "guide.html"
    create(source, "Example", "example", published)
    cache = tmp_path / "cache"
    assert seed_published(CONFIG, published, cache) == 2
    manifest = json.loads((cache / "current/crawl-manifest.json").read_text())
    page = manifest["pages"]["/docs"]
    recovered = html.fromstring((cache / "current" / page["source"]).read_bytes())
    assert recovered.xpath("//a/@href") == ["https://example.com/docs/install#install"]
    assert "chapter" not in recovered.xpath("//h1/@id")[0]
    translations = json.loads((cache / "translations.json").read_text(encoding="utf-8"))
    assert translations["Read"] == "阅读"


def test_incomplete_crawl_preserves_existing_candidate(tmp_path, monkeypatch):
    import crawl_site
    current = tmp_path / ".cache/example/current"
    write_json(current / "crawl-manifest.json", {"pages": {}, "order": []})
    candidate = tmp_path / ".cache/example/candidate/reviewed.html"
    candidate.parent.mkdir()
    candidate.write_text("reviewed")
    monkeypatch.setattr(crawl_site, "crawl", lambda *_: {
        "pages": {}, "order": [], "missing": [], "failures": {"/docs": "HTTP 503"}
    })
    with pytest.raises(ValueError, match="Crawl incomplete"):
        prepare_candidate(tmp_path, "example", CONFIG, tmp_path / "work")
    assert candidate.read_text() == "reviewed"


def test_unchanged_source_reuses_reviewed_chinese(tmp_path, monkeypatch):
    import crawl_site
    document = "<article><h1>Guide</h1><p>Use this tool.</p></article>"
    article = article_from(document, CONFIG)
    current = tmp_path / ".cache/example/current"
    write_json(current / "crawl-manifest.json", {
        "pages": {"/docs": {
            "source": "source-pages/home.html", "output": "home.html",
            "hash": fingerprint(article, CONFIG["base_url"]),
        }}, "order": ["/docs"]
    })
    write_article(current / "source-pages/home.html", article)
    reviewed = "<article><h1>手工校订指南</h1><p>使用此工具。</p></article>"
    (current / "home.html").write_text(reviewed, encoding="utf-8")
    monkeypatch.setattr(crawl_site, "crawl", lambda *_: {
        "pages": {"/docs": {"body": document, "url": CONFIG["base_url"]}},
        "order": ["/docs"], "missing": [], "failures": {},
    })
    report = prepare_candidate(tmp_path, "example", CONFIG, tmp_path / "work")
    assert report["unchanged"] == 1
    candidate = tmp_path / ".cache/example/candidate"
    prepare_translations(tmp_path, "example", CONFIG, candidate, "cache")
    assert (candidate / "home.html").read_text(encoding="utf-8") == reviewed


def test_missing_translation_leaves_reviewed_page_untouched(tmp_path):
    candidate = tmp_path / ".cache/example/candidate"
    write_json(candidate / "crawl-manifest.json", {
        "pages": {"/docs": {"source": "source.html", "output": "translated.html"}},
        "translate_paths": ["/docs"],
    })
    write_article(candidate / "source.html",
                  article_from("<article><h1>New guide</h1></article>", CONFIG))
    translated = candidate / "translated.html"
    translated.write_text("previous translation")
    with pytest.raises(ValueError, match="untranslated"):
        prepare_translations(tmp_path, "example", CONFIG, candidate, "cache")
    assert translated.read_text() == "previous translation"
    pending = json.loads((candidate.parent / "pending-translations.json").read_text())
    assert pending["items"] == [{"source": "New guide", "translation": ""}]
