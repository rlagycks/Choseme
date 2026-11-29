"""Behavioral tests for the single-model recommendation flow."""

import unittest
from copy import deepcopy

from gorumi.laya_client import ModelUnavailable
from gorumi.recommendation import RecommendationEngine


def item(key, name, domain="food", family="rice", **attrs):
    return {
        "id": key,
        "name": name,
        "domain": domain,
        "family": family,
        "experience_group": key,
        "aliases": [],
        "tags": (["집"] if attrs.get("indoor", True) else ["외출"])
        + (["아침", "점심", "저녁"] if domain == "food" else []),
        "attributes": {
            "spicy": False,
            "indoor": True,
            "duration_minutes": 20,
            "cost_level": "low",
            "effort": "low",
            "company": "either",
            **attrs,
        },
    }


class RecordingRanker:
    def __init__(self):
        self.calls = []

    def rank(self, question, candidates, context):
        self.calls.append(deepcopy(candidates))
        return [x["id"] for x in candidates]

    def info(self):
        return {"backend": "test-double", "model_id": "test-only"}


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [
            item("spicy", "떡볶이", spicy=True),
            item("udon", "우동", family="noodles", cost_level="medium"),
            item("gimbap", "김밥"),
            item("bowl", "덮밥"),
            item("reading", "책 읽기", "leisure", "reading", cost_level="free"),
            item("walk", "산책", "leisure", "walk", indoor=False),
            item("craft", "종이접기", "leisure", "craft", cost_level="free"),
        ]
        self.ranker = RecordingRanker()
        self.engine = RecommendationEngine(self.catalog, self.ranker)

    def call(self, text="", state=None, **kwargs):
        return self.engine.recommend(message=text, state=state or {}, **kwargs)

    def test_food_exclusion_applied_before_model(self):
        result = self.call("오늘 저녁 매운 거 빼고 추천해 줘")
        self.assertEqual(result["status"], "succeeded")
        self.assertNotEqual(result["recommendation"]["id"], "spicy")
        self.assertTrue(all(not c["attributes"]["spicy"] for c in self.ranker.calls[0]))
        self.assertFalse(result["state"]["constraints"]["spicy"])

    def test_indoor_leisure(self):
        result = self.call("주말에 집에서 30분 안에 할 여가 추천")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["recommendation"]["domain"], "leisure")
        self.assertTrue(all(c["attributes"]["indoor"] for c in self.ranker.calls[0]))

    def test_followup_preserves_previous_exclusion(self):
        first = self.call("저녁 메뉴 안 맵게 골라줘")
        second = self.call("더 저렴하게", first["state"])
        self.assertFalse(second["state"]["constraints"]["spicy"])
        self.assertEqual(second["recommendation"]["attributes"]["cost_level"], "low")

    def test_unknown_topic_requests_candidates_without_model_call(self):
        result = self.call("졸업 선물 추천해 줘")
        self.assertEqual(result["status"], "needs_candidates")
        self.assertIsNone(result["recommendation"])
        self.assertEqual(self.ranker.calls, [])

    def test_supplied_candidates_continue_unsupported_topic(self):
        first = self.call("졸업 선물 추천해 줘")
        second = self.call("책과 머그컵 중 골라줘", first["state"])
        self.assertEqual(second["status"], "succeeded")
        self.assertIn(second["recommendation"]["name"], ["책", "머그컵"])
        self.assertEqual({c["name"] for c in self.ranker.calls[0]}, {"책", "머그컵"})

    def test_plain_candidate_list_answers_pending_candidate_request(self):
        first = self.call("졸업 선물 추천해 줘")
        for message in ("책, 머그컵, 꽃", "책\n머그컵\n꽃"):
            with self.subTest(message=message):
                result = self.call(message, first["state"])
                self.assertEqual(result["status"], "succeeded")
                self.assertEqual({c["name"] for c in self.ranker.calls[-1]}, {"책", "머그컵", "꽃"})
                self.assertFalse(result["state"].get("pending_candidates"))

    def test_punctuation_outside_candidate_request_is_not_a_candidate_list(self):
        result = self.call("책, 머그컵, 꽃")
        self.assertEqual(result["status"], "needs_candidates")
        self.assertEqual(self.ranker.calls, [])

    def test_pending_candidate_request_does_not_split_request_prose(self):
        first = self.call("졸업 선물 추천해 줘")
        result = self.call("후보는 잘 모르겠고, 그냥 추천해줘", first["state"])
        self.assertEqual(result["status"], "needs_candidates")
        self.assertEqual(self.ranker.calls, [])

    def test_explicit_known_candidates_are_not_replaced(self):
        result = self.call("우동, 김밥, 덮밥 중 골라줘")
        self.assertEqual({c["name"] for c in self.ranker.calls[0]}, {"우동", "김밥", "덮밥"})
        self.assertIn(result["recommendation"]["name"], {"우동", "김밥", "덮밥"})

    def test_all_ten_user_candidates_are_compared(self):
        values = [f"선물 {i}" for i in range(10)]
        result = self.call("선물 골라줘", candidates=values)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(len(self.ranker.calls[0]), 10)

    def test_eleven_candidates_rejected_not_truncated(self):
        with self.assertRaises(ValueError):
            self.call("골라줘", candidates=[str(i) for i in range(11)])
        self.assertEqual(self.ranker.calls, [])

    def test_other_does_not_repeat_or_loop_on_exhaustion(self):
        first = self.call("우동, 김밥 중 골라줘")
        second = self.call(state=first["state"], action="another")
        third = self.call(state=second["state"], action="another")
        self.assertNotEqual(first["recommendation"]["id"], second["recommendation"]["id"])
        self.assertEqual(third["status"], "no_candidates")
        self.assertIsNone(third["recommendation"])

    def test_semantic_duplicates_do_not_reappear(self):
        catalog = [item("a", "책 읽기", "leisure"), item("b", "독서하기", "leisure")]
        catalog[1]["experience_group"] = "a"
        engine = RecommendationEngine(catalog, self.ranker)
        one = engine.recommend(message="여가 추천", state={})
        two = engine.recommend(message="", state=one["state"], action="another")
        self.assertEqual(two["status"], "no_candidates")

    def test_refills_shortlist_instead_of_premature_exhaustion(self):
        catalog = [item(str(i), f"음식{i}", family=f"family{i % 4}") for i in range(20)]
        engine = RecommendationEngine(catalog, self.ranker)
        state = {}
        names = []
        for i in range(20):
            result = engine.recommend(
                message="저녁 추천" if i == 0 else "",
                state=state,
                action="message" if i == 0 else "another",
            )
            self.assertEqual(result["status"], "succeeded")
            names.append(result["recommendation"]["id"])
            state = result["state"]
        self.assertEqual(len(set(names)), 20)

    def test_unknown_attribute_is_not_assumed_safe(self):
        result = self.call("매운 것 빼고 골라줘", candidates=["신메뉴 A", "신메뉴 B"])
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(self.ranker.calls, [])

    def test_clarification_count_stops_at_two(self):
        state = {}
        for _ in range(5):
            result = self.call("잘 모르겠어", state)
            state = result["state"]
        self.assertLessEqual(state["clarification_count"], 2)
        self.assertNotIn("?", result["reply"])

    def test_skip_does_not_invent_unsupported_candidates(self):
        first = self.call("선물 추천해 줘")
        result = self.call("", first["state"], skip_clarification=True)
        self.assertEqual(result["status"], "needs_candidates")
        self.assertIsNone(result["recommendation"])

    def test_numeric_budget_never_claims_verified_price(self):
        result = self.call("5000원 이하 저녁 추천")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertIsNone(result["recommendation"])

    def test_input_state_remains_unchanged(self):
        state = {"constraints": {"spicy": False}, "domain": "food", "shown_ids": ["spicy"]}
        before = deepcopy(state)
        self.call("저녁 추천", state)
        self.assertEqual(state, before)

    def test_model_error_propagates_without_rules_fallback(self):
        def broken(*args):
            raise ModelUnavailable("test failure")

        self.ranker.rank = broken
        with self.assertRaises(ModelUnavailable):
            self.call("저녁 메뉴 추천")

    def test_invalid_model_choice_is_not_used(self):
        self.ranker.rank = lambda *args: ["not-in-candidates"]
        with self.assertRaises(ModelUnavailable):
            self.call("저녁 메뉴 추천")

    def test_candidate_exclusion_from_followup(self):
        first = self.call("저녁 추천")
        result = self.call("그건 빼고", first["state"])
        self.assertNotEqual(first["recommendation"]["id"], result["recommendation"]["id"])

    def test_negation_variants_never_select_spicy_food(self):
        for phrase in ("안 매운 저녁", "매운 거 안 먹을래 저녁 추천", "매운 것 말고 저녁"):
            with self.subTest(phrase=phrase):
                result = self.call(phrase)
                self.assertEqual(result["status"], "succeeded")
                self.assertFalse(result["recommendation"]["attributes"]["spicy"])

    def test_complex_negation_is_clarified(self):
        result = self.call("저녁은 매운 걸 싫어하지는 않아")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(self.ranker.calls, [])

    def test_explicit_named_exclusion_survives_other_request(self):
        first = self.call("저녁 우동 빼고 추천")
        self.assertNotEqual(first["recommendation"]["id"], "udon")
        second = self.call("", first["state"], action="another")
        self.assertNotEqual(second["recommendation"]["id"], "udon")

    def test_named_food_dislike_and_refusal_exclude_candidate(self):
        for message in ("우동은 싫어. 저녁 추천", "우동은 안 먹을래. 저녁 추천"):
            with self.subTest(message=message):
                result = self.call(message)
                self.assertEqual(result["status"], "succeeded")
                self.assertIn("udon", result["state"]["excluded_ids"])
                self.assertNotIn("udon", [c["id"] for c in self.ranker.calls[-1]])

    def test_minimum_duration_is_not_interpreted_as_maximum(self):
        for message in ("30분 이상 여가 추천", "최소 30분 여가 추천"):
            with self.subTest(message=message):
                result = self.call(message)
                self.assertEqual(result["status"], "needs_clarification")
                self.assertNotIn("duration_max", result["state"]["constraints"])
                self.assertEqual(self.ranker.calls, [])

    def test_maximum_duration_reply_resolves_previous_minimum_request(self):
        first = self.call("30분 이상 여가 추천")
        result = self.call("30분 이내로 할게", first["state"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["state"]["constraints"]["duration_max"], 30)

    def test_decimal_hour_duration_is_converted_without_dropping_integer_part(self):
        result = self.call("1.5시간 이내 여가 추천")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["state"]["constraints"]["duration_max"], 90)

    def test_unverified_dietary_requirements_are_not_ignored(self):
        for requirement in ("채식", "비건", "할랄", "땅콩 알레르기", "글루텐 프리"):
            with self.subTest(requirement=requirement):
                result = self.call(f"{requirement} 저녁 추천")
                self.assertEqual(result["status"], "needs_clarification")
                self.assertEqual(self.ranker.calls, [])

    def test_dietary_constraint_persists_until_explicitly_cleared(self):
        first = self.call("채식 저녁 추천")
        second = self.call("더 저렴하게", first["state"])
        self.assertEqual(second["status"], "needs_clarification")
        third = self.call("식이 조건 해제", second["state"])
        self.assertEqual(third["status"], "succeeded")

    def test_unrecognized_hard_exclusion_is_not_silently_ignored(self):
        result = self.call("저녁 해산물 빼고 추천")
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(self.ranker.calls, [])

    def test_unverified_exclusion_explains_an_available_recovery_path(self):
        first = self.call("해산물 빼고 저녁 추천")
        self.assertIn("제외 조건 해제", first["reply"])
        self.assertNotIn("후보를 알려", first["reply"])
        second = self.call("", first["state"], skip_clarification=True)
        self.assertIn("제외 조건 해제", second["reply"])

    def test_partial_model_ranking_fails(self):
        self.ranker.rank = lambda question, candidates, context: [candidates[0]["id"]]
        with self.assertRaises(ModelUnavailable):
            self.call("저녁 추천")

    def test_korean_particle_matches_name(self):
        result = self.call("여가 추천", candidates=["책 읽기"])
        self.assertIn("책 읽기는", result["reply"])
        self.assertNotIn("읽기은", result["reply"])

    def test_home_is_distinct_from_external_indoor(self):
        library = item("library", "도서관에서 독서", "leisure", "reading")
        library["tags"] = ["외출"]
        engine = RecommendationEngine(
            [library, item("home", "집에서 퍼즐", "leisure", "puzzle")], self.ranker
        )
        result = engine.recommend(message="집에서 여가 추천", state={})
        self.assertEqual(result["recommendation"]["id"], "home")
        self.assertNotIn("library", [c["id"] for c in self.ranker.calls[0]])

    def test_negated_location_is_clarified_before_positive_keyword_matching(self):
        for message in (
            "집에서 하기 싫어 여가 추천",
            "밖에서 놀기 싫어 여가 추천",
            "실내에서 놀고 싶지 않아 여가 추천",
        ):
            with self.subTest(message=message):
                result = self.call(message)
                self.assertEqual(result["status"], "needs_clarification")
                self.assertNotIn("home", result["state"]["constraints"])
                self.assertNotIn("indoor", result["state"]["constraints"])
                self.assertEqual(self.ranker.calls, [])

    def test_clear_location_answer_resolves_previous_ambiguous_negation(self):
        first = self.call("밖에서 놀기 싫어 여가 추천")
        result = self.call("집에서 할래", first["state"])
        self.assertEqual(result["status"], "succeeded")
        self.assertTrue(result["state"]["constraints"]["home"])
        self.assertTrue(all("집" in c["tags"] for c in self.ranker.calls[-1]))

    def test_budget_approximation_does_not_clear_unresolved_location(self):
        first = self.call("집에서 하기 싫어 5000원 이하 여가 추천")
        result = self.call("대략 저렴한 가격대로", first["state"])
        self.assertEqual(result["status"], "needs_clarification")
        self.assertEqual(self.ranker.calls, [])

    def test_excluding_home_does_not_exclude_indoor_cafe(self):
        cafe = item("cafe", "카페에서 독서", "leisure", "reading")
        cafe["tags"] = ["외출"]
        engine = RecommendationEngine([item("home", "집에서 퍼즐", "leisure"), cafe], self.ranker)
        result = engine.recommend(message="집 말고 여가 추천", state={})
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["recommendation"]["id"], "cafe")

    def test_clearing_unresolved_exclusion_allows_recommendation(self):
        first = self.call("해산물 빼고 저녁 추천")
        result = self.call("제외 조건 해제", first["state"])
        self.assertEqual(result["status"], "succeeded")

    def test_recent_history_softly_diversifies_a_new_conversation(self):
        first = self.call("저녁 추천")
        recent = [{**first["recommendation"], "template_id": first["metadata"]["template_id"]}]
        second = self.call("저녁 추천", {"recent_recommendations": recent})
        self.assertNotEqual(first["recommendation"]["id"], second["recommendation"]["id"])
        self.assertNotEqual(first["metadata"]["template_id"], second["metadata"]["template_id"])

    def test_recent_history_is_not_a_permanent_exclusion(self):
        engine = RecommendationEngine([item("only", "우동")], self.ranker)
        result = engine.recommend(
            message="저녁 추천",
            state={
                "recent_recommendations": [
                    {"id": "only", "experience_group": "only", "family": "rice"}
                ]
            },
        )
        self.assertEqual(result["status"], "succeeded")

    def test_changed_topic_requests_new_conversation(self):
        first = self.call("저녁 추천")
        for message in ("주말 여가 추천", "졸업 선물 추천"):
            result = self.call(message, first["state"])
            self.assertEqual(result["status"], "needs_clarification")
            self.assertIn("새 질문", result["reply"])
            self.assertEqual(result["state"]["domain"], "food")

    def test_dinner_catalog_uses_meal_tags_not_desserts(self):
        dessert = item("dessert", "팥빙수", family="dessert")
        dessert["tags"] = ["디저트"]
        meal = item("meal", "우동", family="noodles")
        meal["tags"] = ["저녁", "식사"]
        engine = RecommendationEngine([dessert, meal], self.ranker)
        result = engine.recommend(message="저녁 추천", state={})
        self.assertEqual(result["recommendation"]["id"], "meal")
        self.assertEqual([c["id"] for c in self.ranker.calls[0]], ["meal"])

    def test_explicit_user_dinner_choices_keep_user_intent(self):
        dessert = item("dessert", "팥빙수", family="dessert")
        dessert["tags"] = ["디저트"]
        engine = RecommendationEngine([dessert], self.ranker)
        result = engine.recommend(message="저녁으로 골라줘", state={}, candidates=["팥빙수"])
        self.assertEqual(result["status"], "succeeded")

    def test_no_false_memory_claim(self):
        result = self.call("저녁 메뉴 추천")
        self.assertNotIn("지난번에 좋아", result["reply"])
        self.assertEqual(result["metadata"]["personalization"], "cold_start")


if __name__ == "__main__":
    unittest.main()
