"""One fetcher per job source. Each returns a list of Candidate jobs (not yet filtered by location).

Company sources read the public job-board feeds that companies' own career pages use
(Greenhouse, Lever, Ashby, Workday, SmartRecruiters). Aggregator sources (Adzuna,
Remotive, Remote OK) cover companies that are not on the curated list.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field

from .filters import classify_title, classify_location, strip_html
from .http import FetchError, get_json, post_json


@dataclass
class Candidate:
    native_id: str
    title: str
    company: str
    url: str
    location_texts: list[str] = field(default_factory=list)
    remote_flag: bool | None = None
    posted: str | None = None  # ISO date (YYYY-MM-DD)
    description: str = ""      # plain text
    display_location: str = ""


class JobList(list):
    """A list of candidates that also remembers how many jobs the source listed in total
    (Workday and SmartRecruiters drop non-matching titles before returning)."""
    raw_total: int | None = None


def _iso_date(value) -> str | None:
    """Accept ISO strings, epoch seconds or epoch milliseconds."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            secs = value / 1000 if value > 1e11 else value
            return dt.datetime.fromtimestamp(secs, dt.timezone.utc).date().isoformat()
        s = str(value).strip()
        if re.fullmatch(r"\d{10,13}", s):
            return _iso_date(int(s))
        return dt.date.fromisoformat(s[:10]).isoformat()
    except (ValueError, OSError, OverflowError):
        return None


# --------------------------------------------------------------------------
# Greenhouse
# --------------------------------------------------------------------------

def fetch_greenhouse(company: dict) -> list[Candidate]:
    # One API host serves both US- and EU-hosted boards.
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{company['slug']}/jobs?content=true")
    out = []
    for j in data.get("jobs", []):
        offices = [o.get("location") or o.get("name") or "" for o in j.get("offices") or []]
        loc = (j.get("location") or {}).get("name", "")
        out.append(Candidate(
            native_id=str(j.get("id")),
            title=j.get("title", ""),
            company=company["name"],
            url=j.get("absolute_url", ""),
            location_texts=[loc, *offices],
            posted=_iso_date(j.get("first_published") or j.get("updated_at")),
            description=strip_html(j.get("content")),
            display_location=loc,
        ))
    return out


# --------------------------------------------------------------------------
# Lever
# --------------------------------------------------------------------------

def fetch_lever(company: dict) -> list[Candidate]:
    slug = company["slug"]
    hosts = ["api.lever.co", "api.eu.lever.co"]
    if company.get("region") == "eu":
        hosts.reverse()
    data, errors = None, []
    for host in hosts:
        try:
            data = get_json(f"https://{host}/v0/postings/{slug}?mode=json")
            if isinstance(data, list):
                break
            data = None
        except FetchError as e:
            errors.append(str(e))
    if data is None:
        raise FetchError(errors[0] if errors else "not found")
    out = []
    for j in data:
        cats = j.get("categories") or {}
        locs = [cats.get("location", ""), *(cats.get("allLocations") or [])]
        if (j.get("country") or "").upper() == "IN":
            locs.append("India")
        workplace = (j.get("workplaceType") or "").lower()
        if workplace:
            locs.append(workplace)
        lists = " ".join(f"{x.get('text', '')} {strip_html(x.get('content'))}" for x in j.get("lists") or [])
        out.append(Candidate(
            native_id=str(j.get("id")),
            title=j.get("text", ""),
            company=company["name"],
            url=j.get("hostedUrl", ""),
            location_texts=locs,
            remote_flag=workplace == "remote",
            posted=_iso_date(j.get("createdAt")),
            description=" ".join([j.get("descriptionPlain") or "", lists, j.get("additionalPlain") or ""]),
            display_location=cats.get("location", ""),
        ))
    return out


# --------------------------------------------------------------------------
# Ashby
# --------------------------------------------------------------------------

def fetch_ashby(company: dict) -> list[Candidate]:
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{company['slug']}")
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location", "")]
        locs += [s.get("location", "") for s in j.get("secondaryLocations") or []]
        country = (((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "")
        locs.append(country)
        if j.get("workplaceType"):
            locs.append(str(j["workplaceType"]))
        out.append(Candidate(
            native_id=str(j.get("id")),
            title=j.get("title", ""),
            company=company["name"],
            url=j.get("jobUrl", ""),
            location_texts=locs,
            remote_flag=bool(j.get("isRemote")),
            posted=_iso_date(j.get("publishedAt")),
            description=j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
            display_location=j.get("location", ""),
        ))
    return out


# --------------------------------------------------------------------------
# Workday (used by many banks and card networks)
# --------------------------------------------------------------------------

def _workday_posted(text: str | None) -> str | None:
    if not text:
        return None
    t = text.lower()
    today = dt.datetime.now(dt.timezone.utc).date()
    if "today" in t:
        return today.isoformat()
    if "yesterday" in t:
        return (today - dt.timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s+days?", t)
    if m and "+" not in t:
        return (today - dt.timedelta(days=int(m.group(1)))).isoformat()
    return None


# Big banks list thousands of jobs, so search for the early-role titles themselves.
WORKDAY_TERMS = [
    "associate product manager", "product associate", "product analyst",
    "specialist product management", "assistant manager product",
    "associate product owner", "product management associate",
]


def fetch_workday(company: dict) -> list[Candidate]:
    host, tenant, site = company["host"], company["tenant"], company["site"]
    base = f"https://{host}/wday/cxs/{tenant}/{site}"
    # Workday rate-limits hard: browser-like headers, a pause between pages, patient retries.
    hdrs = {"Origin": f"https://{host}", "Referer": f"https://{host}/{site}", "Accept-Language": "en-US"}
    found: dict[str, dict] = {}
    for term in company.get("search_terms") or WORKDAY_TERMS:
        offset, total = 0, None
        while offset < 60:  # results are ranked by relevance, so the first pages hold the matches
            if offset:
                time.sleep(1.5)
            data = post_json(f"{base}/jobs", {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": term},
                             headers=hdrs, retries=3)
            postings = data.get("jobPostings") or []
            if total is None:
                total = data.get("total") or 0
            for p in postings:
                if p.get("externalPath"):
                    found[p["externalPath"]] = p
            offset += 20
            if not postings or offset >= total:
                break
    out = JobList()
    out.raw_total = len(found)
    for path, p in found.items():
        title = p.get("title", "")
        if not classify_title(title):
            continue  # only open details for early-PM titles
        loc_text = p.get("locationsText", "")
        multi = bool(re.match(r"\d+\s+locations?", loc_text.lower()))
        if not multi and classify_location([loc_text]) is None:
            continue
        time.sleep(1)
        try:
            info = (get_json(f"{base}{path}", headers=hdrs, retries=3) or {}).get("jobPostingInfo") or {}
        except FetchError:
            info = {}
        locs = [loc_text, info.get("location", ""), *(info.get("additionalLocations") or [])]
        country = (info.get("country") or {}).get("descriptor")
        if country:
            locs.append(country)
        if info.get("remoteType"):
            locs.append(str(info["remoteType"]))
        out.append(Candidate(
            native_id=path,
            title=info.get("title") or title,
            company=company["name"],
            url=info.get("externalUrl") or f"https://{host}/en-US/{site}{path}",
            location_texts=locs,
            posted=_iso_date(info.get("startDate")) or _workday_posted(p.get("postedOn")),
            description=strip_html(info.get("jobDescription")),
            display_location=info.get("location") or loc_text,
        ))
    return out


# --------------------------------------------------------------------------
# SmartRecruiters
# --------------------------------------------------------------------------

def fetch_smartrecruiters(company: dict) -> list[Candidate]:
    cid = company["slug"]
    out, offset = JobList(), 0
    postings = []
    while offset < 500:
        q = urllib.parse.urlencode({"q": "product", "limit": 100, "offset": offset})
        data = get_json(f"https://api.smartrecruiters.com/v1/companies/{cid}/postings?{q}")
        batch = data.get("content") or []
        postings += batch
        offset += 100
        if len(batch) < 100 or offset >= (data.get("totalFound") or 0):
            break
    out.raw_total = len(postings)
    for p in postings:
        title = p.get("name", "")
        if not classify_title(title):
            continue
        loc = p.get("location") or {}
        locs = [loc.get("fullLocation", ""), loc.get("city", ""), loc.get("region", "")]
        if (loc.get("country") or "").lower() == "in":
            locs.append("India")
        else:
            locs.append(loc.get("country", ""))
        remote = bool(loc.get("remote"))
        if classify_location(locs, remote) is None:
            continue
        desc = ""
        try:
            detail = get_json(p["ref"]) if p.get("ref") else {}
            sections = ((detail.get("jobAd") or {}).get("sections") or {})
            desc = " ".join(strip_html((sections.get(k) or {}).get("text")) for k in ("jobDescription", "qualifications"))
        except FetchError:
            pass
        out.append(Candidate(
            native_id=str(p.get("id")),
            title=title,
            company=company["name"],
            url=f"https://jobs.smartrecruiters.com/{cid}/{p.get('id')}",
            location_texts=locs,
            remote_flag=remote,
            posted=_iso_date(p.get("releasedDate")),
            description=desc,
            display_location=loc.get("fullLocation") or loc.get("city", ""),
        ))
    return out


# --------------------------------------------------------------------------
# Workable
# --------------------------------------------------------------------------

def fetch_workable(company: dict) -> list[Candidate]:
    slug = company["slug"]
    data = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
    out = []
    for j in data.get("jobs") or []:
        locs = [j.get("city", ""), j.get("state", ""), j.get("country", "")]
        for loc in j.get("locations") or []:
            locs += [loc.get("city", ""), loc.get("region", ""), loc.get("country", "")]
        remote = bool(j.get("telecommuting"))
        shortcode = j.get("shortcode", "")
        out.append(Candidate(
            native_id=str(shortcode or j.get("id")),
            title=j.get("title", ""),
            company=company["name"],
            url=j.get("url") or j.get("application_url") or f"https://apply.workable.com/{slug}/j/{shortcode}/",
            location_texts=locs,
            remote_flag=remote,
            posted=_iso_date(j.get("published_on") or j.get("created_at")),
            description=strip_html(j.get("description")),
            display_location=", ".join(x for x in (j.get("city"), j.get("country")) if x),
        ))
    return out


# --------------------------------------------------------------------------
# Aggregators
# --------------------------------------------------------------------------

ADZUNA_QUERIES = [
    "associate product manager",
    "product analyst",
    "product associate",
    "associate product owner",
    "assistant manager product",
    "product management specialist",
]


def fetch_adzuna(_: dict) -> list[Candidate]:
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise FetchError("skipped: add ADZUNA_APP_ID and ADZUNA_APP_KEY secrets to enable")
    out, seen = [], set()
    for phrase in ADZUNA_QUERIES:
        q = urllib.parse.urlencode({
            "app_id": app_id, "app_key": app_key, "results_per_page": 50,
            "title_only": phrase, "max_days_old": 30, "sort_by": "date",
        })
        data = get_json(f"https://api.adzuna.com/v1/api/jobs/in/search/1?{q}")
        for j in data.get("results", []):
            jid = str(j.get("id"))
            if jid in seen:
                continue
            seen.add(jid)
            loc = (j.get("location") or {}).get("display_name", "")
            out.append(Candidate(
                native_id=jid,
                title=strip_html(j.get("title", "")),
                company=(j.get("company") or {}).get("display_name", "") or "Unknown",
                url=j.get("redirect_url", ""),
                location_texts=[loc, "India"],
                posted=_iso_date(j.get("created")),
                description=strip_html(j.get("description", "")),
                display_location=loc,
            ))
    return out


def fetch_remotive(_: dict) -> list[Candidate]:
    data = get_json("https://remotive.com/api/remote-jobs?category=product")
    out = []
    for j in data.get("jobs", []):
        loc = j.get("candidate_required_location", "")
        out.append(Candidate(
            native_id=str(j.get("id")),
            title=j.get("title", ""),
            company=j.get("company_name", ""),
            url=j.get("url", ""),
            location_texts=[loc or "Worldwide", "remote"],
            remote_flag=True,
            posted=_iso_date(j.get("publication_date")),
            description=strip_html(j.get("description")) + " " + " ".join(j.get("tags") or []),
            display_location=f"Remote ({loc})" if loc else "Remote",
        ))
    return out


def fetch_remoteok(_: dict) -> list[Candidate]:
    data = get_json("https://remoteok.com/api")
    out = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get("position"):
            continue  # first item is the API's legal notice
        loc = j.get("location", "")
        out.append(Candidate(
            native_id=str(j.get("id")),
            title=j.get("position", ""),
            company=j.get("company", ""),
            url=j.get("url", ""),
            location_texts=[loc or "Worldwide", "remote"],
            remote_flag=True,
            posted=_iso_date(j.get("date") or j.get("epoch")),
            description=strip_html(j.get("description")) + " " + " ".join(j.get("tags") or []),
            display_location=f"Remote ({loc})" if loc else "Remote",
        ))
    return out


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "workday": fetch_workday,
    "smartrecruiters": fetch_smartrecruiters,
    "workable": fetch_workable,
    "adzuna": fetch_adzuna,
    "remotive": fetch_remotive,
    "remoteok": fetch_remoteok,
}

# Sources that are checked less often, to respect free-tier limits and the sites' wishes.
AGGREGATORS = {"adzuna", "remotive", "remoteok"}
