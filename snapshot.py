#!/usr/bin/env python3
"""Snapshot of the Radio Browser catalog (https://www.radio-browser.info) as compressed files.

Backup source for apps when the Radio Browser API is unreachable. Station objects keep Radio Browser's
own field names and station UUIDs, so a client parses them exactly like API responses.

Output (directory given by --out, default ./data):
  index.json                 generated time, totals, per-file size and sha256, per-country counts
  all.json.gz                every working station (array, most-voted first)
  stations/<CC>.json.gz      stations of one country (ISO 3166-1 alpha-2), most-voted first
  countries.json.gz          [{name, iso_3166_1, stationcount}]  (as /json/countries)
  languages.json.gz          [{name, iso_639, stationcount}]     (as /json/languages)
  tags.json.gz               [{name, stationcount}], top tags    (as /json/tags)

Only the Python standard library. Gzip files are deterministic (mtime 0): unchanged data, unchanged bytes.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import random
import re
import shutil
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone

FALLBACK_HOST = "all.api.radio-browser.info"
HOST_SUFFIX = ".api.radio-browser.info"
USER_AGENT = "BrowserApiSnapshot/1.0"
PAGE = 10_000
TAGS_MAX = 500
MIN_TOTAL = 10_000  # fewer working stations than this = broken answer, keep the previous snapshot

# Fields kept per station: what clients read. Same names as the Radio Browser API.
FIELDS = (
    "stationuuid", "name", "url_resolved", "homepage", "favicon", "tags",
    "country", "countrycode", "state", "language", "languagecodes",
    "codec", "bitrate", "hls", "lastcheckok",
    "votes", "clickcount", "clicktrend", "clicktimestamp_iso8601", "lastchangetime_iso8601",
    "geo_lat", "geo_long",
)
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
CC_RE = re.compile(r"^[A-Z]{2}$")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def servers() -> list[str]:
    """Official mirrors from reverse DNS of the round-robin name, shuffled; fallback: the round-robin name."""
    names: set[str] = set()
    try:
        for info in socket.getaddrinfo(FALLBACK_HOST, 443, proto=socket.IPPROTO_TCP):
            try:
                host = socket.gethostbyaddr(info[4][0])[0].lower().rstrip(".")
            except OSError:
                continue
            if host.endswith(HOST_SUFFIX) and re.fullmatch(r"[a-z0-9.-]+", host):
                names.add(host)
    except OSError:
        pass
    hosts = list(names)
    random.shuffle(hosts)
    return hosts + [FALLBACK_HOST]


def get_json(hosts: list[str], path: str, params: dict[str, str], tries: int = 3):
    """GET from the first mirror that answers; 5xx / network errors move on to the next one."""
    query = urllib.parse.urlencode(params)
    last: Exception | None = None
    for attempt in range(tries):
        for host in hosts:
            url = f"https://{host}/{path}?{query}"
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if 400 <= e.code < 500:
                    raise
                last = e
            except (OSError, ValueError) as e:
                last = e
            log(f"  {host}: {last}")
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"catalog unavailable: {path}: {last}")


def fetch_stations(hosts: list[str]) -> list[dict]:
    out: list[dict] = []
    offset = 0
    while True:
        page = get_json(hosts, "json/stations/search", {
            "hidebroken": "true", "order": "stationuuid", "offset": str(offset), "limit": str(PAGE),
        })
        if not isinstance(page, list):
            raise RuntimeError("unexpected answer: not a list")
        out.extend(page)
        log(f"  stations: {len(out)}")
        if len(page) < PAGE:
            return out
        offset += PAGE


def clean(raw: dict) -> dict | None:
    """Working, non-HLS station with a usable http(s) stream and a valid UUID; only [FIELDS]."""
    uuid = str(raw.get("stationuuid", "")).strip().lower()
    url = str(raw.get("url_resolved", "")).strip()
    if not UUID_RE.match(uuid) or not url.lower().startswith(("http://", "https://")):
        return None
    if raw.get("hls") == 1 or raw.get("lastcheckok") != 1 or not str(raw.get("name", "")).strip():
        return None
    s = {k: raw[k] for k in FIELDS if k in raw and raw[k] not in (None, "")}
    s["stationuuid"] = uuid
    s["countrycode"] = str(raw.get("countrycode", "")).strip().upper()
    return s


def popularity(s: dict) -> tuple:
    return (-int(s.get("votes") or 0), -int(s.get("clickcount") or 0), s["stationuuid"])


def write_gz(path: str, data) -> None:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", compresslevel=9, mtime=0, filename="") as gz:
        gz.write(raw)


def file_info(root: str, rel: str) -> dict:
    p = os.path.join(root, rel)
    with open(p, "rb") as f:
        b = f.read()
    return {"path": rel, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()}


def build(out_dir: str) -> dict:
    hosts = servers()
    log(f"mirrors: {', '.join(hosts)}")
    stations = [s for s in (clean(r) for r in fetch_stations(hosts)) if s]
    # One entry per UUID (the API can repeat rows between pages).
    stations = sorted({s["stationuuid"]: s for s in stations}.values(), key=popularity)
    if len(stations) < MIN_TOTAL:
        raise RuntimeError(f"only {len(stations)} working stations, expected at least {MIN_TOTAL}")

    countries = get_json(hosts, "json/countries", {"hidebroken": "true", "order": "name"})
    languages = get_json(hosts, "json/languages", {"hidebroken": "true", "order": "name"})
    tags = get_json(hosts, "json/tags", {
        "hidebroken": "true", "order": "stationcount", "reverse": "true", "limit": str(TAGS_MAX),
    })

    tmp = tempfile.mkdtemp(prefix="snapshot-", dir=os.path.dirname(os.path.abspath(out_dir)) or ".")
    try:
        by_cc: dict[str, list[dict]] = {}
        for s in stations:
            if CC_RE.match(s["countrycode"]):
                by_cc.setdefault(s["countrycode"], []).append(s)
        write_gz(os.path.join(tmp, "all.json.gz"), stations)
        for cc, items in by_cc.items():
            write_gz(os.path.join(tmp, "stations", f"{cc}.json.gz"), items)
        write_gz(os.path.join(tmp, "countries.json.gz"),
                 [{k: c.get(k) for k in ("name", "iso_3166_1", "stationcount")} for c in countries])
        write_gz(os.path.join(tmp, "languages.json.gz"),
                 [{k: l.get(k) for k in ("name", "iso_639", "stationcount")} for l in languages])
        write_gz(os.path.join(tmp, "tags.json.gz"),
                 [{k: t.get(k) for k in ("name", "stationcount")} for t in tags])

        rels = ["all.json.gz", "countries.json.gz", "languages.json.gz", "tags.json.gz"]
        rels += [f"stations/{cc}.json.gz" for cc in sorted(by_cc)]
        index = {
            "format": 1,
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": "Radio Browser, https://www.radio-browser.info (data: public domain)",
            "stations": len(stations),
            "countries": {cc: len(v) for cc, v in sorted(by_cc.items())},
            "codecs": dict(Counter(str(s.get("codec", "")).upper() for s in stations).most_common(10)),
            "files": [file_info(tmp, r) for r in rels],
        }
        with open(os.path.join(tmp, "index.json"), "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.write("\n")
        # Swap in only a complete snapshot.
        if os.path.exists(out_dir):
            shutil.rmtree(out_dir)
        os.replace(tmp, out_dir)
        tmp = ""
        return index
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="data", help="output directory (replaced as a whole)")
    args = ap.parse_args()
    t = time.time()
    index = build(args.out)
    total = sum(f["size"] for f in index["files"])
    log(f"done in {time.time() - t:.0f} s: {index['stations']} stations, {len(index['countries'])} countries, "
        f"{len(index['files'])} files, {total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
