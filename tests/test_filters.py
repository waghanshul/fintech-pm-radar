import unittest

from scraper.filters import (
    EARLY_BY_EXPERIENCE, GLOBAL_REMOTE, INDIA, INDIA_REMOTE,
    classify_generic_pm, classify_location, classify_title, extract_experience, is_fintech, strip_html,
)


class TitleTests(unittest.TestCase):
    def test_kept(self):
        cases = {
            "Associate Product Manager": "Associate Product Manager",
            "Associate Product Manager - Lending": "Associate Product Manager",
            "Associate Product Manager II": "Associate Product Manager",
            "APM - Payments": "Associate Product Manager",
            "Product Manager Associate": "Product Mgmt Associate",
            "Product Manager, Associate": "Product Mgmt Associate",
            "Product Associate, Data Products": "Product Associate",
            "Product Analyst 1": "Product Analyst",
            "Analyst, Product": "Product Analyst",
            "Specialist, Product Management": "Specialist, Product Management",
            "Assistant Manager, Product Management": "Assistant Manager, Product",
            "Associate Product Owner": "Associate Product Owner",
            "Product Manager I": "Junior PM / PM-1",
            "Product Manager 1 - Onboarding": "Junior PM / PM-1",
            "Junior Product Manager": "Junior PM / PM-1",
            "Global Banking and Markets - Product Management - Associate - Bengaluru": "Product Mgmt Associate",
            "Associate - Digital Product Management": "Product Mgmt Associate",
        }
        for title, label in cases.items():
            with self.subTest(title=title):
                self.assertEqual(classify_title(title), label)

    def test_dropped(self):
        for title in [
            "Senior Product Manager", "Product Manager II", "Product Manager - 2", "Lead Product Analyst",
            "Senior Specialist, Product Management", "Product Marketing Associate", "Software Engineer",
            "Product Designer", "Associate Product Manager Intern", "Senior Associate - Digital Product Management",
            "Director, Product Management", "Vice President, POM Product Owner", "Product Manager",
            "Sales Associate",
        ]:
            with self.subTest(title=title):
                self.assertIsNone(classify_title(title))


class GenericPMTests(unittest.TestCase):
    def test_low_experience_pm_kept(self):
        self.assertEqual(classify_generic_pm("Product Manager", "1–3 yrs"), EARLY_BY_EXPERIENCE)
        self.assertEqual(classify_generic_pm("Product Management - UPI Growth", "2+ yrs"), EARLY_BY_EXPERIENCE)
        self.assertEqual(classify_generic_pm("Product Manager (Transaction Monitoring)", "0–2 yrs"), EARLY_BY_EXPERIENCE)

    def test_dropped(self):
        self.assertIsNone(classify_generic_pm("Product Manager", "3–5 yrs"))
        self.assertIsNone(classify_generic_pm("Product Manager", ""))
        self.assertIsNone(classify_generic_pm("Senior Product Manager", "1–3 yrs"))
        self.assertIsNone(classify_generic_pm("Group Product Manager", "1–3 yrs"))
        self.assertIsNone(classify_generic_pm("Product Designer", "1–3 yrs"))
        self.assertIsNone(classify_generic_pm("Product Manager II", "1–3 yrs"))


class LocationTests(unittest.TestCase):
    def test_india(self):
        self.assertEqual(classify_location(["Bengaluru, Karnataka, India"]), INDIA)
        self.assertEqual(classify_location(["Pune"]), INDIA)
        self.assertEqual(classify_location(["Gurgaon/Bangalore"]), INDIA)

    def test_india_remote(self):
        self.assertEqual(classify_location(["India", "remote"]), INDIA_REMOTE)
        self.assertEqual(classify_location(["Remote - India"]), INDIA_REMOTE)
        self.assertEqual(classify_location(["Bengaluru"], remote_flag=True), INDIA_REMOTE)

    def test_global_remote(self):
        self.assertEqual(classify_location(["Remote"]), GLOBAL_REMOTE)
        self.assertEqual(classify_location(["Worldwide", "remote"]), GLOBAL_REMOTE)
        self.assertEqual(classify_location(["Remote - APAC"]), GLOBAL_REMOTE)

    def test_elsewhere(self):
        self.assertIsNone(classify_location(["London, UK"]))
        self.assertIsNone(classify_location(["Remote - US"]))
        self.assertIsNone(classify_location(["Remote (Europe)"]))
        self.assertIsNone(classify_location(["Singapore"]))
        self.assertIsNone(classify_location(["Based in Berlin"]))


class ExperienceTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(extract_experience("We need 1-3 years of experience in product."), "1–3 yrs")
        self.assertEqual(extract_experience("1 to 2.5 Years in PM"), "1–2.5 yrs")
        self.assertEqual(extract_experience("Product Associate (6 to 18 months of work exp)"), "6–18 months")
        self.assertEqual(extract_experience("Minimum 2 years of product management"), "2+ yrs")
        self.assertEqual(extract_experience("3+ years in fintech"), "3+ yrs")
        self.assertEqual(extract_experience("2 years of hands-on experience"), "2+ yrs")
        self.assertEqual(extract_experience("No requirement stated."), "")

    def test_ignores_non_experience_numbers(self):
        self.assertEqual(extract_experience("Founded 2015 with 2000 people across 12 cities"), "")


class FintechTests(unittest.TestCase):
    def test_fintech(self):
        self.assertTrue(is_fintech("APM", "Acme", "We build UPI payments and lending for merchants"))
        self.assertTrue(is_fintech("Product Analyst", "Fintech startup", ""))
        self.assertFalse(is_fintech("Product Analyst", "FoodCo", "Grow our restaurant delivery app"))


class HtmlTests(unittest.TestCase):
    def test_double_escaped(self):
        self.assertEqual(strip_html("&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;"), "Hello & welcome")


if __name__ == "__main__":
    unittest.main()
