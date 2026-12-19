import copy
import json
import re
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import pymupdf as fitz
from review_zh import review
from lxml import etree, html
from playwright.sync_api import sync_playwright


CSS = """
@page { size: A4; }
* { box-sizing: border-box; }
html { color-scheme: light; background: white; }
body { margin: 0; color: #20242a; background: white;
  font: 10.5pt/1.65 "Segoe UI", "Microsoft YaHei", sans-serif;
  letter-spacing: 0; overflow-wrap: anywhere; }
body.zh { font-family: "Microsoft YaHei", "Segoe UI", sans-serif; }
h1,h2,h3,h4 { color: #101418; line-height: 1.4; break-after: avoid;
  page-break-after: avoid; font-weight: 650; }
h1 { font-size: 23pt; margin: 0 0 7mm; }
h2 { font-size: 15pt; margin: 8mm 0 3mm; }
h3 { font-size: 12pt; margin: 6mm 0 2mm; }
h4 { font-size: 11pt; margin: 5mm 0 2mm; }
p { margin: 2.5mm 0; orphans: 3; widows: 3; }
a { color: #155bb0; text-decoration: none; }
ul,ol { margin: 3mm 0; padding-left: 6mm; }
li { margin: 1.2mm 0; orphans: 2; widows: 2; }
li > p { margin: 1.5mm 0; }
strong { font-weight: 650; }
code,kbd,samp { font-family: Consolas, "Microsoft YaHei", monospace; font-size: .88em; }
:not(pre) > code { background: #f1f3f5; border: 1px solid #e4e7eb;
  border-radius: 2px; padding: 0 .6mm; box-decoration-break: clone; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; word-break: break-word;
  background: #f5f6f8; border: 1px solid #dfe3e8; border-radius: 4px;
  padding: 3mm; margin: 4mm 0; font-size: 8.5pt; line-height: 1.55; }
pre code { font-size: inherit; white-space: inherit; }
pre span { white-space: inherit; }
pre code > .line { display: block; }
table { width: 100%; border-collapse: collapse; table-layout: auto;
  margin: 4mm 0; font-size: 9pt; line-height: 1.5; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
td,th { border: 1px solid #dce0e5; padding: 2mm; text-align: left;
  vertical-align: top; overflow-wrap: anywhere; }
th { background: #edf1f5; font-weight: 650; }
td code,th code { font-size: 8pt; }
blockquote,aside { margin: 4mm 0; border-left: 3px solid #769bc2;
  background: #f2f6fa; padding: 2.5mm 4mm; }
blockquote > :first-child, aside > :first-child { margin-top: 0; }
blockquote > :last-child, aside > :last-child { margin-bottom: 0; }
figure { margin: 5mm 0; break-inside: avoid; }
img,video { display: block; max-width: 100%; height: auto;
  max-height: 190mm; object-fit: contain; margin: 3mm auto; }
figcaption { font-size: 9pt; color: #626b78; line-height: 1.5; }
hr { border: 0; border-top: 1px solid #dce0e5; margin: 5mm 0; }
article,article > div,header { display: block; width: auto; max-width: none; }
button,nav,script,svg[aria-hidden="true"] { display: none !important; }
.chapter { break-before: page; }
.chapter-number { display: block; font-size: 10pt; color: #586c83;
  margin-bottom: 2mm; font-weight: 500; }
.chapter-source { color: #707985; font-size: 8pt; margin: -3mm 0 7mm; }
.cover { min-height: 235mm; padding-top: 42mm; break-after: page; }
.cover .brand { font-size: 38pt; line-height: 1.15; margin: 0 0 8mm; }
.cover .subtitle { font-size: 22pt; margin: 0 0 12mm; color: #344e6b; }
.cover .edition { font-size: 13pt; color: #586575; }
.cover .rule { width: 30mm; border-top: 3px solid #2b6ba8; margin: 16mm 0; }
.contents { break-after: page; }
.contents h1 { font-size: 23pt; }
.toc-row { display: flex; gap: 3mm; align-items: baseline;
  padding: 1.4mm 0; border-bottom: 1px solid #eef0f3; break-inside: avoid; }
.toc-num { color: #768393; width: 7mm; flex-shrink: 0; }
.toc-title { flex: 1; color: #233f60; }
.toc-page { width: 9mm; text-align: right; font-variant-numeric: tabular-nums; }
.media-link { font-size: 9pt; color: #65707c; }
"""


def ordered_records(folder, manifest):
    records = manifest["pages"]
    if manifest.get("order"):
        return [(key, records[key]) for key in manifest["order"] if key in records]
    homepage = html.fromstring((folder / records["/docs"]["output"]).read_bytes())
    inverse = {item["output"]: key for key, item in records.items()}
    paths = ["/docs"]
    for anchor in homepage.xpath("//aside//a[@data-local-doc]"):
        filename = unquote(urlsplit(anchor.get("href", "")).path)
        key = inverse.get(filename)
        if key and key not in paths:
            paths.append(key)
    paths.extend(key for key in records if key not in paths)
    return [(key, records[key]) for key in paths]


def strip_presentation(article):
    for node in article.xpath(
        "./div[.//button[contains(., 'Copy page as Markdown')]]"
    ):
        node.drop_tree()
    for node in article.xpath(
        ".//script | .//nav | .//button | .//svg | .//iframe | .//style"
    ):
        if node.getparent() is not None:
            node.drop_tree()
    # Styling is supplied by the print layout; semantic markup and code survive.
    for node in article.iter():
        if not isinstance(node.tag, str):
            continue
        for attribute in list(node.attrib):
            if attribute not in (
                "href", "src", "poster", "alt", "title", "id",
                "colspan", "rowspan", "start", "reversed",
            ):
                del node.attrib[attribute]


def make_book(folder, brand, lang, stem):
    folder = Path(folder)
    manifest = json.loads((folder / "crawl-manifest.json").read_text(encoding="utf-8"))
    assets = json.loads((folder / "asset-manifest.json").read_text(encoding="utf-8"))
    records = ordered_records(folder, manifest)
    chapters = {key: f"chapter-{index:03}" for index, (key, _) in enumerate(records, 1)}
    filenames = {record["output"]: key for key, record in records}
    chinese = lang == "zh-CN"
    label = "中文教程" if chinese else "User Guide"
    edition = "中文版 · 浅色排版" if chinese else "English edition · Light layout"
    doc = html.fromstring('<html><head><meta charset="utf-8"></head><body></body></html>')
    doc.set("lang", lang)
    head, body = doc.find("head"), doc.find("body")
    etree.SubElement(head, "title").text = f"{brand} - {label}"
    etree.SubElement(head, "style").text = CSS
    body.set("class", "zh" if chinese else "en")
    cover = etree.SubElement(body, "section", {"class": "cover"})
    etree.SubElement(cover, "h1", {"class": "brand"}).text = brand
    etree.SubElement(cover, "p", {"class": "subtitle"}).text = label
    etree.SubElement(cover, "p", {"class": "edition"}).text = edition
    etree.SubElement(cover, "div", {"class": "rule"})
    contents = etree.SubElement(body, "section", {"class": "contents"})
    etree.SubElement(contents, "h1").text = "目录" if chinese else "Contents"
    expected_code = 0
    expected_images = 0
    titles = []
    for index, (key, record) in enumerate(records, 1):
        source = folder / (record["output"] if chinese else record["source"])
        page = html.fromstring(source.read_bytes())
        article = copy.deepcopy(page.xpath("//article")[0])
        if chinese and brand in ("Orca", "T3 Code"):
            original = html.fromstring((folder / record["source"]).read_bytes())
            review(original.xpath("//article")[0], article)
        source_code = [node.text_content() for node in article.xpath(".//code")]
        expected_code += len(article.xpath(".//code"))
        strip_presentation(article)
        assert source_code == [node.text_content() for node in article.xpath(".//code")]
        chapter_id = chapters[key]
        heading = article.xpath(".//h1")[0]
        title = " ".join(heading.text_content().split())
        titles.append(title)
        original_heading_id = heading.get("id")
        for element in article.xpath(".//*[@id]"):
            element.set("id", chapter_id + "--" + element.get("id"))
        for anchor in article.xpath(".//a[@href]"):
            href = anchor.get("href")
            parsed = urlsplit(href)
            target = None
            if not parsed.scheme and not parsed.netloc:
                target = filenames.get(unquote(parsed.path))
                if not parsed.path:
                    target = key
            absolute = urlsplit(urljoin(record["url"], href))
            if absolute.netloc == urlsplit(record["url"]).netloc:
                if absolute.path.rstrip("/") in chapters:
                    target = absolute.path.rstrip("/")
            if target:
                destination = chapters[target]
                if parsed.fragment:
                    destination += "--" + unquote(parsed.fragment)
                anchor.set("href", "#" + destination)
            elif not parsed.scheme:
                anchor.set("href", urljoin(record["url"], href))
        for image in article.xpath(".//img | .//video"):
            attribute = "poster" if image.tag == "video" else "src"
            value = image.get(attribute, "")
            absolute = urljoin(record["url"], value)
            local = assets.get(absolute)
            candidate = folder / (local or unquote(urlsplit(value).path))
            if candidate.is_file():
                image.set(attribute, candidate.resolve().as_uri())
                if image.tag == "img":
                    expected_images += 1
            elif value.startswith("data:"):
                pass
            elif image.tag == "img":
                raise RuntimeError(f"Missing image: {key} {value}")
            if image.tag == "video":
                if image.get("poster"):
                    replacement = etree.Element("img", src=image.get("poster"))
                    image.getparent().replace(image, replacement)
        row = etree.SubElement(contents, "div", {"class": "toc-row"})
        etree.SubElement(row, "span", {"class": "toc-num"}).text = f"{index:02}"
        etree.SubElement(row, "a", {"class": "toc-title", "href": "#" + chapter_id}).text = title
        etree.SubElement(row, "span", {"class": "toc-page", "data-chapter": str(index)}).text = ""
        section = etree.SubElement(body, "section", {"class": "chapter", "id": chapter_id})
        number = etree.Element("span", {"class": "chapter-number"})
        number.text = (f"第 {index:02} 章" if chinese else f"Chapter {index:02}")
        heading.insert(0, number)
        if heading.text:
            number.tail = heading.text
            heading.text = None
        # Keep the original heading id so inbound fragment links still work.
        if original_heading_id:
            heading.set("id", chapter_id + "--" + original_heading_id)
        section.append(article)
        source_note = etree.Element("p", {"class": "chapter-source"})
        source_note.text = record["url"]
        heading.addnext(source_note)
    actual_code = len(doc.xpath("//article//code"))
    assert actual_code == expected_code, (actual_code, expected_code)
    identifiers = {node.get("id") for node in doc.xpath("//*[@id]")}
    assert all(
        node.get("href")[1:] in identifiers
        for node in doc.xpath("//a[starts-with(@href, '#')]")
    ), "A chapter link has no matching destination"
    name = stem + "-" + lang
    return doc, {
        "name": name, "brand": brand, "lang": lang, "chapters": len(records),
        "code_elements": expected_code, "images": expected_images,
        "titles": titles,
    }


def save_html(doc, path):
    path.write_bytes(b"<!DOCTYPE html>\n" + html.tostring(doc, encoding="utf-8"))


def validate_pdf(path, info, work):
    pdf = fitz.open(path)
    text = "\n".join(page.get_text() for page in pdf)
    bookmarks = pdf.get_toc()
    chapter_marks = [row for row in bookmarks if row[0] == 1][2:]
    assert len(chapter_marks) == info["chapters"], (path.name, len(chapter_marks))
    assert "\ufffd" not in text, f"Replacement character: {path}"
    empty_pages = [i + 1 for i, page in enumerate(pdf) if len(page.get_text().strip()) < 20]
    assert not empty_pages, (path.name, empty_pages)
    all_links = [link for page in pdf for link in page.get_links()]
    internal = [link for link in all_links if link.get("page", -1) >= 0]
    assert len(internal) >= info["chapters"]
    sample_pages = sorted({0, 1, chapter_marks[0][2] - 1,
                           chapter_marks[min(8, len(chapter_marks) - 1)][2] - 1,
                           len(pdf) // 2, len(pdf) - 1})
    samples = []
    for page_number in sample_pages:
        image = work / f"{info['name']}-page-{page_number + 1:03}.png"
        pdf[page_number].get_pixmap(matrix=fitz.Matrix(1.2, 1.2), alpha=False).save(image)
        samples.append(str(image))
    result = {**info, "pages": len(pdf), "bytes": path.stat().st_size,
              "internal_links": len(internal), "bookmarks": len(bookmarks),
              "samples": samples, "output": str(path)}
    print(json.dumps({k: result[k] for k in ("name", "pages", "chapters", "bytes", "internal_links")},
                     ensure_ascii=False), flush=True)
    return result


def print_book(browser, folder, brand, lang, stem, destination, work):
    doc, info = make_book(folder, brand, lang, stem)
    source = work / (info["name"] + ".html")
    save_html(doc, source)
    page = browser.new_page(viewport={"width": 1000, "height": 1200})
    try:
        page.goto(source.as_uri(), wait_until="load", timeout=120000)
        page.evaluate("document.fonts.ready")
        assert not page.locator("img").evaluate_all(
            "items => items.some(i => !i.complete || !i.naturalWidth)"
        ), "An image is missing from the PDF source"
        options = dict(
            format="A4", margin={"top": "17mm", "bottom": "18mm",
                                "left": "17mm", "right": "17mm"},
            print_background=True, display_header_footer=True,
            header_template="<span></span>",
            footer_template=(
                '<div style="font-family:Arial;font-size:8px;color:#738092;'
                'width:100%;margin:0 64px;display:flex;justify-content:space-between">'
                f'<span>{brand} | {"Chinese" if lang == "zh-CN" else "English"}</span>'
                '<span><span class="pageNumber"></span> / '
                '<span class="totalPages"></span></span></div>'
            ),
            outline=True, tagged=True,
        )
        page.pdf(path=str(destination), **options)
        with fitz.open(destination) as draft:
            marks = [mark for mark in draft.get_toc() if mark[0] == 1][2:]
        assert len(marks) == info["chapters"], "Missing chapter bookmarks"
        for index, mark in enumerate(marks, 1):
            doc.xpath(f"//span[@data-chapter='{index}']")[0].text = str(mark[2])
        save_html(doc, source)
        page.reload(wait_until="load")
        page.evaluate("document.fonts.ready")
        page.pdf(path=str(destination), **options)
    finally:
        page.close()
    result = validate_pdf(destination, info, work)
    with fitz.open(destination) as final:
        final_marks = [mark for mark in final.get_toc() if mark[0] == 1][2:]
    assert [mark[2] for mark in marks] == [mark[2] for mark in final_marks]
    return result
