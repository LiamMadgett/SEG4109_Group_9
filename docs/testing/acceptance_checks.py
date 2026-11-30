#!/usr/bin/env python3
"""Runtime checks behind DYNAMIC_ANALYSIS.md (WBS 1.9.3, 1.9.4).

    .venv/Scripts/python docs/testing/acceptance_checks.py
    .venv/Scripts/python docs/testing/acceptance_checks.py --labels labels.csv

Builds a temporary database and a synthetic 12-month ingestion file, then
measures page load times over HTTP, cycle time, peak memory, tagging share,
access by role, hostile filter input and personal-data removal. It makes no
network calls and does not touch trfd.db or data/reviews.jsonl. With --labels
(columns text,label) it also measures sentiment agreement (TR3).
"""
import argparse
import csv
import json
import logging
import os
import random
import re
import statistics
import sys
import tempfile
import threading
import time
import tracemalloc
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
WORK = Path(tempfile.mkdtemp(prefix="trfd-checks-"))
os.environ["TRFD_DB"] = str(WORK / "checks.db")
os.environ["TRFD_REVIEWS_FILE"] = str(WORK / "reviews.jsonl")
os.environ.pop("TRFD_SCHEDULER", None)

from werkzeug.serving import make_server  # noqa: E402

from app import app  # noqa: E402
from trfd import collectors, pipeline, sentiment, store, tagging  # noqa: E402

logging.getLogger("werkzeug").setLevel(logging.ERROR)
ITEMS = 8760  # one item per hour for 12 months
ROLES = (None, "executive", "staff", "admin")
PAGES = ("/", "/?days=365", "/feedback", "/feedback?route=1&sentiment=negative",
         "/feedback?q=late", "/feedback/1", "/api/hotspots", "/api/feedback")

PII = [  # text, part that must not be stored, what it is
    ("Call me at 613-555-0142", "555-0142", "phone, dashes"),
    ("Call me at (613) 555 0142", "555 0142", "phone, brackets and spaces"),
    ("Call me at 613.555.0142", "555.0142", "phone, dots"),
    ("Write to jane.doe@example.com", "jane.doe", "email"),
    ("Ask @transit_fan about the 88", "transit_fan", "@ handle"),
    ("Ask u/transit_fan about the 88", "transit_fan", "Reddit handle, u/name"),
    ("Ask /u/transit_fan about the 88", "transit_fan", "Reddit handle, /u/name"),
    ("See reddit.com/user/transit_fan", "transit_fan", "profile link, /user/name"),
    ("See https://www.reddit.com/u/transit_fan", "transit_fan", "profile link, /u/name"),
    ("My driver Jean Tremblay on the 88 was rude", "Jean Tremblay", "person's name"),
]
HOSTILE = ("' OR '1'='1", "1; DROP TABLE feedback;--", "\"; --", "%' OR 1=1 --",
           "x' UNION SELECT password_hash,1,1,1,1,1,1,1,1,1,1,1 FROM users--")


def heading(text):
    print(f"\n## {text}")


def synthetic_year():
    """12 months of live-format records, in the shape the Node package writes."""
    rng = random.Random(4105)
    words = ["late again", "packed", "dirty", "clean", "on time", "broken elevator",
             "rude driver", "friendly driver", "cancelled", "smooth ride"]
    now = datetime.now(timezone.utc)
    with open(WORK / "reviews.jsonl", "w", encoding="utf-8") as f:
        for i in range(ITEMS):
            place = rng.choice([f"The {rng.choice(tagging.ROUTES)['route_id']} bus",
                                f"{rng.choice(tagging.STOP_NAMES)} station", "The bus"])
            f.write(json.dumps({
                "id": f"check:{i}", "recordType": "review",
                "source": rng.choice(["reddit", "app-store"]), "title": "",
                "text": f"{place} was {rng.choice(words)}, report {i}",
                "publishedAt": (now - timedelta(hours=i)).isoformat()}) + "\n")


def check_cycle():
    heading(f"TR8: pipeline cycle on {ITEMS:,} live-format records (12 months)")
    synthetic_year()
    began = time.perf_counter()
    stored, _ = pipeline.run_cycle()
    print(f"first cycle: {stored:,} records stored in {time.perf_counter() - began:.2f} s")
    times = []
    for _ in range(5):
        began = time.perf_counter()
        again, _ = pipeline.run_cycle()
        times.append(time.perf_counter() - began)
        assert again == 0, "a repeated cycle stored duplicates"
    print(f"5 repeated cycles: 0 new records each, {min(times):.2f} to {max(times):.2f} s")
    tracemalloc.start()
    pipeline.run_cycle()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(f"peak Python memory in one cycle: {peak / 1e6:.0f} MB")
    conn = store.connect()
    print("integrity_check:", conn.execute("PRAGMA integrity_check").fetchone()[0],
          "| foreign_key_check rows:", len(conn.execute("PRAGMA foreign_key_check").fetchall()))
    conn.close()


def check_pages(runs=20):
    heading(f"TR7: page load over HTTP with {ITEMS:,} records, {runs} requests per page")
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    form = browser.open(base + "/login").read().decode()
    token = re.search(r'name="csrf" value="([^"]+)"', form).group(1)
    browser.open(base + "/login", urlencode({
        "username": "executive", "password": store.DEMO_PASSWORD, "csrf": token}).encode())
    print("| Page | Median (ms) | Slowest (ms) | Size (KB) |\n| :--- | ---: | ---: | ---: |")
    for page in PAGES:
        times, size = [], 0
        for _ in range(runs):
            began = time.perf_counter()
            size = len(browser.open(base + page).read())
            times.append(1000 * (time.perf_counter() - began))
        print(f"| `{page}` | {statistics.median(times):.0f} | {max(times):.0f}"
              f" | {size / 1024:,.0f} |")
    server.shutdown()


def check_tagging():
    heading("Acceptance criterion 3: share of items tagged to a route or stop automatically")
    raw = json.loads(collectors.SAMPLE_FILE.read_text(encoding="utf-8"))
    records = pipeline.process(raw)
    specific = [r for r in records if r["category"] not in tagging.SYSTEM_WIDE]
    located = sum(bool(r["route"] or r["stop"]) for r in specific)
    everything = sum(bool(r["route"] or r["stop"]) for r in records)
    print(f"sample dataset: {len(raw)} raw, {len(records)} after the filters")
    print(f"location-specific items: {located} of {len(specific)}"
          f" ({located / len(specific):.0%}) tagged; all items: {everything} of {len(records)}"
          f" ({everything / len(records):.0%})")
    print("sentiment labels:", dict(Counter(r["sentiment"] for r in records)))


def signed_in(role):
    client = app.test_client()
    with client.session_transaction() as s:
        s["csrf"] = "t"
    if role:
        client.post("/login", data={"username": role, "password": store.DEMO_PASSWORD,
                                    "csrf": "t"})
        with client.session_transaction() as s:
            s["csrf"] = "t"
    return client


def check_roles():
    heading("TR6: response code by role")
    clients = [signed_in(role) for role in ROLES]
    requests = [("GET", path, None) for path in (
        "/health", "/", "/feedback", "/feedback/1", "/admin", "/api/feedback",
        "/api/hotspots")]
    requests += [("POST", "/feedback/1", {"csrf": "t", "sentiment": "neutral", "route": "1",
                                          "stop": "", "category": "delays"}),
                 ("POST", "/api/feedback/1/override", "json"),
                 ("POST", "/admin/settings", {"csrf": "t"}),
                 ("POST", "/admin/users", {"csrf": "t"}),
                 ("POST", "/admin/users/999/delete", {"csrf": "t"})]
    print("| Request | Signed out | executive | staff | admin |\n"
          "| :--- | :--- | :--- | :--- | :--- |")
    for method, path, data in requests:
        row = []
        for client in clients:
            body = {"json": {"category": "delays"}} if data == "json" else {"data": data}
            response = client.open(path, method=method, **body)
            to_login = "/login" in response.headers.get("Location", "")
            row.append("302 to sign in" if to_login else str(response.status_code))
        print(f"| {method} `{path}` | " + " | ".join(row) + " |")


def check_hostile_input():
    heading("Security: hostile filter values (SQL injection probes)")
    client = signed_in("staff")
    conn = store.connect()
    before = (store.count(conn), len(store.list_users(conn)))
    probes = leaks = 0
    for key in store.FILTERS + ("q", "days", "needs_review"):
        for value in HOSTILE:
            for page in ("/", "/feedback", "/api/feedback"):
                response = client.get(f"{page}?{key}={quote(value)}")
                probes += 1
                leaks += response.status_code != 200 or b"scrypt:" in response.data
    rejected = [client.post("/api/feedback/1/override", json={key: value}).status_code
                for key in store.EDITABLE for value in HOSTILE]
    after = (store.count(conn), len(store.list_users(conn)))
    conn.close()
    print(f"{probes} GET probes: {leaks} errors or leaks. {len(rejected)} override probes:"
          f" {dict(Counter(rejected))}. Rows and users unchanged: {before == after}")
    found = client.get("/api/feedback?q=" + quote("%' OR 1=1 --")).get_json()
    print(f"injection in the text search returns {len(found)} items (treated as plain text)")


def check_pii():
    heading("TR9: personal data in the post text")
    print("| Text contains | Removed before storage |\n| :--- | :--- |")
    for text, secret, kind in PII:
        print(f"| {kind} | {'yes' if secret not in pipeline.scrub_pii(text) else '**no**'} |")


def check_sentiment(path):
    heading("TR3: sentiment agreement with the labelled validation set")
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("text") and r.get("label")]
    pairs = Counter((r["label"].strip().lower(), sentiment.score(r["text"])[0]) for r in rows)
    agree = sum(n for (label, scored), n in pairs.items() if label == scored)
    print(f"{agree} of {len(rows)} items agree ({agree / len(rows):.1%}); target 80%")
    print("| Team label | " + " | ".join(f"scored {s}" for s in store.SENTIMENTS) + " |\n"
          "| :--- | ---: | ---: | ---: |")
    for label in store.SENTIMENTS:
        print(f"| {label} | " + " | ".join(str(pairs[label, s]) for s in store.SENTIMENTS) + " |")


def main():
    parser = argparse.ArgumentParser(description="TRFD runtime acceptance checks")
    parser.add_argument("--labels", help="CSV with columns text,label (TR3)")
    args = parser.parse_args()
    print(f"Python {sys.version.split()[0]}, {datetime.now():%Y-%m-%d %H:%M}")
    check_cycle()
    check_pages()
    check_tagging()
    check_roles()
    check_hostile_input()
    check_pii()
    if args.labels:
        check_sentiment(args.labels)


if __name__ == "__main__":
    main()
