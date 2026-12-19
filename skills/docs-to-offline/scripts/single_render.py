import base64
import json
import mimetypes
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from lxml import etree, html
from playwright.sync_api import sync_playwright

from book_render import CSS, make_book


SCREEN_CSS = """
:root { --paper:#fff; --ink:#20242a; --muted:#65707c; --line:#e0e5eb;
  --surface:#f5f7fa; --link:#155bb0; --selected:#eaf2fd; color-scheme:light; }
:root[data-theme="dark"] { --paper:#141619; --ink:#e7e9ee; --muted:#a2aab8;
  --line:#353a43; --surface:#1d2025; --link:#8ab9f6; --selected:#26384e;
  color-scheme:dark; }
[hidden] { display:none !important; }
html,body { background:var(--paper); color:var(--ink); }
html { scroll-padding-top:85px; }
body { font:15px/1.8 "Segoe UI","Microsoft YaHei",sans-serif; }
.topbar { position:fixed; inset:0 0 auto; z-index:10; height:62px;
  display:flex; align-items:center; gap:12px; padding:8px 22px;
  background:var(--paper); border-bottom:1px solid var(--line); }
.brand { font-size:18px; font-weight:700; white-space:nowrap; margin-right:auto; }
.switches { display:flex; gap:8px; }
.segmented { display:flex; padding:2px; border:1px solid var(--line);
  border-radius:5px; gap:2px; background:var(--surface); }
button { display:inline-block !important; font:inherit; font-size:12px;
  border:0; border-radius:3px; padding:5px 9px; color:var(--muted);
  background:transparent; cursor:pointer; white-space:nowrap; line-height:1.5; }
button[aria-pressed="true"] { color:var(--ink); background:var(--paper);
  box-shadow:0 1px 3px #0002; }
button:focus-visible,a:focus-visible,input:focus-visible { outline:2px solid var(--link);
  outline-offset:3px; }
.menu { display:none !important; font-size:22px; padding:0 3px; }
.sidebar { position:fixed; top:62px; bottom:0; left:0; width:280px; z-index:8;
  overflow:auto; border-right:1px solid var(--line); background:var(--paper);
  padding:18px 14px; }
.sidebar input { width:100%; border:1px solid var(--line); border-radius:4px;
  padding:9px 10px; background:var(--surface); color:var(--ink);
  font:inherit; font-size:13px; margin-bottom:14px; }
.contents { break-after:auto; }
.contents h1 { font-size:13px; color:var(--muted); margin:0 8px 10px; }
.toc-row { padding:0; border:0; display:block; }
.toc-row .toc-num,.toc-row .toc-page { display:none; }
.toc-row a { display:block; color:var(--muted); font-size:13px;
  line-height:1.65; padding:7px 10px; border-radius:4px; }
.toc-row a:hover,.toc-row a.active { color:var(--link); background:var(--selected); }
main { margin:62px 0 0 280px; padding:36px 46px 100px; }
.book { max-width:850px; margin:auto; }
.chapter { padding:35px 0 65px; border-bottom:1px solid var(--line); }
.chapter:first-child { padding-top:0; }
h1,h2,h3,h4 { color:var(--ink); }
h1 { font-size:29px; } h2 { font-size:22px; } h3 { font-size:18px; }
.chapter-number,.chapter-source,figcaption { color:var(--muted); }
.chapter-number { font-size:12px; }
.chapter-source { font-size:11px; margin-top:-12px; }
a { color:var(--link); }
pre,:not(pre)>code { background:var(--surface); border-color:var(--line); }
pre { font-size:12px; }
td,th { border-color:var(--line); }
th { background:var(--surface); }
table { font-size:13px; }
blockquote,aside { background:var(--surface); }
img { max-height:none; }
.backdrop { display:none; }
@media(max-width:900px) {
  .menu { display:inline-block !important; }
  .topbar { padding:8px 12px; gap:8px; }
  .brand { font-size:16px; }
  .segmented button { padding:5px 7px; }
  .switches { gap:5px; }
  .sidebar { transform:translateX(-100%); width:min(300px,85vw); }
  body.drawer-open .sidebar { transform:translateX(0); }
  body.drawer-open .backdrop { display:block; position:fixed; inset:62px 0 0;
    background:#0006; z-index:7; }
  main { margin-left:0; padding:26px 20px 70px; }
  h1 { font-size:26px; } h2 { font-size:21px; }
  table { font-size:12px; } td,th { padding:6px; }
}
@media print {
  .topbar,.sidebar,.backdrop { display:none !important; }
  main { margin:0; padding:0; }
  .chapter { break-before:page; border:0; padding:0; }
  .chapter:first-child { break-before:auto; }
  html,body { background:#fff !important; color:#20242a !important; }
}
"""

JAVASCRIPT = """
(() => {
  const root = document.documentElement;
  const storageKey = 'single-doc-' + root.dataset.brand;
  let currentChapter = 'chapter-001';
  let observer;
  const filter = document.querySelector('#chapter-filter');
  const params = new URLSearchParams(location.search);
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(storageKey) || '{}'); } catch {}
  let language = params.get('lang') || saved.language || 'zh-CN';
  let theme = params.get('theme') || saved.theme || 'light';
  const prefix = lang => lang === 'en' ? 'en-' : 'zh-';
  const persist = () => {
    try { localStorage.setItem(storageKey, JSON.stringify({language, theme})); } catch {}
  };
  function observe() {
    if (observer) observer.disconnect();
    observer = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) {
        currentChapter = entry.target.id.replace(/^(zh|en)-/, '');
        document.querySelectorAll('.toc-title.active').forEach(a => a.classList.remove('active'));
        const link = document.querySelector('a[href="#' + entry.target.id + '"]');
        if (link) link.classList.add('active');
      }
    }, {rootMargin:'-70px 0px -60% 0px'});
    document.querySelectorAll('.book:not([hidden]) .chapter').forEach(e => observer.observe(e));
  }
  function setLanguage(value, jump) {
    language = value === 'en' ? 'en' : 'zh-CN';
    root.lang = language;
    document.body.classList.toggle('zh', language !== 'en');
    document.querySelectorAll('[data-content-lang]').forEach(e => {
      e.hidden = e.dataset.contentLang !== language;
    });
    document.querySelectorAll('[data-language]').forEach(b => {
      b.setAttribute('aria-pressed', String(b.dataset.language === language));
    });
    const english = language === 'en';
    filter.placeholder = english ? 'Find a chapter' : '搜索章节';
    filter.setAttribute('aria-label', filter.placeholder);
    document.querySelector('button[data-theme="light"]').textContent = english ? 'Light' : '浅色';
    document.querySelector('button[data-theme="dark"]').textContent = english ? 'Dark' : '深色';
    filter.value = '';
    document.querySelectorAll('.toc-row').forEach(e => e.hidden = false);
    persist();
    observe();
    if (jump) {
      const id = prefix(language) + currentChapter;
      history.replaceState(null, '', '#' + id);
      document.getElementById(id)?.scrollIntoView();
    }
  }
  function setTheme(value) {
    theme = value === 'dark' ? 'dark' : 'light';
    root.dataset.theme = theme;
    document.querySelectorAll('button[data-theme]').forEach(b => {
      b.setAttribute('aria-pressed', String(b.dataset.theme === theme));
    });
    persist();
  }
  document.querySelectorAll('[data-language]').forEach(b => {
    b.addEventListener('click', () => setLanguage(b.dataset.language, true));
  });
  document.querySelectorAll('button[data-theme]').forEach(b => {
    b.addEventListener('click', () => setTheme(b.dataset.theme));
  });
  const closeDrawer = () => {
    document.body.classList.remove('drawer-open');
    document.querySelector('.menu').setAttribute('aria-expanded', 'false');
  };
  document.querySelector('.menu').addEventListener('click', () => {
    const open = document.body.classList.toggle('drawer-open');
    document.querySelector('.menu').setAttribute('aria-expanded', String(open));
  });
  document.querySelector('.backdrop').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });
  document.addEventListener('click', e => {
    const anchor = e.target.closest('a[href^="#"]');
    if (!anchor) return;
    const id = decodeURIComponent(anchor.getAttribute('href').slice(1));
    const match = id.match(/^(?:zh|en)-(chapter-\\d+)/);
    if (match) currentChapter = match[1];
    if (anchor.closest('.sidebar')) closeDrawer();
  });
  filter.addEventListener('input', () => {
    const query = filter.value.toLocaleLowerCase().trim();
    document.querySelectorAll('.sidebar .toc-row').forEach(e => {
      e.hidden = !e.textContent.toLocaleLowerCase().includes(query);
    });
  });
  const hash = decodeURIComponent(location.hash.slice(1));
  const match = hash.match(/^(zh|en)-(chapter-\\d+)/);
  if (match) { language = match[1] === 'en' ? 'en' : 'zh-CN'; currentChapter = match[2]; }
  setLanguage(language, false);
  setTheme(theme);
  if (hash) requestAnimationFrame(() => document.getElementById(hash)?.scrollIntoView());
})();
"""


def create(folder, brand, stem, target):
    filename = target.name
    document = html.fromstring(
        '<html lang="zh-CN" data-theme="light"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '</head><body class="zh"></body></html>'
    )
    document.set("data-brand", filename.removesuffix(".html"))
    head, body = document.find("head"), document.find("body")
    etree.SubElement(head, "title").text = brand + " 教程"
    etree.SubElement(head, "style").text = CSS + SCREEN_CSS
    top = etree.SubElement(body, "div", {"class": "topbar"})
    etree.SubElement(top, "button", {
        "class": "menu", "type": "button", "aria-label": "目录",
        "title": "目录", "aria-expanded": "false", "aria-controls": "sidebar",
    }).text = "☰"
    etree.SubElement(top, "span", {"class": "brand"}).text = brand
    switches = etree.SubElement(top, "div", {"class": "switches"})
    for attr, values in (
        ("data-language", [("zh-CN", "中文"), ("en", "English")]),
        ("data-theme", [("light", "浅色"), ("dark", "深色")]),
    ):
        group = etree.SubElement(switches, "div", {"class": "segmented"})
        for index, (value, label) in enumerate(values):
            etree.SubElement(group, "button", {
                "type": "button", attr: value, "aria-pressed": str(index == 0).lower(),
            }).text = label
    etree.SubElement(body, "div", {"class": "backdrop"})
    sidebar = etree.SubElement(body, "div", {"class": "sidebar", "id": "sidebar"})
    etree.SubElement(sidebar, "input", {
        "id": "chapter-filter", "type": "search", "placeholder": "搜索章节",
        "aria-label": "搜索章节", "autocomplete": "off",
    })
    main = etree.SubElement(body, "main")
    chapters = 0
    for lang, prefix in (("zh-CN", "zh-"), ("en", "en-")):
        book, metadata = make_book(folder, brand, lang, stem)
        chapters = metadata["chapters"]
        for node in book.xpath("//*[@id]"):
            node.set("id", prefix + node.get("id"))
        for node in book.xpath("//a[starts-with(@href,'#')]"):
            node.set("href", "#" + prefix + node.get("href")[1:])
        contents = book.xpath("//section[@class='contents']")[0]
        contents.set("data-content-lang", lang)
        if lang == "en":
            contents.set("hidden", "")
        sidebar.append(contents)
        collection = etree.SubElement(main, "div", {
            "class": "book", "data-content-lang": lang,
        })
        if lang == "en":
            collection.set("hidden", "")
        for chapter in book.xpath("//section[@class='chapter']"):
            collection.append(chapter)
    for image in document.xpath("//img"):
        uri = urlsplit(image.get("src"))
        if uri.scheme == "file":
            path = Path(url2pathname(uri.path))
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            image.set("src", f"data:{mime};base64,{encoded}")
    etree.SubElement(body, "script").text = JAVASCRIPT
    target.write_bytes(b"<!DOCTYPE html>\n" + html.tostring(document, encoding="utf-8"))
    return target, chapters


def validate(browser, target, chapters, work):
    context = browser.new_context(offline=True, viewport={"width": 1440, "height": 1000})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(target.as_uri(), wait_until="load")
    assert page.locator('.book:not([hidden]) .chapter').count() == chapters, (
        page.locator(".book").evaluate_all(
            "els => els.map(e => [e.hidden,e.dataset.contentLang,e.children.length])"
        ), errors
    )
    assert page.locator("html").get_attribute("lang") == "zh-CN"
    assert page.locator("html").get_attribute("data-theme") == "light"
    assert not page.locator("img").evaluate_all(
        "images => images.some(i => !i.complete || !i.naturalWidth)"
    )
    page.locator('.contents:not([hidden]) .toc-title').nth(1).click()
    assert page.url.endswith("#zh-chapter-002")
    assert page.locator("#zh-chapter-002 h1").evaluate(
        "e => e.getBoundingClientRect().top >= 0 && e.getBoundingClientRect().top < innerHeight"
    )
    page.locator('[data-language="en"]').click()
    assert page.url.endswith("#en-chapter-002")
    assert page.locator("#en-chapter-002 h1").evaluate(
        "e => e.getBoundingClientRect().top >= 0 && e.getBoundingClientRect().top < innerHeight"
    )
    page.locator('button[data-theme="dark"]').click()
    page.reload(wait_until="load")
    assert page.locator("html").get_attribute("lang") == "en"
    assert page.locator("html").get_attribute("data-theme") == "dark"
    page.locator('button[data-theme="light"]').click()
    page.locator('[data-language="zh-CN"]').click()
    search_title = page.locator('.contents:not([hidden]) .toc-title').first.inner_text()
    page.locator("#chapter-filter").fill(search_title)
    assert page.locator('.contents:not([hidden]) .toc-row:not([hidden])').count() >= 1
    page.locator("#chapter-filter").fill("")
    page.screenshot(path=str(work / (target.stem + "-desktop.png")))
    page.set_viewport_size({"width": 390, "height": 844})
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
    page.locator(".menu").click()
    assert page.locator("body").evaluate("e => e.classList.contains('drawer-open')")
    page.locator('.contents:not([hidden]) .toc-title').first.click()
    assert not page.locator("body").evaluate("e => e.classList.contains('drawer-open')")
    page.screenshot(path=str(work / (target.stem + "-mobile.png")))
    assert not errors, errors
    context.close()
    return {"output": str(target), "chapters_per_language": chapters,
            "bytes": target.stat().st_size, "offline": True, "browser_errors": errors}


