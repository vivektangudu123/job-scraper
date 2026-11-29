"""Unit tests for the Python job scraper."""
from __future__ import annotations

import datetime as _dt
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from jobscraper import digest, dossier, experience, runner
from jobscraper.models import Job, source_label
from jobscraper.sources import companies, http


class ModelsAndDedupeTests(unittest.TestCase):
    def test_linkedin_urls_canonicalize_across_subdomains_and_slugs(self):
        j1 = Job(
            title="SDE 1",
            company="Navi",
            location="Bengaluru",
            url="https://in.linkedin.com/jobs/view/sde-1-security-engineer-at-navi-4435216110?position=1&pageNum=0&refId=abc",
            source="linkedin",
        )
        j2 = Job(
            title="SDE 1",
            company="Navi",
            location="Bengaluru",
            url="https://www.linkedin.com/jobs/view/4435216110/",
            source="linkedin",
        )
        self.assertEqual(j1.clean_url(), "https://www.linkedin.com/jobs/view/4435216110")
        self.assertEqual(j1.dedupe_key(), j2.dedupe_key())
        # Legacy key preserves pre-canonicalization hash so existing seen_jobs.json still matches
        self.assertNotEqual(j1.legacy_dedupe_key(), j1.dedupe_key())

    def test_greenhouse_gh_jid_and_indeed_jk_params_are_preserved(self):
        s1 = Job("SWE", "Stripe", "Bengaluru", "https://stripe.com/jobs/search?gh_jid=8358823&gh_src=abc", "greenhouse")
        s2 = Job("SWE 2", "Stripe", "Bengaluru", "https://stripe.com/jobs/search?gh_jid=8185012&utm_source=x", "greenhouse")
        self.assertEqual(s1.clean_url(), "https://stripe.com/jobs/search?gh_jid=8358823")
        self.assertEqual(s2.clean_url(), "https://stripe.com/jobs/search?gh_jid=8185012")
        self.assertNotEqual(s1.dedupe_key(), s2.dedupe_key())
        self.assertNotEqual(s1.legacy_dedupe_key(), s2.legacy_dedupe_key())

    def test_source_labels_cover_companies_and_boards(self):
        self.assertEqual(source_label("ti"), "Texas Instruments")
        self.assertEqual(source_label("nvidia"), "NVIDIA")
        self.assertEqual(source_label("ebay"), "eBay")
        self.assertEqual(source_label("remoteok"), "RemoteOK")
        self.assertEqual(source_label("yc"), "Y Combinator")


class DigestTests(unittest.TestCase):
    def test_digest_renders_all_sources_and_links_dossier_review(self):
        jobs = [
            Job("SDE 1", "Navi", "Bengaluru", "https://www.linkedin.com/jobs/view/100001", "linkedin"),
            Job("Software Dev Engineer I", "Amazon", "Bengaluru", "https://www.amazon.jobs/en/jobs/1", "amazon"),
            Job("Embedded SW Engineer", "Texas Instruments", "Bengaluru", "https://careers.ti.com/job/2", "ti"),
            Job("Backend Engineer", "Acme", "Remote", "https://remoteok.com/jobs/3", "remoteok"),
            Job("Systems Engineer", "CustomCo", "Hyderabad", "https://custom.example/4", "customsource"),
        ]
        html_out = digest.build_html(jobs, name="Vivek", dossier_url="https://dossier.example.com/")
        self.assertIn("5 new job(s)", html_out)
        self.assertIn("LinkedIn &middot; 1 new", html_out)
        self.assertIn("Amazon &middot; 1 new", html_out)
        self.assertIn("Texas Instruments &middot; 1 new", html_out)
        self.assertIn("RemoteOK &middot; 1 new", html_out)
        self.assertIn("Customsource &middot; 1 new", html_out)
        self.assertIn("https://dossier.example.com/review", html_out)


class ExperienceFilterTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {
            "experience_filter": {
                "enabled": True,
                "max_years": 2,
                "include_title_keywords": ["sde-1", "sde 1", "junior", "associate", "engineer i"],
                "exclude_title_keywords": ["senior", "staff", "lead ", "sde-2", "sde ii"],
                "allowed_seniority": ["Entry level", "Associate"],
                "reject_seniority": ["Mid-Senior level", "Director"],
                "fetch_seniority": True,
                "keep_ambiguous": False,
            },
            "aws_cert_filter": {
                "enabled": True,
                "keywords": ["aws certified", "solutions architect associate"],
                "title_hints": ["aws", "cloud", "devops"],
            },
        }

    def test_min_years_ignores_company_history_and_degrees(self):
        jd = (
            "Over the past 2 years our Bengaluru team doubled in size. "
            "Requires a 4-year degree in Computer Science and 5+ years of C++ software experience."
        )
        self.assertEqual(experience.min_years_required(jd), 5)

        entry_jd = (
            "Requires a 4-year degree in CS and 1-2 years of relevant backend experience."
        )
        self.assertEqual(experience.min_years_required(entry_jd), 1)
        self.assertEqual(experience.min_years_required("Experience: 0-2 yrs"), 0)
        self.assertEqual(experience.min_years_required("Software Engineer (2+ years)"), 2)

    def test_evaluate_persists_fetched_description_and_seniority_onto_job(self):
        job = Job(
            title="Software Engineer",
            company="Example",
            location="Bengaluru",
            url="https://www.linkedin.com/jobs/view/999999",
            source="linkedin",
        )
        fetched_text = "Build low-latency C++ services. Requires 1+ years of experience in C++."
        keep, reason = experience.evaluate(
            job,
            self.cfg,
            fetch_detail=lambda _j: {"text": fetched_text, "seniority": "Not Applicable"},
        )
        self.assertTrue(keep)
        self.assertEqual(reason, "desc needs 1y")
        self.assertEqual(job.description, fetched_text)
        self.assertEqual(job.seniority, "Not Applicable")

    def test_senior_associate_and_sdeii_titles_are_rejected(self):
        for bad_title in (
            "Associate Vice President - Engineering",
            "Associate Director, Software",
            "Deals Advisory - Experienced Associate",
            "Software Development Engineer - SDEII",
        ):
            job = Job(bad_title, "BigCorp", "Bengaluru", "https://example.com/1", "linkedin")
            keep, _ = experience.evaluate(job, self.cfg)
            self.assertFalse(keep, f"Expected {bad_title!r} to be rejected")

    def test_aws_cert_rescues_senior_cloud_role(self):
        job = Job(
            title="Senior Cloud Engineer",
            company="CloudCo",
            location="Hyderabad",
            url="https://example.com/2",
            source="linkedin",
        )
        keep, reason = experience.evaluate(
            job,
            self.cfg,
            fetch_detail=lambda _j: {"text": "Must hold AWS Certified Solutions Architect Associate.", "seniority": "Mid-Senior level"},
        )
        self.assertTrue(keep)
        self.assertEqual(reason, "aws-cert (description)")

    def test_keep_ambiguous_companies_keeps_curated_swe_without_years_but_drops_linkedin_and_intermediate(self):
        cfg = {
            **self.cfg,
            "experience_filter": {**self.cfg["experience_filter"], "keep_ambiguous_companies": True},
        }
        gh_job = Job("Software Engineer", "Rubrik", "Bengaluru", "https://rubrik.com/job/1", "greenhouse", description="Strong C++ and distributed systems fundamentals.")
        li_job = Job("Software Engineer", "Agency", "Bengaluru", "https://www.linkedin.com/jobs/view/123456", "linkedin", description="Strong C++ fundamentals.")
        mid_job = Job("Intermediate Backend Engineer", "GitLab", "Bengaluru", "https://gitlab.com/job/2", "greenhouse", description="Strong Ruby/Go skills.")

        self.assertEqual(experience.evaluate(gh_job, cfg), (True, "company role (no yrs stated)"))
        self.assertEqual(experience.evaluate(li_job, cfg), (False, "unconfirmed"))
        self.assertFalse(experience.evaluate(mid_job, cfg)[0])


class DossierAndRunnerTests(unittest.TestCase):
    def test_posted_at_parses_iso_epoch_amazon_and_workday_dates(self):
        ref = _dt.date(2026, 10, 28)
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="2026-10-27T10:00:00Z"), today=ref), "2026-10-27")
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="1729987200000"), today=ref), "2024-10-27")
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="October 27, 2026"), today=ref), "2026-10-27")
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="Posted Today"), today=ref), "2026-10-28")
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="Posted Yesterday"), today=ref), "2026-10-27")
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="Posted 3 Days Ago"), today=ref), "2026-10-25")
        self.assertEqual(dossier._posted_at(Job("T", "C", "L", "u", "s", posted="Posted 30+ Days Ago"), today=ref), "")

    def test_failed_dossier_push_buffers_and_retries_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            seen_file = tmp_path / "seen.json"
            digest_file = tmp_path / "digest.html"
            pending_file = tmp_path / "pending.json"

            sample_job = Job(
                title="SDE-1",
                company="Example",
                location="Bengaluru",
                url="https://example.com/jobs/42",
                source="linkedin",
                description="Entry level C++ role requiring 1 year of experience.",
            )
            cfg = {
                "keywords": ["SDE-1"],
                "locations": ["Bengaluru"],
                "sources": {"linkedin": True},
                "title_blocklist": [],
                "experience_filter": {"enabled": False},
                "companies": {"enabled": False},
                "boards": {"enabled": False},
                "write_to_tracker": False,
                "dossier": {"enabled": True},
            }

            env = {"DOSSIER_URL": "http://127.0.0.1:9", "SCRAPER_TOKEN": "t" * 32}
            with (
                patch.dict("os.environ", env, clear=False),
                patch.dict(runner.SCRAPERS, {"linkedin": lambda *_: [sample_job]}),
                patch("jobscraper.dossier._post", side_effect=urllib.error.URLError("connection refused")),
                patch("jobscraper.runner.load_email_config", return_value=None),
            ):
                count1 = runner.run(
                    cfg,
                    seen_file=seen_file,
                    digest_file=digest_file,
                    pending_file=pending_file,
                    profile="vivek",
                )
                self.assertEqual(count1, 1)
                self.assertTrue(pending_file.exists(), "Failed push should buffer unsent job")

            # Second run finds 0 new jobs, but flushes the buffered job once Dossier is reachable!
            sent_payloads: list[dict] = []
            with (
                patch.dict("os.environ", env, clear=False),
                patch.dict(runner.SCRAPERS, {"linkedin": lambda *_: [sample_job]}),
                patch("jobscraper.dossier._post", side_effect=lambda _u, _t, payload: (sent_payloads.append(payload) or {"received": 1, "added": 1, "skipped": 0, "invalid": 0})),
                patch("jobscraper.runner.load_email_config", return_value=None),
            ):
                count2 = runner.run(
                    cfg,
                    seen_file=seen_file,
                    digest_file=digest_file,
                    pending_file=pending_file,
                    profile="vivek",
                )
                self.assertEqual(count2, 0)
                self.assertEqual(len(sent_payloads), 1)
                self.assertEqual(len(sent_payloads[0]["jobs"]), 1)
                self.assertFalse(pending_file.exists(), "Successful retry should delete pending buffer")

    def test_prune_seen_drops_expired_stamps(self):
        today = _dt.date(2026, 11, 29)
        seen = {
            "old": "2026-06-01",
            "recent": "2026-11-15",
        }
        pruned = runner._prune_seen(seen, retention_days=90, today=today)
        self.assertNotIn("old", pruned)
        self.assertIn("recent", pruned)


class CompaniesAndHttpTests(unittest.TestCase):
    def tearDown(self):
        http.reset_blocked_hosts()

    def test_microsoft_respects_location_and_engineering_filters(self):
        cfg = {
            "companies": {
                "enabled": True,
                "microsoft": True,
                "keywords": ["c++"],
                "location_filter": ["bengaluru", "hyderabad"],
                "microsoft_location": "India",
            }
        }
        ms_jobs = [
            Job("Software Engineer", "Microsoft", "Noida, Uttar Pradesh, India", "https://ms/1", "microsoft"),
            Job("Software Engineer", "Microsoft", "Hyderabad, Telangana, India", "https://ms/2", "microsoft"),
            Job("Technical Recruiter", "Microsoft", "Bengaluru, Karnataka, India", "https://ms/3", "microsoft"),
        ]
        with patch("jobscraper.sources.companies._microsoft_search", return_value=ms_jobs):
            kept = companies.scrape_all(cfg)
        self.assertEqual([j.url for j in kept], ["https://ms/2"])

    def test_circuit_breaker_trips_after_repeated_blocks(self):
        http.reset_blocked_hosts()

        class FakeResp:
            status_code = 406

        with patch.object(http.session, "get", return_value=FakeResp()):
            r1 = http.get("https://blocked.example/jobs", retries=0)
            self.assertEqual(r1.status_code, 406)
            r2 = http.get("https://blocked.example/jobs", retries=0)
            self.assertEqual(r2.status_code, 406)
            with self.assertRaises(http.HostBlockedError):
                http.get("https://blocked.example/jobs", retries=0)

    def test_linkedin_and_429_never_trip_circuit_breaker(self):
        http.reset_blocked_hosts()

        class Fake429:
            status_code = 429

        with patch.object(http.session, "get", return_value=Fake429()):
            for _ in range(4):
                resp = http.get("https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/1", retries=0)
                self.assertEqual(resp.status_code, 429)
            for _ in range(4):
                resp = http.get("https://other.example/api", retries=0)
                self.assertEqual(resp.status_code, 429)

    def test_my_greenhouse_inertia_parser_and_expired_cookie_fallback(self):
        html_page = (
            '<html><body><div id="app" data-page="{&quot;component&quot;:&quot;jobs&quot;,'
            '&quot;props&quot;:{&quot;moreResultsAvailable&quot;:false,&quot;jobPosts&quot;:['
            '{&quot;id&quot;:8345505,&quot;title&quot;:&quot;Member Of Technical Staff, Datapath Engineering (C,C++)&quot;,'
            '&quot;companyName&quot;:&quot;Pure Storage&quot;,&quot;urlToken&quot;:&quot;purestorage&quot;,'
            '&quot;publicUrl&quot;:&quot;https://job-boards.greenhouse.io/purestorage/jobs/8345505&quot;,'
            '&quot;locations&quot;:[&quot;Bengaluru, KA&quot;],&quot;firstPublished&quot;:&quot;2026-11-28T10:00:00Z&quot;}'
            ']}}"></div></body></html>'
        )

        class OkResp:
            status_code = 200
            url = "https://my.greenhouse.io/jobs/search"
            text = html_page

        with (
            patch.dict("os.environ", {"MY_GREENHOUSE_COOKIE": "_gh_sess=test123"}, clear=False),
            patch("jobscraper.sources.http.get", return_value=OkResp()),
        ):
            found = companies._my_greenhouse_search(["c++"], {"posted_within_hours": 24, "request_delay_seconds": 0})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].company, "Pure Storage")
        self.assertTrue(companies._is_eng_role(found[0].title))
        self.assertEqual(found[0].detail_url, "https://boards-api.greenhouse.io/v1/boards/purestorage/jobs/8345505?content=true")

        class ExpiredResp:
            status_code = 200
            url = "https://my.greenhouse.io/users/sign_in"
            text = "<html>Sign in</html>"

        with (
            patch.dict("os.environ", {"MY_GREENHOUSE_COOKIE": "expired"}, clear=False),
            patch("jobscraper.sources.http.get", return_value=ExpiredResp()),
        ):
            self.assertEqual(companies._my_greenhouse_search(["c++"], {"request_delay_seconds": 0}), [])


if __name__ == "__main__":
    unittest.main()
