"""Self-check for jobs.py against a local file server: venv/bin/python test_jobs.py"""

import os
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["INDEX_DATA"] = str(tmp / "data")
import jobs  # noqa: E402  (must see INDEX_DATA)

site = tmp / "site" / "movies"
site.mkdir(parents=True)
(site / "a b.mkv").write_bytes(os.urandom(3_000_000))
upstream = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=tmp / "site"))
threading.Thread(target=upstream.serve_forever, daemon=True).start()
jobs.BASE, jobs.proxy_url = f"http://127.0.0.1:{upstream.server_port}", ""
jobs.save_settings({"download_dir": str(tmp / "out"), "concurrency": 2})
jobs.start()


def wait(jid):
    for _ in range(100):
        job = jobs.q("SELECT * FROM jobs WHERE id=?", jid)[0]
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise TimeoutError(jid)


ok = wait(jobs.add("/movies/a%20b.mkv"))
assert ok["status"] == "done", ok
assert (tmp / "out" / "a b.mkv").read_bytes() == (site / "a b.mkv").read_bytes()

again = wait(jobs.add("/movies/a%20b.mkv"))
assert again["status"] == "error" and "already exists" in again["error"], again


class Ranged(SimpleHTTPRequestHandler):
    """Serves "Range: bytes=a-b" like the real proxy, which SimpleHTTPRequestHandler does not."""

    def do_GET(self):
        data = (tmp / "site" / self.path.lstrip("/")).read_bytes()
        a, b = self.headers["Range"].removeprefix("bytes=").split("-")
        b = int(b) if b else len(data) - 1
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
        self.send_header("Content-Length", str(b + 1 - int(a)))
        self.end_headers()
        self.wfile.write(data[int(a):b + 1])

    def log_message(self, *args):
        pass


ranged = ThreadingHTTPServer(("127.0.0.1", 0), Ranged)
threading.Thread(target=ranged.serve_forever, daemon=True).start()
jobs.BASE, jobs.MIN_SEGMENT = f"http://127.0.0.1:{ranged.server_port}", 500_000
(site / "big.mkv").write_bytes(os.urandom(3_000_001))  # odd size: the last segment is shorter
jobs.save_settings({"download_dir": str(tmp / "out"), "concurrency": 2, "connections": 4})
seg = wait(jobs.add("/movies/big.mkv"))
assert seg["status"] == "done" and seg["done"] == 3_000_001, seg
assert (tmp / "out" / "big.mkv").read_bytes() == (site / "big.mkv").read_bytes()
jobs.BASE = f"http://127.0.0.1:{upstream.server_port}"

missing = wait(jobs.add("/movies/nope.mkv"))
assert missing["status"] == "error" and "404" in missing["error"], missing
assert not list((tmp / "out").glob("*.part"))

for bad in ["/movies/", "/movies/..", "/movies/%2E%2E", "/movies/..%2F..%2Fescape", "movies/x.mkv"]:
    try:
        jobs.add(bad)
        raise AssertionError(f"accepted {bad}")
    except ValueError:
        pass

for bad in [{"download_dir": "relative/dir"}, {"download_dir": "/tmp", "concurrency": "x"}]:
    try:
        jobs.save_settings(bad)
        raise AssertionError(f"accepted {bad}")
    except ValueError:
        pass
curl = """curl 'https://p.111477.xyz/x' \\
  -b 'cf_clearance=Ab-1_2.x' \\
  -H 'user-agent: Mozilla/5.0 Chrome/158.0.0.0'"""
s = jobs.save_settings({"download_dir": str(tmp / "out"), "cf_clearance": curl, "user_agent": "Safari"})
assert (s["cf_clearance"], s["user_agent"]) == ("Ab-1_2.x", "Mozilla/5.0 Chrome/158.0.0.0"), s
s = jobs.save_settings({"download_dir": str(tmp / "out"), "cf_clearance": " Ab-1 ", "user_agent": "Safari"})
assert (s["cf_clearance"], s["user_agent"]) == ("Ab-1", "Safari"), s
print("jobs ok")
