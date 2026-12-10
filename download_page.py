import asyncio
from html.parser import HTMLParser

import requests
from bs4 import BeautifulSoup

url = "https://a.111477.xyz/"
proxy_url = "https://p.111477.xyz/bulk?u="

session = requests.Session()
session.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=128))  # 8 files x 16 connections
session.headers.update(
    {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"{url}",
    }
)


async def fetch(url):
    response = await asyncio.to_thread(session.get, url, timeout=30)
    check(response)
    return response.text


def check(response):
    if response.headers.get("cf-mitigated") == "challenge":
        raise RuntimeError("Blocked by Cloudflare; paste a fresh cf_clearance cookie in Settings")
    response.raise_for_status()


def parse_rows(html):
    table = BeautifulSoup(html, "html.parser").find("table", id="fileTable")
    if table is None:
        raise ValueError("fileTable not found")
    return [[cell.get_text(strip=True) for cell in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]


class _EntryParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.entries = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr" and "data-entry" in a:
            path = a["data-url"]
            self.entries.append({"name": a["data-name"], "path": path, "dir": path.endswith("/"), "bytes": -1})
        elif tag == "td" and a.get("class") == "size" and self.entries:
            self.entries[-1]["bytes"] = int(a.get("data-sort") or -1)


def parse_entries(html):
    if 'id="fileTable"' not in html:
        raise ValueError("fileTable not found")
    parser = _EntryParser()
    parser.feed(html)
    return parser.entries


if __name__ == "__main__":
    html = asyncio.run(fetch(url))
    for row in parse_rows(html):
        print("\t".join(row))
