"""Entry point: fetch every source, keep early-career fintech product roles, update the site's data.

Run with:  python -m scraper.run
Environment:
  FORCE_ALL=1             also run the aggregator sources this time (they normally run twice a day)
  ADZUNA_APP_ID/KEY       optional, enables the Adzuna India source
  TELEGRAM_BOT_TOKEN/CHAT_ID  optional, sends new roles to Telegram
"""

from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

from .filters import (GLOBAL_REMOTE, INDIA_REMOTE, classify_generic_pm, classify_location, classify_title,
                      extract_experience, is_fintech)
from .http import FetchError
from .notify import notify_new_jobs
from .sources import AGGREGATORS, FETCHERS, Candidate

ROOT = Path(__file__).resolve().parent.parent
COMPANIES_FILE = ROOT / "companies.json"
DATA_DIR = ROOT / "docs" / "data"
JOBS_FILE = DATA_DIR / "jobs.json"
HEALTH_FILE = DATA_DIR / "health.json"

SOURCE_LABELS = {
    "greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workday": "Workday",
    "smartrecruiters": "SmartRecruiters", "workable": "Workable", "adzuna": "Adzuna", "remotive": "Remotive", "remoteok": "Remote OK",
}
KEEP_UNCHECKED_DAYS = 21  # drop a job if its source has not confirmed it for this long


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def source_key(company: dict) -> str:
    if company["ats"] in AGGREGATORS:
        return company["ats"]
    if company["ats"] == "workday":
        return f"workday:{company['tenant']}/{company['site']}"
    return f"{company['ats']}:{company['slug']}"


def career_url(company: dict) -> str:
    if company.get("careers"):
        return company["careers"]
    ats = company["ats"]
    if ats == "greenhouse":
        return f"https://job-boards.greenhouse.io/{company['slug']}"
    if ats == "lever":
        return f"https://jobs.lever.co/{company['slug']}"
    if ats == "ashby":
        return f"https://jobs.ashbyhq.com/{company['slug']}"
    if ats == "workday":
        return f"https://{company['host']}/{company['site']}"
    if ats == "smartrecruiters":
        return f"https://jobs.smartrecruiters.com/{company['slug']}"
    if ats == "workable":
        return f"https://apply.workable.com/{company['slug']}/"
    return ""


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def to_record(c: Candidate, company: dict, key: str, now_iso: str) -> dict | None:
    experience = extract_experience(c.description) or extract_experience(c.title)
    role = classify_title(c.title) or classify_generic_pm(c.title, experience)
    if not role:
        return None
    loc_type = classify_location(c.location_texts, c.remote_flag)
    if not loc_type:
        return None
    is_aggregator = company["ats"] in AGGREGATORS
    if is_aggregator:
        if not is_fintech(c.title, c.company, c.description):
            return None
        if company["ats"] in ("remotive", "remoteok") and loc_type not in (GLOBAL_REMOTE, INDIA_REMOTE):
            return None
    display_loc = c.display_location or next((t for t in c.location_texts if t), "")
    return {
        "id": f"{key}:{c.native_id}",
        "source_key": key,
        "title": c.title.strip(),
        "role_type": role,
        "company": c.company.strip() or company.get("name", ""),
        "segment": company.get("segment", "Unknown") if not is_aggregator else "Unknown",
        "domain": company.get("domain", "") if not is_aggregator else "",
        "category": company.get("category", "") if not is_aggregator else "",
        "location": display_loc.strip(),
        "location_type": loc_type,
        "experience": experience,
        "posted": c.posted,
        "first_seen": now_iso,
        "last_seen": now_iso,
        "url": c.url,
        "source": company.get("source_label") or SOURCE_LABELS.get(company["ats"], company["ats"]),
        "via_aggregator": is_aggregator,
    }


def run_source(company: dict) -> tuple[dict, list[Candidate] | None, str | None, float]:
    start = time.time()
    try:
        cands = FETCHERS[company["ats"]](company)
        return company, cands, None, time.time() - start
    except FetchError as e:
        return company, None, str(e), time.time() - start
    except Exception as e:  # one broken source must never stop the run
        return company, None, f"{type(e).__name__}: {e}", time.time() - start


def main() -> int:
    started = now_utc()
    now_iso = started.isoformat()
    companies = load_json(COMPANIES_FILE, {}).get("companies", [])
    prev = load_json(JOBS_FILE, {"jobs": []})
    prev_jobs = {j["id"]: j for j in prev.get("jobs", [])}
    prev_health = {h["key"]: h for h in load_json(HEALTH_FILE, {"sources": []}).get("sources", [])}
    first_run = not prev.get("generated_at")

    run_aggregators = os.environ.get("FORCE_ALL") == "1" or first_run or started.hour % 12 == 0
    to_run = [c for c in companies if c.get("ats") in FETCHERS and (run_aggregators or c["ats"] not in AGGREGATORS)]
    print(f"Checking {len(to_run)} sources (aggregators: {'yes' if run_aggregators else 'no'})")

    found: dict[str, dict] = {}
    health: dict[str, dict] = {}
    ok_keys: set[str] = set()

    def record(company, cands, err, secs):
        key = source_key(company)
        entry = {
            "key": key, "name": company["name"], "ats": company["ats"],
            "segment": company.get("segment", ""), "careers": career_url(company),
            "checked_at": now_iso, "seconds": round(secs, 1),
        }
        if err is not None:
            entry.update(ok=False, error=err, total=0, matched=0, near_misses=[])
            print(f"  ✗ {company['name']:<32} {err}")
        else:
            ok_keys.add(key)
            matched, misses = 0, []
            for c in cands:
                rec = to_record(c, company, key, now_iso)
                if rec:
                    found[rec["id"]] = rec
                    matched += 1
                elif "product" in c.title.lower() and len(misses) < 12:
                    # Product titles that were dropped: shown in health.json to tune the rules.
                    misses.append(f"{c.title} | {c.display_location or ', '.join(t for t in c.location_texts if t)}"[:140])
            total = getattr(cands, "raw_total", None)
            total = len(cands) if total is None else total
            entry.update(ok=True, error=None, total=total, matched=matched, near_misses=misses)
            print(f"  ✓ {company['name']:<32} {total:>4} jobs, {matched} match")
            for m in misses:
                print(f"      dropped: {m}")
        health[key] = entry

    # Workday sites share infrastructure and rate-limit, so they run one at a time.
    parallel = [c for c in to_run if c["ats"] != "workday"]
    serial = [c for c in to_run if c["ats"] == "workday"]
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        for result in pool.map(run_source, parallel):
            record(*result)
    for company in serial:
        record(*run_source(company))
        time.sleep(3)

    # Keep the health of sources that were not run this time (aggregators between their slots).
    for key, h in prev_health.items():
        if key not in health and any(source_key(c) == key for c in companies if c.get("ats") in FETCHERS):
            health[key] = h

    # Manual companies: no feed, shown on the site as career-page links.
    manual = [
        {"name": c["name"], "segment": c.get("segment", ""), "domain": c.get("domain", ""),
         "category": c.get("category", "Other"), "careers": c.get("careers", "")}
        for c in companies if c.get("ats") == "manual"
    ]

    # Merge with the previous run.
    merged: dict[str, dict] = {}
    for jid, rec in found.items():
        old = prev_jobs.get(jid)
        if old:
            rec["first_seen"] = old.get("first_seen", now_iso)
            rec["posted"] = rec["posted"] or old.get("posted")
        merged[jid] = rec
    cutoff = started - dt.timedelta(days=KEEP_UNCHECKED_DAYS)
    for jid, old in prev_jobs.items():
        if jid in merged or old.get("source_key") in ok_keys:
            continue  # either refreshed, or its source answered without it (closed)
        try:
            last = dt.datetime.fromisoformat(old.get("last_seen", now_iso))
        except ValueError:
            last = started
        if last >= cutoff:
            merged[jid] = old

    # The same role found through an aggregator and a company feed: keep the company feed.
    direct = {(norm(j["company"]), norm(j["title"])) for j in merged.values() if not j.get("via_aggregator")}
    jobs = [j for j in merged.values() if not (j.get("via_aggregator") and (norm(j["company"]), norm(j["title"])) in direct)]
    jobs.sort(key=lambda j: (j.get("posted") or j.get("first_seen", "")[:10], j.get("first_seen", "")), reverse=True)

    new_jobs = [j for j in jobs if j["id"] not in prev_jobs]
    sources = sorted(health.values(), key=lambda h: (h["ok"], h["name"].lower()))

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    JOBS_FILE.write_text(json.dumps({
        "generated_at": now_iso,
        "counts": {
            "jobs": len(jobs), "new_this_run": len(new_jobs),
            "sources_ok": sum(1 for h in sources if h["ok"]),
            "sources_failed": sum(1 for h in sources if not h["ok"]),
            "manual_companies": len(manual),
        },
        "jobs": jobs,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    HEALTH_FILE.write_text(json.dumps({"generated_at": now_iso, "sources": sources, "manual": manual},
                                      ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n{len(jobs)} roles listed, {len(new_jobs)} new, {len(ok_keys)}/{len(to_run)} sources answered.")
    notify_new_jobs(new_jobs, first_run=first_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
