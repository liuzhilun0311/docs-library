"""Bounded, resumable-by-snapshot Scrapling crawl of a documentation site."""

import logging
from urllib.parse import urljoin, urlsplit

from lxml import etree, html
from scrapling.fetchers import Fetcher, FetcherSession
from scrapling.spiders import Spider

from content_store import doc_path


def sitemap_seeds(config):
    seeds, visited = set(), set()
    pending = list(config.get("sitemaps", []))
    while pending and len(visited) < 8:
        url = pending.pop(0)
        if url in visited or urlsplit(url).netloc != urlsplit(config["base_url"]).netloc:
            continue
        visited.add(url)
        response = Fetcher.get(url, timeout=30, retries=2)
        if response.status != 200:
            continue
        tree = etree.fromstring(response.body, parser=etree.XMLParser(
            resolve_entities=False, no_network=True
        ))
        values = tree.xpath("//*[local-name()='loc']/text()")
        if etree.QName(tree).localname == "sitemapindex":
            pending.extend(values)
        else:
            seeds.update(filter(None, (doc_path(value, config) for value in values)))
    return seeds


def crawl(config, previous, work):
    host = urlsplit(config["base_url"]).netloc
    origin = urlsplit(config["base_url"])._replace(path="", query="", fragment="").geturl()
    root_path = urlsplit(config["base_url"]).path.rstrip("/")
    seeds = {root_path, *previous, *sitemap_seeds(config)}
    if len(seeds) > config["max_pages"]:
        raise ValueError("Seed count exceeds max_pages")
    scheduled = set(seeds)
    pages, failures, missing, navigation = {}, {}, set(), []

    class DocumentationSpider(Spider):
        name = "docs-to-offline"
        allowed_domains = {host}
        start_urls = [origin + path for path in sorted(seeds)]
        robots_txt_obey = True
        concurrent_requests = 3
        concurrent_requests_per_domain = 2
        download_delay = config["delay_seconds"]
        max_blocked_retries = 1
        logging_level = logging.WARNING
        log_file = str(work / "crawl.log")

        def configure_sessions(self, manager):
            manager.add("http", FetcherSession(timeout=35, retries=2, retry_delay=2))

        async def parse(self, response):
            path = doc_path(response.url, config)
            if path is None:
                return
            if response.status in (404, 410):
                missing.add(path)
                return
            document = html.fromstring(response.body)
            articles = document.xpath(config["article_xpath"])
            if response.status != 200 or len(articles) != 1 or not articles[0].xpath(".//h1"):
                failures[path] = f"HTTP {response.status}: missing article"
                return
            pages[path] = {"url": response.url, "body": response.body}
            if path == root_path:
                navigation.extend(filter(None, (
                    doc_path(value, config, response.url)
                    for value in document.xpath(config["nav_xpath"])
                )))
            print(f"Crawled {len(pages)}: {path}", flush=True)
            for href in document.xpath("//a/@href"):
                target = doc_path(href, config, response.url)
                if target and target not in scheduled:
                    if len(scheduled) >= config["max_pages"]:
                        failures[target] = "max_pages reached"
                        continue
                    scheduled.add(target)
                    yield response.follow(origin + target, callback=self.parse)

        async def on_error(self, request, error):
            failures[doc_path(request.url, config) or request.url] = str(error)

    result = DocumentationSpider().start()
    unseen = scheduled - pages.keys() - missing - failures.keys()
    for path in unseen:
        failures[path] = "Scheduled URL was not returned (including possible robots exclusion)"
    if not result.completed:
        failures["crawl"] = "Scrapling crawl did not complete"
    order = list(dict.fromkeys([root_path, *navigation]))
    order = [path for path in order if path in pages]
    order.extend(sorted(pages.keys() - set(order)))
    return {"pages": pages, "failures": failures, "missing": sorted(missing),
            "order": order}
