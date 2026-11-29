"""Contract and diversity checks for the local recommendation seed catalog."""

import json
import re
import unittest
from collections import Counter
from pathlib import Path

CATALOG = Path(__file__).parents[1] / "src" / "gorumi" / "data" / "catalog.json"


def normalize(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


class CatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.document = json.loads(CATALOG.read_text(encoding="utf-8"))
        self.candidates = self.document["candidates"]

    def test_catalog_meets_seed_targets_with_multiple_families(self) -> None:
        counts = Counter(item["domain"] for item in self.candidates)
        self.assertGreaterEqual(counts["food"], 200)
        self.assertGreaterEqual(counts["leisure"], 150)
        for domain, minimum_families, minimum_experiences in (
            ("food", 12, 120),
            ("leisure", 10, 100),
        ):
            items = [item for item in self.candidates if item["domain"] == domain]
            self.assertGreaterEqual(len({item["family"] for item in items}), minimum_families)
            self.assertGreaterEqual(
                len({item["experience_group"] for item in items}), minimum_experiences
            )

    def test_catalog_contract_has_known_types_and_no_duplicate_ids(self) -> None:
        self.assertEqual(set(self.document), {"version", "candidates"})
        self.assertRegex(self.document["version"], r"^\d{4}-\d{2}-\d{2}\.\d+$")
        fields = {
            "id",
            "name",
            "domain",
            "family",
            "experience_group",
            "aliases",
            "tags",
            "attributes",
        }
        attribute_fields = {
            "spicy",
            "indoor",
            "duration_minutes",
            "cost_level",
            "effort",
            "company",
        }
        identifiers = set()
        for item in self.candidates:
            with self.subTest(candidate=item.get("id")):
                self.assertEqual(set(item), fields)
                self.assertRegex(item["id"], r"^(food|leisure)_[a-z0-9_]+$")
                self.assertNotIn(item["id"], identifiers)
                identifiers.add(item["id"])
                self.assertIn(item["domain"], {"food", "leisure"})
                self.assertTrue(item["name"].strip())
                self.assertTrue(item["family"].strip())
                self.assertTrue(item["experience_group"].strip())
                for key in ("aliases", "tags"):
                    self.assertIsInstance(item[key], list)
                    self.assertTrue(all(isinstance(v, str) and v.strip() for v in item[key]))
                    self.assertEqual(len(item[key]), len(set(item[key])))
                attrs = item["attributes"]
                self.assertEqual(set(attrs), attribute_fields)
                for key in ("spicy", "indoor"):
                    self.assertTrue(attrs[key] is None or type(attrs[key]) is bool)
                duration = attrs["duration_minutes"]
                self.assertTrue(duration is None or type(duration) is int and 0 < duration <= 480)
                self.assertIn(attrs["cost_level"], {"free", "low", "medium", "high"})
                self.assertIn(attrs["effort"], {"low", "medium", "high"})
                self.assertIn(attrs["company"], {"alone", "together", "either"})

    def test_names_and_aliases_do_not_inflate_candidate_count(self) -> None:
        seen = {}
        for item in self.candidates:
            # Synonyms belong to a candidate, not additional recommendations.
            for value in {normalize(item["name"]), *(normalize(a) for a in item["aliases"])}:
                self.assertNotIn(value, seen, f"{value}: {seen.get(value)} / {item['id']}")
                seen[value] = item["id"]

    def test_common_food_examples_and_unknown_attributes_are_explicit(self) -> None:
        by_name = {item["name"]: item for item in self.candidates}
        for name in ("우동", "김밥", "덮밥", "떡볶이"):
            self.assertIn(name, by_name)
        self.assertIs(by_name["우동"]["attributes"]["spicy"], False)
        self.assertIs(by_name["떡볶이"]["attributes"]["spicy"], True)
        self.assertIsNone(by_name["덮밥"]["attributes"]["spicy"])
        self.assertTrue(any(item["attributes"]["spicy"] is None for item in self.candidates))

    def test_home_activities_are_distinct_from_out_of_home_indoor_venues(self) -> None:
        by_name = {item["name"]: item for item in self.candidates}
        self.assertIn("집", by_name["하루 일기 쓰기"]["tags"])
        self.assertIn("외출", by_name["도서관에서 책 고르기"]["tags"])
        self.assertNotIn("집", by_name["도서관에서 책 고르기"]["tags"])
        self.assertNotIn("집", by_name["가까운 실내 수영장 이용하기"]["tags"])
        self.assertTrue(by_name["도서관에서 책 고르기"]["attributes"]["indoor"])

    def test_common_constraints_still_leave_meaningful_choice(self) -> None:
        mild_budget_food = [
            item
            for item in self.candidates
            if item["domain"] == "food"
            and item["attributes"]["spicy"] is False
            and item["attributes"]["cost_level"] == "low"
        ]
        short_home_free = [
            item
            for item in self.candidates
            if item["domain"] == "leisure"
            and item["attributes"]["indoor"] is True
            and item["attributes"]["duration_minutes"] <= 30
            and item["attributes"]["cost_level"] == "free"
            and item["attributes"]["company"] != "together"
        ]
        self.assertGreaterEqual(len(mild_budget_food), 20)
        self.assertGreaterEqual(len(short_home_free), 20)
        self.assertGreaterEqual(len({item["family"] for item in short_home_free}), 5)


if __name__ == "__main__":
    unittest.main()
