"""Source normalization, translation caches, and portable snapshot storage."""

import base64
import copy
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import Request, urlopen

from lxml import etree, html

from book_render import strip_presentation


def read_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def normalize(value):
    return " ".join((value or "").split())


def doc_path(value, config, base=None):
    parsed = urlsplit(urljoin(base or config["base_url"], value))
    origin = urlsplit(config["base_url"])
    path = unquote(parsed.path).rstrip("/")
    prefix = origin.path.rstrip("/")
    if parsed.scheme not in ("http", "https") or parsed.netloc != origin.netloc:
        return None
    if not (path == prefix or path.startswith(prefix + "/")):
        return None
    if any(part in (".", "..") for part in path.split("/")):
        return None
    if any(path.startswith(skip) for skip in config["skip_prefixes"]):
        return None
    if "." in path.rsplit("/", 1)[-1]:
        return None
    return path


def page_filename(path):
    return "page-" + hashlib.sha256(path.encode()).hexdigest()[:20] + ".html"


def article_from(document, config):
    tree = html.fromstring(document)
    articles = tree.xpath(config["article_xpath"])
    if len(articles) != 1 or len(articles[0].xpath(".//h1")) != 1:
        raise ValueError("Expected exactly one documentation article and heading")
    article = copy.deepcopy(articles[0])
    strip_presentation(article)
    for node in article.xpath(".//a[@href]"):
        href = node.get("href")
        if urlsplit(href).scheme not in ("", "http", "https", "mailto"):
            node.attrib.pop("href")
        else:
            node.set("href", urljoin(config["base_url"], href) if href.startswith("/") else href)
    return article


def fingerprint(article, url):
    clone = copy.deepcopy(article)
    for node in clone.iter():
        if not isinstance(node.tag, str):
            continue
        protected = node.tag in ("pre", "code") or any(
            parent.tag in ("pre", "code") for parent in node.iterancestors()
        )
        if not protected:
            node.text = normalize(node.text) or None
            node.tail = normalize(node.tail) or None
        for attribute in ("href", "src", "poster"):
            if node.get(attribute):
                node.set(attribute, urljoin(url, node.get(attribute)))
    return hashlib.sha256(html.tostring(clone, encoding="utf-8")).hexdigest()


def write_article(path, article):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>'
        + html.tostring(article, encoding="utf-8") + b"</body></html>"
    )


def slots(article):
    for node in article.iter():
        if not isinstance(node.tag, str):
            continue
        protected = node.tag in ("pre", "code", "svg") or any(
            parent.tag in ("pre", "code", "svg") for parent in node.iterancestors()
        )
        if not protected:
            for attribute in ("text", "tail"):
                # A code element's tail belongs to its surrounding prose.
                value = getattr(node, attribute)
                if value and re.search(r"[A-Za-z]{2}", value):
                    yield node, attribute, value
        elif node.tag == "code" and not any(
            parent.tag in ("pre", "code") for parent in node.iterancestors()
        ):
            if node.tail and re.search(r"[A-Za-z]{2}", node.tail):
                yield node, "tail", node.tail
        for attribute in ("alt", "title"):
            value = node.get(attribute)
            if value and re.search(r"[A-Za-z]{2}", value):
                yield node, attribute, value


def translation_required(text, glossary):
    remainder = text
    for name in sorted(glossary, key=len, reverse=True):
        remainder = re.sub(r"(?<!\w)" + re.escape(name) + r"(?!\w)", "", remainder)
    return bool(re.search(r"[A-Za-z]{2}", remainder)) and not bool(
        re.fullmatch(r"(?:https?://|[/~.@])\S+", text)
    )


def translate_article(article, translations, glossary):
    result = copy.deepcopy(article)
    pending = set()
    for node, attribute, value in slots(result):
        key = normalize(value)
        translated = translations.get(key)
        if translated is None:
            if translation_required(key, glossary):
                pending.add(key)
            continue
        if not isinstance(translated, str) or not translated.strip():
            raise ValueError(f"Empty translation for: {key[:100]}")
        replacement = value[:len(value) - len(value.lstrip())] + translated + value[len(value.rstrip()):]
        if attribute in ("text", "tail"):
            setattr(node, attribute, replacement)
        else:
            node.set(attribute, replacement)
    assert [node.text_content() for node in article.xpath(".//code")] == [
        node.text_content() for node in result.xpath(".//code")
    ], "Translation changed code"
    return result, pending


def embed_media(article, url, asset_cache, asset_base=None, asset_map=None):
    asset_cache.mkdir(parents=True, exist_ok=True)
    for node in article.xpath(".//img | .//video"):
        attribute = "poster" if node.tag == "video" else "src"
        source = node.get(attribute, "")
        if not source:
            raise ValueError(f"Image or video without a poster: {url}")
        if source.startswith("data:image/"):
            encoded = source
        else:
            absolute = urljoin(url, source)
            path = asset_cache / (hashlib.sha256(absolute.encode()).hexdigest() + ".json")
            cached = read_json(path)
            if cached:
                encoded = cached["data"]
            else:
                if asset_base is not None:
                    local = (asset_map or {}).get(absolute, source)
                    local_path = (asset_base / local).resolve()
                    if not local_path.is_relative_to(asset_base.resolve()):
                        raise ValueError("Asset path escapes the source directory")
                    raw = local_path.read_bytes()
                    import mimetypes
                    mime = mimetypes.guess_type(local_path.name)[0] or ""
                else:
                    if urlsplit(absolute).scheme not in ("http", "https"):
                        raise ValueError("Unsupported image URL")
                    request = Request(absolute, headers={"User-Agent": "docs-to-offline/1.0"})
                    with urlopen(request, timeout=40) as response:
                        mime = response.headers.get_content_type()
                        raw = response.read(20 * 1024 * 1024 + 1)
                    if len(raw) > 20 * 1024 * 1024:
                        raise ValueError(f"Image exceeds 20 MiB: {absolute}")
                if not mime.startswith("image/"):
                    raise ValueError(f"Unexpected image MIME type: {mime} ({absolute})")
                encoded = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
                write_json(path, {"url": absolute, "data": encoded})
        node.set(attribute, encoded)
        if node.tag == "video":
            node.tag = "img"
            node.set("src", encoded)
            node.attrib.pop("poster", None)


def seed_legacy(config, legacy, cache):
    manifest = read_json(legacy / "crawl-manifest.json")
    if not manifest:
        raise ValueError(f"Missing legacy manifest: {legacy}")
    mapping = read_json(legacy / "asset-manifest.json", {})
    translations = {}
    for name in ("site-translations.json", "translations.json", "install-translations.json",
                 "site-overrides.json", "manual-translations.json"):
        translations.update(read_json(legacy / name, {}))
    translations = {normalize(key): value for key, value in translations.items()}
    records = {}
    for key, record in manifest["pages"].items():
        record = dict(record)
        original = (legacy / record["source"]).read_bytes()
        english = article_from(original, config)
        chinese = article_from((legacy / record["output"]).read_bytes(), config)
        record["hash"] = fingerprint(english, record["url"])
        for article in (english, chinese):
            embed_media(article, record["url"], cache / "media", legacy, mapping)
        write_article(cache / "current" / record["source"], english)
        write_article(cache / "current" / record["output"], chinese)
        records[key] = record
    home = html.fromstring((legacy / manifest["pages"]["/docs"]["source"]).read_bytes())
    order = list(dict.fromkeys(filter(None, (
        doc_path(value, config) for value in home.xpath(config["nav_xpath"])
    ))))
    order = [key for key in order if key in records]
    order.extend(key for key in records if key not in order)
    write_json(cache / "current/crawl-manifest.json", {"pages": records, "order": order})
    write_json(cache / "current/asset-manifest.json", {})
    write_json(cache / "translations.json", translations)
    return len(records)


def seed_published(config, published, cache):
    document = html.fromstring(published.read_bytes())
    english = document.xpath("//*[@data-content-lang='en']//section[@class='chapter']")
    chinese = document.xpath("//*[@data-content-lang='zh-CN']//section[@class='chapter']")
    if not english or len(english) != len(chinese):
        raise ValueError("Published HTML does not have matching bilingual chapters")
    urls = {}
    for section in english:
        url = section.xpath(".//*[@class='chapter-source']")[0].text_content().strip()
        urls[section.get("id").removeprefix("en-")] = url
    records, order, translations = {}, [], {}
    for en, zh in zip(english, chinese):
        url = urls[en.get("id").removeprefix("en-")]
        key = doc_path(url, config)
        if not key:
            raise ValueError(f"Published chapter outside site scope: {url}")
        articles = []
        for section in (en, zh):
            article = copy.deepcopy(section.xpath("./article")[0])
            for node in article.xpath(".//*[@class='chapter-source' or @class='chapter-number']"):
                node.drop_tree()
            for node in article.xpath(".//*[@id]"):
                node.set("id", re.sub(r"^(zh|en)-chapter-\d+--", "", node.get("id")))
            for anchor in article.xpath(".//a[starts-with(@href,'#')]"):
                match = re.fullmatch(r"#(?:zh|en)-(chapter-\d+)(?:--(.*))?", anchor.get("href"))
                if match:
                    anchor.set("href", urls[match[1]] + ("#" + match[2] if match[2] else ""))
            articles.append(article)
        en_article, zh_article = articles
        # Text slots align because both editions retain the same source DOM.
        en_slots, zh_slots = list(slots(en_article)), list(slots(zh_article))
        zh_by_path = {}
        for node in zh_article.iter():
            if isinstance(node.tag, str):
                path = zh_article.getroottree().getpath(node)
                for attr in ("text", "tail", "alt", "title"):
                    value = getattr(node, attr) if attr in ("text", "tail") else node.get(attr)
                    if value and normalize(value):
                        zh_by_path[(path, attr)] = normalize(value)
        for node, attribute, value in en_slots:
            translated = zh_by_path.get((en_article.getroottree().getpath(node), attribute))
            if translated:
                translations[normalize(value)] = translated
        filename = page_filename(key)
        record = {"url": url, "title": en_article.xpath(".//h1")[0].text_content(),
                  "source": "source-pages/" + filename, "output": filename,
                  "hash": fingerprint(en_article, url), "status": 200}
        write_article(cache / "current" / record["source"], en_article)
        write_article(cache / "current" / filename, zh_article)
        records[key] = record
        order.append(key)
    write_json(cache / "current/crawl-manifest.json", {"pages": records, "order": order})
    write_json(cache / "current/asset-manifest.json", {})
    write_json(cache / "translations.json", translations)
    return len(records)
