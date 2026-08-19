#!/usr/bin/env python3
"""
probe_seats.py  --  reconnaissance, not a monitor.

Fetches ONE showtime's page from AMC and reports how (or whether) seat
availability is exposed. Run this once, read the summary, and use it to
decide what a real per-seat monitor can actually be built on.

It makes ~3 requests total and changes nothing.

Set SHOWTIME_ID to the number at the end of a showtime link, e.g.
https://www.amctheatres.com/showtimes/134717194  ->  SHOWTIME_ID=134717194
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from bs4 import BeautifulSoup
from curl_cffi import requests as cf

SHOWTIME_ID = os.environ.get("SHOWTIME_ID", "").strip()
OUT = Path("probe_output")
SEAT_WORDS = ("seat", "row", "soldout", "sold_out", "unavailable", "occupied",
              "reserved", "available", "capacity")


def get(url: str, label: str) -> tuple[object | None, str]:
    print(f"\n>>> {label}\n    GET {url}")
    try:
        r = cf.get(url, impersonate="chrome", timeout=30, allow_redirects=True,
                   headers={"Accept-Language": "en-US,en;q=0.9"})
    except Exception as e:
        print(f"    FAILED: {type(e).__name__}: {e}")
        return None, ""
    body = r.text or ""
    print(f"    status      : {r.status_code}")
    print(f"    final url   : {r.url}")
    print(f"    content-type: {r.headers.get('content-type', '?')}")
    print(f"    size        : {len(body):,} chars")
    if r.status_code >= 400:
        print(f"    first 200   : {body[:200]!r}")
    return r, body


def find_json_blobs(html: str) -> list[tuple[str, object]]:
    """Modern sites embed their data as JSON in <script> tags. Pull those out."""
    soup = BeautifulSoup(html, "html.parser")
    blobs = []
    for i, tag in enumerate(soup.find_all("script")):
        raw = (tag.string or "").strip()
        if not raw or len(raw) < 40:
            continue
        t = (tag.get("type") or "").lower()
        ident = tag.get("id") or f"script#{i}"
        candidate = None
        if t in ("application/json", "application/ld+json"):
            candidate = raw
        else:
            m = re.search(r"=\s*(\{.*\})\s*;?\s*$", raw, re.S)   # var X = {...}
            if m:
                candidate = m.group(1)
        if not candidate:
            continue
        try:
            blobs.append((ident, json.loads(candidate)))
        except Exception:
            continue
    return blobs


def walk_for_seats(obj, path="$", hits=None, depth=0):
    """Report any part of the data whose key name looks seat-related."""
    if hits is None:
        hits = []
    if depth > 8 or len(hits) >= 25:
        return hits
    if isinstance(obj, dict):
        for k, v in obj.items():
            if any(w in k.lower() for w in SEAT_WORDS):
                kind = type(v).__name__
                size = len(v) if isinstance(v, (list, dict, str)) else v
                hits.append((f"{path}.{k}", kind, size))
            walk_for_seats(v, f"{path}.{k}", hits, depth + 1)
    elif isinstance(obj, list) and obj:
        walk_for_seats(obj[0], f"{path}[0]", hits, depth + 1)
    return hits


def main() -> None:
    if not SHOWTIME_ID.isdigit():
        sys.exit("[error] Set SHOWTIME_ID to a showtime number, e.g. 134717194")

    OUT.mkdir(exist_ok=True)
    print("=" * 66)
    print(f"AMC seat-data probe  --  showtime {SHOWTIME_ID}")
    print("=" * 66)

    r, html = get(f"https://www.amctheatres.com/showtimes/{SHOWTIME_ID}",
                  "1. The showtime link from your alerts")

    if html:
        (OUT / f"showtime_{SHOWTIME_ID}.html").write_text(html)
        print(f"\n--- analysis of that page ---")

        low = html.lower()
        counts = {w: low.count(w) for w in SEAT_WORDS if low.count(w)}
        print(f"    seat-ish words present: {counts or 'NONE'}")

        blobs = find_json_blobs(html)
        print(f"    embedded JSON blobs   : {len(blobs)}")
        for ident, data in blobs:
            top = list(data)[:8] if isinstance(data, dict) else f"list[{len(data)}]"
            print(f"      - {ident}: top-level keys {top}")
            for p, kind, size in walk_for_seats(data):
                print(f"          seat-ish: {p}  ({kind}, {size})")

        # Does the page look like a JS shell that fills itself in later?
        text_len = len(BeautifulSoup(html, "html.parser").get_text(" ", strip=True))
        print(f"    visible text length   : {text_len:,} chars "
              f"({'looks server-rendered' if text_len > 2000 else 'looks like an empty JS shell'})")

        m = re.search(r"(.{160}seat.{160})", html, re.I | re.S)
        if m:
            print(f"    sample around 'seat'  : ...{m.group(1).strip()[:320]}...")

    # 2. Where does the seat-selection step live?
    if r is not None and getattr(r, "url", None):
        final = str(r.url)
        if final.rstrip("/").endswith(SHOWTIME_ID):
            for suffix in ("/seats", "/seat-selection"):
                time.sleep(2)
                get(final.rstrip("/") + suffix, f"2. Trying seat page: {suffix}")
                break   # one attempt is enough to learn the shape

    # 3. The official API (expected to reject us -- that answer is useful too)
    time.sleep(2)
    get(f"https://api.amctheatres.com/v2/showtimes/{SHOWTIME_ID}",
        "3. Official AMC API (no key -- a 401/403 here is the expected result)")

    print("\n" + "=" * 66)
    print("Done. Send me this whole log. The 'analysis' section tells me")
    print("whether per-seat data is reachable and how to parse it.")
    print("=" * 66)


if __name__ == "__main__":
    main()
