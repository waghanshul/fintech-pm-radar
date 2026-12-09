"""Discovery helper: test which fintech companies publish jobs on Greenhouse, Lever or Ashby.

Reads probe/candidates.txt (one "Company name | segment | domain" per line), tries a few
likely slugs on each job board, and writes probe/results.json listing every board that
answered, with its total jobs and how many are in India. Hits are reviewed by hand
before being added to companies.json, since a slug can belong to an unrelated company.

Run with:  python -m scraper.probe
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
from pathlib import Path

from .filters import INDIA_MARKERS
from .http import FetchError, get_json

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = ROOT / "probe" / "candidates.txt"
RESULTS = ROOT / "probe" / "results.json"


def slugs_for(name: str) -> list[str]:
    base = name.lower().replace("&", "and")
    words = re.findall(r"[a-z0-9]+", base)
    compact, hyphen = "".join(words), "-".join(words)
    out = [compact, hyphen, compact + "india", compact + "hq", compact + "app", compact + "tech"]
    seen, uniq = set(), []
    for s in out:
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq


def india_count(locations: list[str]) -> int:
    return sum(1 for loc in locations if INDIA_MARKERS.search((loc or "").lower()))


def try_greenhouse(slug):
    d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", retries=0)
    jobs = d.get("jobs", [])
    try:
        board = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}", retries=0).get("name", "")
    except FetchError:
        board = ""
    return board, len(jobs), india_count([(j.get("location") or {}).get("name", "") for j in jobs])


def try_lever(slug, host):
    d = get_json(f"https://{host}/v0/postings/{slug}?mode=json", retries=0)
    if not isinstance(d, list):
        raise FetchError("not a list")
    locs = [((j.get("categories") or {}).get("location") or "") + (" India" if j.get("country") == "IN" else "") for j in d]
    return "", len(d), india_count(locs)


def try_ashby(slug):
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", retries=0)
    jobs = d.get("jobs", [])
    if not jobs and not d.get("apiVersion"):
        raise FetchError("empty")
    return "", len(jobs), india_count([j.get("location", "") for j in jobs])


def probe(entry):
    name, segment, domain = entry
    hits = []
    for slug in slugs_for(name):
        checks = [
            ("greenhouse", {}, lambda s=slug: try_greenhouse(s)),
            ("lever", {}, lambda s=slug: try_lever(s, "api.lever.co")),
            ("lever", {"region": "eu"}, lambda s=slug: try_lever(s, "api.eu.lever.co")),
            ("ashby", {}, lambda s=slug: try_ashby(s)),
        ]
        for ats, extra, fn in checks:
            try:
                board, total, india = fn()
            except FetchError:
                continue
            except Exception:
                continue
            if total == 0:
                continue  # empty boards can't be told apart from unused slugs
            hits.append({"name": name, "ats": ats, "slug": slug, **extra, "board_name": board,
                         "jobs": total, "india_jobs": india, "segment": segment, "domain": domain})
    return name, hits


def main() -> int:
    entries = []
    for line in CANDIDATES.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")] + ["", ""]
        entries.append((parts[0], parts[1] or "Startup", parts[2]))
    results, misses = [], []
    with cf.ThreadPoolExecutor(max_workers=16) as pool:
        for name, hits in pool.map(probe, entries):
            if hits:
                results += hits
                for h in hits:
                    print(f"HIT  {name:<28} {h['ats']:<10} {h['slug']:<24} jobs={h['jobs']:<4} india={h['india_jobs']} {h['board_name']}")
            else:
                misses.append(name)
    RESULTS.write_text(json.dumps({"hits": results, "not_found": sorted(misses)}, indent=1, ensure_ascii=False),
                       encoding="utf-8")
    print(f"\n{len(results)} boards found for {len({h['name'] for h in results})} of {len(entries)} companies.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
