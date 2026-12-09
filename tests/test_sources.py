"""Offline tests: each source is fed a sample response shaped like the real API."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scraper import run, sources
from scraper.http import FetchError

GREENHOUSE = {"jobs": [
    {"id": 1, "title": "Associate Product Manager", "absolute_url": "https://gh/1",
     "location": {"name": "Bengaluru, India"}, "first_published": "2026-12-01T10:00:00-05:00",
     "content": "&lt;p&gt;You have 1-2 years of product experience in payments.&lt;/p&gt;", "offices": []},
    {"id": 2, "title": "Senior Product Manager", "absolute_url": "https://gh/2",
     "location": {"name": "Bengaluru"}, "updated_at": "2026-12-02T00:00:00Z", "content": ""},
    {"id": 3, "title": "Product Analyst", "absolute_url": "https://gh/3",
     "location": {"name": "London, UK"}, "updated_at": "2026-12-02T00:00:00Z", "content": ""},
]}

LEVER = [
    {"id": "abc", "text": "Product Analyst", "hostedUrl": "https://lever/abc", "createdAt": 1764979200000,
     "categories": {"location": "Remote", "allLocations": ["Remote"]}, "workplaceType": "remote", "country": "IN",
     "descriptionPlain": "Minimum 2 years of experience with SQL.", "lists": []},
]

ASHBY = {"jobs": [
    {"id": "x1", "title": "Associate Product Manager", "location": "Remote", "isRemote": True,
     "publishedAt": "2026-12-05T00:00:00Z", "jobUrl": "https://ashby/x1", "descriptionPlain": "0-2 years",
     "secondaryLocations": [], "address": {"postalAddress": {"addressCountry": ""}}},
]}

WORKDAY_LIST = {"total": 2, "jobPostings": [
    {"title": "Specialist, Product Management", "externalPath": "/job/Pune/Specialist_R1", "locationsText": "Pune, India",
     "postedOn": "Posted 3 Days Ago"},
    {"title": "Director, Product", "externalPath": "/job/NY/Dir_R2", "locationsText": "New York", "postedOn": "Posted Today"},
]}
WORKDAY_DETAIL = {"jobPostingInfo": {"title": "Specialist, Product Management", "location": "Pune, India",
                                     "jobDescription": "<p>1-3 years related work experience</p>", "startDate": "2026-12-06",
                                     "externalUrl": "https://wd/job/Pune/Specialist_R1"}}

REMOTIVE = {"jobs": [
    {"id": 9, "title": "Product Analyst", "company_name": "PayCo", "url": "https://remotive/9",
     "candidate_required_location": "Worldwide", "publication_date": "2026-12-07T00:00:00",
     "description": "Fintech building payments and cards", "tags": ["fintech"]},
    {"id": 10, "title": "Product Analyst", "company_name": "FoodCo", "url": "https://remotive/10",
     "candidate_required_location": "Worldwide", "publication_date": "2026-12-07T00:00:00",
     "description": "Restaurant delivery", "tags": []},
    {"id": 11, "title": "Associate Product Manager", "company_name": "BankCo", "url": "https://remotive/11",
     "candidate_required_location": "USA only", "publication_date": "2026-12-07T00:00:00",
     "description": "Banking and lending fintech", "tags": []},
]}


def fake_get(url, headers=None, **kw):
    if "greenhouse" in url:
        return GREENHOUSE
    if "lever" in url:
        return LEVER
    if "ashbyhq" in url:
        return ASHBY
    if "wday/cxs" in url:
        return WORKDAY_DETAIL
    if "remotive" in url:
        return REMOTIVE
    raise FetchError("HTTP 404")


def fake_post(url, payload, headers=None, **kw):
    return WORKDAY_LIST


COMPANIES = {"companies": [
    {"name": "GH Co", "ats": "greenhouse", "slug": "ghco", "segment": "Startup", "domain": "Payments"},
    {"name": "Lever Co", "ats": "lever", "slug": "leverco", "segment": "Mid-size", "domain": "Lending"},
    {"name": "Ashby Co", "ats": "ashby", "slug": "ashbyco", "segment": "Startup", "domain": "Payments"},
    {"name": "Bank", "ats": "workday", "host": "bank.wd1.myworkdayjobs.com", "tenant": "bank", "site": "Careers",
     "segment": "Large", "domain": "Banking"},
    {"name": "Broken Co", "ats": "lever", "slug": "missing-slug-404", "segment": "Startup"},
    {"name": "Remotive", "ats": "remotive", "source_label": "Remotive"},
    {"name": "Manual Co", "ats": "manual", "careers": "https://manual.example/careers", "segment": "Large"},
]}


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "docs" / "data").mkdir(parents=True)
        (root / "companies.json").write_text(json.dumps(COMPANIES))
        self.patches = [
            mock.patch.object(run, "COMPANIES_FILE", root / "companies.json"),
            mock.patch.object(run, "DATA_DIR", root / "docs" / "data"),
            mock.patch.object(run, "JOBS_FILE", root / "docs" / "data" / "jobs.json"),
            mock.patch.object(run, "HEALTH_FILE", root / "docs" / "data" / "health.json"),
            mock.patch.object(sources, "get_json", side_effect=self._get),
            mock.patch.object(sources, "post_json", side_effect=fake_post),
            mock.patch("time.sleep", lambda *_: None),
        ]
        for p in self.patches:
            p.start()
        self.root = root

    def _get(self, url, headers=None, **kw):
        if "missing-slug-404" in url:
            raise FetchError("HTTP 404")
        return fake_get(url, headers)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def read(self, name):
        return json.loads((self.root / "docs" / "data" / name).read_text())

    def test_full_run(self):
        run.main()
        jobs = {j["title"] + "|" + j["company"]: j for j in self.read("jobs.json")["jobs"]}
        self.assertIn("Associate Product Manager|GH Co", jobs)
        self.assertEqual(jobs["Associate Product Manager|GH Co"]["experience"], "1–2 yrs")
        self.assertEqual(jobs["Associate Product Manager|GH Co"]["posted"], "2026-12-01")
        self.assertEqual(jobs["Product Analyst|Lever Co"]["location_type"], "India – Remote")
        self.assertEqual(jobs["Associate Product Manager|Ashby Co"]["location_type"], "Global remote")
        self.assertEqual(jobs["Specialist, Product Management|Bank"]["posted"], "2026-12-06")
        self.assertEqual(jobs["Specialist, Product Management|Bank"]["experience"], "1–3 yrs")
        self.assertIn("Product Analyst|PayCo", jobs)          # fintech remote via aggregator
        self.assertNotIn("Product Analyst|FoodCo", jobs)     # not fintech
        self.assertNotIn("Associate Product Manager|BankCo", jobs)  # USA only
        self.assertNotIn("Senior Product Manager|GH Co", jobs)
        self.assertNotIn("Product Analyst|GH Co", jobs)      # London

        health = self.read("health.json")
        broken = [s for s in health["sources"] if s["name"] == "Broken Co"][0]
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["error"], "HTTP 404")
        self.assertEqual(health["manual"][0]["careers"], "https://manual.example/careers")

    def test_first_seen_kept_and_closed_jobs_dropped(self):
        run.main()
        first = {j["id"]: j for j in self.read("jobs.json")["jobs"]}
        gh_id = next(i for i, j in first.items() if j["company"] == "GH Co")
        # Second run: Greenhouse no longer lists the APM role.
        GREENHOUSE["jobs"][0]["id"] = 999
        try:
            run.main()
        finally:
            GREENHOUSE["jobs"][0]["id"] = 1
        second = {j["id"]: j for j in self.read("jobs.json")["jobs"]}
        self.assertNotIn(gh_id, second)
        lever_id = next(i for i, j in first.items() if j["company"] == "Lever Co")
        self.assertEqual(second[lever_id]["first_seen"], first[lever_id]["first_seen"])


if __name__ == "__main__":
    unittest.main()
