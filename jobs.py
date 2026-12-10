"""Download jobs (SQLite) and settings (JSON) under data/, run by worker threads like Stash's worker.py."""

import json
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import unquote

from download_page import check, proxy_url, session

BASE = "https://a.111477.xyz"
DATA = Path(os.environ.get("INDEX_DATA", Path(__file__).parent / "data"))
DATA.mkdir(parents=True, exist_ok=True)
MAX_WORKERS = 8
MAX_CONNECTIONS = 16  # ranged requests per file; the site throttles each connection, so more connections go faster
MIN_SEGMENT = 8 << 20  # smaller files are not worth splitting
DEFAULTS = {"download_dir": os.environ.get("DOWNLOAD_DIR", str(Path.home() / "Downloads")), "concurrency": 3,
            "connections": 4, "cf_clearance": "", "user_agent": "", "cookie_saved": None}

_settings_file = DATA / "settings.json"
_lock = threading.Lock()
_wake = threading.Event()
cancelled = set()

db = sqlite3.connect(DATA / "jobs.db", check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
db.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY, path TEXT, name TEXT, status TEXT, done INTEGER DEFAULT 0, total INTEGER,
  speed REAL, error TEXT, dest TEXT, created REAL
);
""")
# Downloads cut off by a restart start over.
db.execute("UPDATE jobs SET status='queued', done=0, speed=NULL WHERE status='running'")


def q(sql, *args):
    with _lock:
        return [dict(r) for r in db.execute(sql, args)]


def x(sql, *args):
    with _lock:
        return db.execute(sql, args).lastrowid


def get_settings():
    try:
        return {**DEFAULTS, **json.loads(_settings_file.read_text())}
    except (FileNotFoundError, ValueError):
        return dict(DEFAULTS)


def apply_cloudflare(s):
    # cf_clearance only passes Cloudflare together with the user agent of the browser that earned it
    if s["user_agent"]:
        session.headers["User-Agent"] = s["user_agent"]
    session.cookies.set("cf_clearance", s["cf_clearance"] or None, domain=".111477.xyz")


apply_cloudflare(get_settings())


def save_settings(body):
    folder = Path(str(body.get("download_dir", "")).strip()).expanduser()
    if not folder.is_absolute():
        raise ValueError("Download folder must be an absolute path, e.g. ~/Downloads or /Volumes/Media")
    try:
        concurrency = min(max(int(body.get("concurrency", DEFAULTS["concurrency"])), 1), MAX_WORKERS)
        connections = min(max(int(body.get("connections", DEFAULTS["connections"])), 1), MAX_CONNECTIONS)
    except (TypeError, ValueError):
        raise ValueError("Files at once and connections per file must be numbers")
    # the field takes a bare cookie or a whole "Copy as cURL" command; the command also carries the matching user agent
    raw = str(body.get("cf_clearance", "")).strip()
    cookie = re.search(r"cf_clearance=([^;'\"\s]+)", raw)
    ua = re.search(r"user-agent: ([^'\"\n]+)", raw, re.I)
    s = {"download_dir": str(folder), "concurrency": concurrency, "connections": connections,
         "cf_clearance": cookie[1] if cookie else raw, "user_agent": (ua[1] if ua else str(body.get("user_agent", ""))).strip()}
    if re.search(r"[\s;'\"]", s["cf_clearance"]):
        raise ValueError("Paste the cf_clearance value or a curl command that contains it")
    old = get_settings()
    s["cookie_saved"] = old["cookie_saved"] if s["cf_clearance"] == old["cf_clearance"] else time.time()
    tmp = _settings_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=2))
    tmp.replace(_settings_file)  # atomic, a crash never leaves half a file
    apply_cloudflare(s)
    _wake.set()  # a higher limit can start queued jobs right away
    return s


def add(path, size=None):
    """Queue a download of a file path on BASE; the file name comes from the path, never from the client."""
    name = unquote(path.rsplit("/", 1)[-1])
    # %2F would decode to "/" and let the name escape the download folder
    if not path.startswith("/") or path.endswith("/") or name in ("", ".", "..") or name != Path(name).name or "\\" in name:
        raise ValueError("not a file path")
    jid = x("INSERT INTO jobs (path, name, status, total, created) VALUES (?,?,'queued',?,?)", path, name, size, time.time())
    _wake.set()
    return jid


def cancel(jid):
    x("UPDATE jobs SET status='cancelled' WHERE id=? AND status='queued'", jid)
    if q("SELECT status FROM jobs WHERE id=?", jid) == [{"status": "running"}]:
        cancelled.add(jid)  # the running download checks this between chunks


def retry(jid):
    x("UPDATE jobs SET status='queued', done=0, speed=NULL, error=NULL WHERE id=? AND status IN ('error','cancelled')", jid)
    _wake.set()


def remove(jid):
    x("DELETE FROM jobs WHERE id=? AND status NOT IN ('queued','running')", jid)


def clear():
    x("DELETE FROM jobs WHERE status IN ('done','cancelled')")


def run(job):
    jid = job["id"]
    settings = get_settings()
    dest = Path(settings["download_dir"]) / job["name"]
    part = dest.with_name(dest.name + ".part")
    # same URL the site's own download button opens (downloadViaProxy)
    url = proxy_url + BASE + job["path"]
    x("UPDATE jobs SET dest=? WHERE id=?", str(dest), jid)
    got, got_lock, stop = [0], threading.Lock(), threading.Event()

    def segment(start, end, r=None):
        """Write bytes start..end (None: to the end) into part; r is an already open response for start 0."""
        r = r or session.get(url, stream=True, timeout=30, headers={"Range": f"bytes={start}-{end}"})
        with r, open(part, "r+b") as f:
            check(r)
            if start and r.status_code != 206:
                raise RuntimeError("server ignored the byte range")
            f.seek(start)
            left = None if end is None else end + 1 - start
            for chunk in r.iter_content(1 << 20):
                if jid in cancelled or stop.is_set():
                    raise InterruptedError
                if left is not None:
                    chunk = chunk[:left]
                    left -= len(chunk)
                f.write(chunk)
                with got_lock:
                    got[0] += len(chunk)
                if left == 0:
                    break

    try:
        if dest.exists():
            raise RuntimeError(f"{dest} already exists")
        dest.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(b"")
        first = session.get(url, stream=True, timeout=30, headers={"Range": "bytes=0-"})
        ranged = first.status_code == 206 and re.fullmatch(r"bytes 0-\d+/(\d+)", first.headers.get("content-range", ""))
        total = int(ranged[1]) if ranged else int(first.headers.get("content-length") or 0) or job["total"]
        # without range support the file comes as one stream, like the site's own button
        n = max(1, min(settings["connections"], total // MIN_SEGMENT)) if ranged else 1
        size = -(-total // n)
        ranges = [(i * size, min(total, (i + 1) * size) - 1) for i in range(n)] if n > 1 else [(0, None)]
        with ThreadPoolExecutor(n) as pool:
            futures = [pool.submit(segment, a, b, first if i == 0 else None) for i, (a, b) in enumerate(ranges)]
            mark, mark_done = time.time(), 0
            while True:
                finished, pending = wait(futures, 0.5, FIRST_EXCEPTION)
                speed = (got[0] - mark_done) / (time.time() - mark)
                x("UPDATE jobs SET done=?, total=?, speed=? WHERE id=?", got[0], total, speed, jid)
                mark, mark_done = time.time(), got[0]
                if not pending or any(f.exception() for f in finished):
                    break
            stop.set()  # one segment failed: the others stop too
        errors = [f.exception() for f in futures if f.exception()]
        if errors:  # the real failure, not the InterruptedError of the segments it stopped
            raise next((e for e in errors if not isinstance(e, InterruptedError)), errors[0])
        if ranged and got[0] != total:
            raise RuntimeError(f"connection closed early ({got[0]} of {total} bytes)")
        part.replace(dest)
        x("UPDATE jobs SET status='done', done=?, total=?, speed=NULL WHERE id=?", got[0], total or got[0], jid)
    except InterruptedError:
        part.unlink(missing_ok=True)
        x("UPDATE jobs SET status='cancelled', speed=NULL WHERE id=?", jid)
    except Exception as e:
        part.unlink(missing_ok=True)
        x("UPDATE jobs SET status='error', error=?, speed=NULL WHERE id=?", str(e), jid)
    finally:
        cancelled.discard(jid)


def claim():
    with _lock:
        running = db.execute("SELECT COUNT(*) FROM jobs WHERE status='running'").fetchone()[0]
        if running >= get_settings()["concurrency"]:
            return None
        row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
        if row:
            db.execute("UPDATE jobs SET status='running', error=NULL WHERE id=?", (row["id"],))
        return dict(row) if row else None


def loop():
    while True:
        job = claim()
        if job:
            run(job)
            _wake.set()  # a slot freed up
        else:
            _wake.wait(2)
            _wake.clear()


def start():
    for _ in range(MAX_WORKERS):
        threading.Thread(target=loop, daemon=True).start()
