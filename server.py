import asyncio
import hashlib
import json
import os
import re
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import jobs
from download_page import check, fetch, parse_entries, proxy_url, session

BASE = jobs.BASE
MAIN_PAGE = "/"
HERE = Path(__file__).parent
STATIC = HERE / "static"
CACHE = jobs.DATA / "listings"  # scraped folders, kept until "Update" is pressed
CACHE.mkdir(parents=True, exist_ok=True)


def cache_file(path):
    return CACHE / (hashlib.sha1(path.encode()).hexdigest() + ".json")


def listing(path, refresh=False):
    file = cache_file(path)
    if not refresh and file.exists():
        return json.loads(file.read_text())
    data = {"path": path, "fetched": time.time(), "entries": parse_entries(asyncio.run(fetch(BASE + path)))}
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(file)  # atomic: a crash never leaves a half-written cache file
    return data


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=STATIC, **kwargs)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/jobs":
            return self.send_json(200, jobs.q("SELECT * FROM jobs ORDER BY id DESC"))
        if url.path == "/api/settings":
            return self.send_json(200, jobs.get_settings())
        if url.path == "/api/gifs":
            return self.send_json(200, sorted(p.name for p in (STATIC / "gifs").glob("*.gif")))
        if url.path not in ("/api/list", "/api/cached"):
            return super().do_GET()
        query = parse_qs(url.query)
        path = query.get("path", [MAIN_PAGE])[0]
        # path is appended to BASE, so it must not be able to change the host
        if not path.startswith("/"):
            return self.send_json(400, {"error": "path must start with /"})
        if url.path == "/api/cached":
            return self.send_json(200, {"cached": cache_file(path).exists()})
        try:
            data = listing(path, refresh=query.get("refresh") == ["1"])
            self.send_json(200, data)
        except Exception as e:
            self.send_json(502, {"error": str(e)})

    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
            path = urlparse(self.path).path
            if path == "/api/jobs":
                return self.send_json(200, {"id": jobs.add(str(body.get("path", "")), body.get("bytes"))})
            if path == "/api/jobs/clear":
                jobs.clear()
                return self.send_json(200, {})
            if path == "/api/settings":
                s = jobs.save_settings(body)
                try:  # saved either way; only the download proxy is behind the challenge, the listings are not
                    with session.get(proxy_url + BASE + MAIN_PAGE, headers={"Range": "bytes=0-0"}, stream=True, timeout=15) as r:
                        check(r)
                    s["cloudflare"] = "ok"
                except Exception as e:
                    s["cloudflare"] = str(e)
                return self.send_json(200, s)
            m = re.fullmatch(r"/api/jobs/(\d+)/(cancel|retry|remove)", path)
            if m:
                getattr(jobs, m[2])(int(m[1]))
                return self.send_json(200, {})
            self.send_json(404, {"error": "not found"})
        except ValueError as e:
            self.send_json(400, {"error": str(e)})

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    jobs.start()
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", 8001))
    print(f"http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()
