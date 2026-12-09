"""Discovery helper: find which companies publish a readable job feed.

Reads probe/master_list.txt ("Company | segment | category | domain | region" per line),
tries likely slugs on Greenhouse, Lever, Ashby, SmartRecruiters and Workable, and for large
companies also looks for a Workday career site. Writes probe/results.json listing every
feed that answered, with its total jobs and how many are in India. Hits are reviewed
before being added to companies.json, since a slug can belong to an unrelated company.

Run with:  python -m scraper.probe
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from .filters import INDIA_MARKERS
from .http import USER_AGENT, FetchError, get_json, post_json

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "probe" / "master_list.txt"
RESULTS = ROOT / "probe" / "results.json"


def read_master() -> list[dict]:
    rows = []
    for line in MASTER.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = [x.strip() for x in line.split("|")] + [""] * 5
        rows.append({"name": p[0], "segment": p[1] or "Startup", "category": p[2], "domain": p[3], "region": p[4] or "India"})
    return rows


def slugs_for(name: str) -> list[str]:
    base = name.lower().replace("&", "and").replace(".com", "")
    words = re.findall(r"[a-z0-9]+", base)
    compact, hyphen = "".join(words), "-".join(words)
    out = [compact, hyphen, compact + "india"]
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
    return {"board_name": board, "jobs": len(jobs),
            "india_jobs": india_count([(j.get("location") or {}).get("name", "") for j in jobs])}


def try_lever(slug, host):
    d = get_json(f"https://{host}/v0/postings/{slug}?mode=json", retries=0)
    if not isinstance(d, list):
        raise FetchError("not a list")
    locs = [((j.get("categories") or {}).get("location") or "") + (" India" if j.get("country") == "IN" else "") for j in d]
    return {"jobs": len(d), "india_jobs": india_count(locs)}


def try_ashby(slug):
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", retries=0)
    jobs = d.get("jobs", [])
    return {"jobs": len(jobs), "india_jobs": india_count([j.get("location", "") for j in jobs])}


def try_smartrecruiters(slug):
    d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100", retries=0)
    content = d.get("content") or []
    india = sum(1 for p in content if ((p.get("location") or {}).get("country") or "").lower() == "in")
    return {"jobs": d.get("totalFound") or 0, "india_jobs": india,
            "board_name": ((content[0].get("company") or {}).get("name", "") if content else "")}


def try_workable(slug):
    d = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}", retries=0)
    jobs = d.get("jobs") or []
    locs = [" ".join(str(j.get(k) or "") for k in ("city", "state", "country")) for j in jobs]
    return {"jobs": len(jobs), "india_jobs": india_count(locs), "board_name": d.get("name", "")}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _workday_site(host: str) -> str | None:
    """A Workday host's root redirects to its default career site, e.g. /en-US/External."""
    req = urllib.request.Request(f"https://{host}/", headers={"User-Agent": USER_AGENT})
    try:
        _opener.open(req, timeout=15)
        return None
    except urllib.error.HTTPError as e:
        if e.code not in (301, 302, 303, 307, 308):
            return None
        loc = e.headers.get("Location", "")
    except Exception:
        return None
    parts = [p for p in urllib.request.urlparse(loc).path.split("/") if p]
    parts = [p for p in parts if not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)]
    return parts[0] if parts else None


def try_workday(name: str) -> list[dict]:
    words = re.findall(r"[a-z0-9]+", name.lower().replace("&", "and"))
    tenants = list(dict.fromkeys(["".join(words), words[0]])) if words else []
    hits = []
    for tenant in tenants:
        for wd in ("wd1", "wd3", "wd5"):
            host = f"{tenant}.{wd}.myworkdayjobs.com"
            site = _workday_site(host)
            if not site:
                continue
            try:
                d = post_json(f"https://{host}/wday/cxs/{tenant}/{site}/jobs",
                              {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "India"},
                              headers={"Origin": f"https://{host}", "Referer": f"https://{host}/{site}"}, retries=1)
            except FetchError:
                continue
            postings = d.get("jobPostings") or []
            hits.append({"ats": "workday", "host": host, "tenant": tenant, "site": site,
                         "jobs": d.get("total") or 0,
                         "india_jobs": india_count([p.get("locationsText", "") for p in postings])})
            return hits
    return hits


def probe(entry: dict):
    name = entry["name"]
    hits = []
    for slug in slugs_for(name):
        checks = [
            ("greenhouse", {}, lambda s=slug: try_greenhouse(s)),
            ("lever", {}, lambda s=slug: try_lever(s, "api.lever.co")),
            ("lever", {"region": "eu"}, lambda s=slug: try_lever(s, "api.eu.lever.co")),
            ("ashby", {}, lambda s=slug: try_ashby(s)),
            ("smartrecruiters", {}, lambda s=slug: try_smartrecruiters(s)),
            ("workable", {}, lambda s=slug: try_workable(s)),
        ]
        for ats, extra, fn in checks:
            try:
                res = fn()
            except Exception:
                continue
            if not res.get("jobs"):
                continue  # empty boards can't be told apart from unused slugs
            hits.append({**entry, "ats": ats, "slug": slug, **extra, "board_name": res.get("board_name", ""),
                         "jobs": res["jobs"], "india_jobs": res["india_jobs"]})
    if entry["segment"] == "Large":
        try:
            for h in try_workday(name):
                if h["jobs"]:
                    hits.append({**entry, **h, "board_name": ""})
        except Exception:
            pass
    return name, hits


def main() -> int:
    entries = read_master()
    results, misses = [], []
    with cf.ThreadPoolExecutor(max_workers=16) as pool:
        for name, hits in pool.map(probe, entries):
            if hits:
                results += hits
                for h in hits:
                    where = h.get("slug") or f"{h.get('tenant')}/{h.get('site')}"
                    print(f"HIT  {name:<28} {h['ats']:<15} {where:<30} jobs={h['jobs']:<5} india={h['india_jobs']} {h['board_name']}")
            else:
                misses.append(name)
    RESULTS.write_text(json.dumps({"hits": results, "not_found": sorted(misses)}, indent=1, ensure_ascii=False),
                       encoding="utf-8")
    print(f"\n{len(results)} feeds found for {len({h['name'] for h in results})} of {len(entries)} companies.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
