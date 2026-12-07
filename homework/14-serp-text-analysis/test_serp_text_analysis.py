import unittest

from run import combine, norm, page_frequency


class SerpTextAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.serp = {"schema_version": 1, "dataset_kind": "test_fixture", "target_domain": "site.ru", "engines": {
            "google": {"snippets": [{"keyword": "купить тест", "title": "Тест", "snippet": "Купить тест"}],
                       "ngrams": [{"cluster": "купить тест", "ngram_1": "тест", "freq_1": 2,
                                    "ngram_2": "купить тест", "freq_2": 1}],
                       "titles": [{"cluster": "купить тест", "ngram_1": "тест", "freq_1": 1}],
                       "highlights": []}}}
        self.page = {"mode": "ngrams", "url": "https://site.ru/", "report": {
            "unigrams": [{"ngram": "тест", "count": 3}], "bigrams": [], "trigrams": []}}

    def test_normalization(self):
        self.assertEqual(norm("  Ёлка   ТЕСТ "), "елка тест")

    def test_page_frequency(self):
        self.assertEqual(page_frequency(self.page)["тест"], 3)

    def test_summary(self):
        out = combine(self.serp, self.page)
        self.assertEqual(out["summary"]["engines"], ["google"])
        self.assertEqual(out["network_requests"], 0)

    def test_present_and_missing(self):
        out = combine(self.serp, self.page)
        statuses = {row["phrase"]: row["status"] for row in out["page_comparison"]}
        self.assertEqual(statuses["тест"], "present")
        self.assertEqual(statuses["купить тест"], "missing")

    def test_frequency_aggregates_sources(self):
        out = combine(self.serp, self.page)
        row = next(row for row in out["page_comparison"] if row["phrase"] == "тест")
        self.assertEqual(row["top_frequency"], 3)
        self.assertEqual(row["sources"], "snippet, title")

    def test_invalid_serp_rejected(self):
        with self.assertRaises(ValueError):
            combine({}, self.page)

    def test_invalid_page_rejected(self):
        with self.assertRaises(ValueError):
            combine(self.serp, {})


if __name__ == "__main__":
    unittest.main()
