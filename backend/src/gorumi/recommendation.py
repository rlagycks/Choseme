"""Conservative Korean rules and stateful diversity around one Laya ranker.

Rules never generate unseen catalog facts or turn model errors into fake predictions.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Callable
from copy import deepcopy
from typing import Any, Protocol

from .laya_client import ModelUnavailable
from .personalization import (
    TEMPERAMENT_LABELS,
    explain_personalization,
    preference_score,
    temperament_bonus,
)


class Ranker(Protocol):
    def rank(self, question: str, candidates: list[dict], context: dict) -> list[str]: ...
    def info(self) -> dict: ...


_REPLY_TEMPLATES = (
    "{topic} 어때요? {reason}",
    "이번에는 {object} 골라봤어요. {reason}",
    "{name} 쪽을 제안할게요. {reason}",
    "지금은 {subject} 어떨까요? {reason}",
    "오늘의 후보로 {object} 골랐어요. {reason}",
    "{object} 한번 살펴보세요. {reason}",
    "이 선택은 어때요: {name}. {reason}",
    "이번 선택은 {name}입니다. {reason}",
    "{name}으로 가볼까요? {reason}",
    "제 추천은 {name}입니다. {reason}",
)
_TEMPLATES_BY_TEMPERAMENT: dict[str, tuple[str, ...]] = {
    "calm": (
        "천천히 고른다면 {topic} 어때요? {reason}",
        "마음이 놓이는 쪽으로 {object} 추천해 볼게요. {reason}",
        "차분하게 {name} 쪽이 편안할 것 같아요. {reason}",
        "지금은 {subject} 한결 편안할 거예요. {reason}",
        "오늘 분위기와 어울리는 {object} 골라봤어요. {reason}",
        "부드럽게 {object} 한번 살펴보시는 건 어때요? {reason}",
        "조용히 어울릴 만한 선택은 {name} 쪽이에요. {reason}",
        "무리 없이 고르기 좋은 {name}입니다. {reason}",
        "편안한 마음으로 {object} 골라볼까요? {reason}",
        "가장 차분해 보이는 추천은 {name}입니다. {reason}",
    ),
    "curious": (
        "색다르게 {topic} 어떨까요? {reason}",
        "이번엔 {object} 한번 시도해 보는 것도 재밌겠어요! {reason}",
        "조금 새로운 느낌으로 {name} 쪽을 골라봤어요. {reason}",
        "은근히 끌릴 만한 건 {subject} 아닐까요? {reason}",
        "오늘의 색다른 후보로 {object} 추천할게요! {reason}",
        "기분 전환 겸 {object} 한번 살펴보세요. {reason}",
        "이번 선택은 톡톡 튀는 {name} 어때요? {reason}",
        "흥미로울 만한 선택지는 {name}입니다! {reason}",
        "가볍게 새로운 시도로 {object} 골라볼까요? {reason}",
        "호기심이 가는 추천은 {name}입니다! {reason}",
    ),
    "practical": (
        "딱 깔끔하게 {topic} 어때요? {reason}",
        "부담 덜한 쪽으로는 {object} 추천할게요. {reason}",
        "실속 있게 {name} 쪽이 제일 무난해요. {reason}",
        "지금 조건엔 {subject} 딱 맞을 거예요. {reason}",
        "효율적인 선택으로 {object} 골랐어요. {reason}",
        "복잡할 것 없이 {object} 한번 살펴보세요. {reason}",
        "바로 고르기 좋은 선택은 {name} 쪽이에요. {reason}",
        "군더더기 없는 선택은 {name}입니다. {reason}",
        "간결하게 {object} 선택해 볼까요? {reason}",
        "가장 실속 있는 추천은 {name}입니다. {reason}",
    ),
    "default": _REPLY_TEMPLATES,
}
_COST = {"free": 0, "low": 1, "medium": 2, "high": 3}
_REJECTION = (
    r"(?:빼(?:고|줘|주세요)?|제외(?:하고)?|말고|싫(?:어|고|다|어요)?"
    r"|안\s*먹(?:을래|어|고|는다|을\s*거야)?|먹기\s*싫(?:어|어요)?)"
)
_SOUP_NAME_TOKENS = (
    "잔치국수",
    "칼국수",
    "콩국수",
    "쌀국수",
    "탕",
    "찌개",
    "전골",
    "샤부샤부",
    "우동",
    "라멘",
    "짬뽕",
    "울면",
    "탄탄면",
    "라면",
    "수제비",
    "물냉면",
    "온소바",
    "김치말이밥",
)
_KOREAN_EXTRA_NAMES = frozenset(
    {
        "감자전",
        "김치전",
        "부추전",
        "해물파전",
        "녹두전",
        "김치볶음밥",
        "깍두기볶음밥",
        "고등어구이",
        "삼치구이",
        "갈치구이",
        "삼겹살구이",
        "목살구이",
        "떡갈비",
        "불고기덮밥",
        "제육덮밥",
        "덮밥",
        "찹쌀떡",
        "인절미",
        "약과",
        "호떡",
        "붕어빵",
    }
)
_JAPANESE_EXTRA_NAMES = frozenset(
    {
        "규동",
        "가츠동",
        "오야코동",
        "텐동",
        "장어덮밥",
        "돈가스",
        "치킨가스",
        "생선가스",
        "새우튀김",
        "오므라이스",
        "샤부샤부",
        "양갱",
        "밤만주",
    }
)
_WESTERN_EXTRA_NAMES = frozenset(
    {
        "토마토스파게티",
        "크림파스타",
        "시저샐러드",
        "콥샐러드",
        "카프레제",
        "리코타치즈샐러드",
        "그릴드치즈",
        "파니니",
        "BLT 샌드위치",
        "클럽샌드위치",
        "프렌치토스트",
        "팬케이크",
    }
)
_CATEGORY_EXCLUSIONS: tuple[tuple[str, Callable[[dict], bool]], ...] = (
    (
        r"면류|면|국수",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") in {"korean_noodles", "japanese_noodles", "global_noodles"}
            or "면" in c.get("tags", [])
            or c.get("name") == "라면"
        ),
    ),
    (
        r"국물|찌개|탕",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") in {"clear_soup", "stew"}
            or bool(set(c.get("tags", [])) & {"국물", "국", "찌개"})
            or (
                c.get("name") not in {"야키우동", "붓카케우동"}
                and (
                    c.get("name", "").endswith("국")
                    or any(tok in c.get("name", "") for tok in _SOUP_NAME_TOKENS)
                )
            )
        ),
    ),
    (
        r"밥류|밥",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") in {"rice_plate", "rice_bowl", "fried_rice", "porridge"}
            or bool(set(c.get("tags", [])) & {"밥", "덮밥", "볶음밥", "죽"})
            or c.get("name")
            in {"김밥", "참치김밥", "충무김밥", "버섯리소토", "비리야니", "연어포케"}
        ),
    ),
    (
        r"튀김|기름진",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") == "fried_pancake"
            or "튀김" in c.get("tags", [])
            or c.get("name") in {"텐동", "가츠동", "피시앤칩스"}
        ),
    ),
    (
        r"빵|베이커리|샌드위치",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") in {"bakery", "sandwich"}
            or bool(set(c.get("tags", [])) & {"빵", "샌드위치"})
            or c.get("name") == "후무스와 피타빵"
        ),
    ),
    (
        r"디저트|간식|달달한",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") == "dessert"
            or bool(set(c.get("tags", [])) & {"디저트", "간식"})
        ),
    ),
    (
        r"한식",
        lambda c: c.get("domain") == "food"
        and (
            (
                c.get("family")
                in {
                    "rice_plate",
                    "korean_noodles",
                    "clear_soup",
                    "stew",
                    "braised_steamed",
                    "porridge",
                    "street_meal",
                }
                and c.get("name") != "샤부샤부"
            )
            or "한식" in c.get("tags", [])
            or c.get("name") in _KOREAN_EXTRA_NAMES
        ),
    ),
    (
        r"일식",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") == "japanese_noodles"
            or "일식" in c.get("tags", [])
            or c.get("name") in _JAPANESE_EXTRA_NAMES
        ),
    ),
    (
        r"양식",
        lambda c: c.get("domain") == "food"
        and (
            c.get("family") == "western_plate"
            or "양식" in c.get("tags", [])
            or c.get("name") in _WESTERN_EXTRA_NAMES
        ),
    ),
    (
        r"분식",
        lambda c: c.get("domain") == "food"
        and (c.get("family") == "street_meal" or "분식" in c.get("tags", [])),
    ),
    (
        r"샐러드",
        lambda c: c.get("domain") == "food"
        and (c.get("family") == "salad" or "샐러드" in c.get("tags", [])),
    ),
    (
        r"운동|활동적인",
        lambda c: c.get("domain") == "leisure"
        and (
            c.get("family") == "movement"
            or bool(set(c.get("tags", [])) & {"몸움직이기", "활동"})
        ),
    ),
    (
        r"독서|책",
        lambda c: c.get("domain") == "leisure"
        and (
            c.get("family") == "reading_writing"
            or "읽기" in c.get("tags", [])
            or bool(re.search(r"(?<![가-힣])책(?![가-힣])", c.get("name", "")))
        ),
    ),
    (
        r"영상|영화",
        lambda c: c.get("domain") == "leisure" and "영상" in c.get("tags", []),
    ),
    (
        r"게임",
        lambda c: c.get("domain") == "leisure"
        and ("게임" in c.get("tags", []) or "게임" in c.get("name", "")),
    ),
    (
        r"요리",
        lambda c: c.get("domain") == "leisure"
        and (c.get("family") == "cooking_hobby" or "요리" in c.get("tags", [])),
    ),
)


def _particle(name: str, consonant: str, vowel: str) -> str:
    code = ord(name[-1])
    has_final = 0xAC00 <= code <= 0xD7A3 and (code - 0xAC00) % 28 != 0
    return name + (consonant if has_final else vowel)


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", text.casefold()).strip(" .!?\"'")


def _explicit_candidates(message: str) -> list[str] | None:
    # A boundary marker is required: punctuation in ordinary prose is not a list.
    found = re.search(r"^(.+?)\s+중(?:에서|에)?(?:\s|$)", message)
    if not found:
        return None
    raw = re.sub(r"^(?:오늘\s*)?(?:저녁|점심|아침|선물)(?:은|는|으로)?\s+", "", found[1])
    parts = re.split(r"\s*[,，、\n/]\s*|\s+(?:또는|아니면|vs\.?|VS\.?)\s+", raw)
    if len(parts) == 1:
        pair = re.fullmatch(r"(.+?)(?:와|과|랑|하고)\s+(.+)", raw)
        if pair:
            parts = [pair[1], pair[2]]
    cleaned = [x.strip(" \t\"'") for x in parts if x.strip()]
    return cleaned if len(cleaned) >= 2 else None


def _candidate_reply(message: str) -> list[str] | None:
    """Accept a simple list only while answering an explicit request for candidates."""
    parts = [part.strip(" \t\"'") for part in re.split(r"[,，、\n/]", message)]
    if len(parts) < 2 or any(
        not part or re.search(r"[.!?。！？]|추천|골라|알려|모르|없어|싫어|싶어", part)
        for part in parts
    ):
        return None
    return parts


def _domain(message: str) -> str | None:
    if re.search(r"선물|노트북|휴대폰|이직|주식|보험|자동차|옷|신발|구매", message):
        return None
    if re.search(
        r"음식|식사|메뉴|먹|저녁|점심|아침|배고|간식|야식|혼밥|한\s*끼|반찬|국물|디저트",
        message,
    ):
        return "food"
    if re.search(
        r"여가|휴일|쉬는\s*날|주말|놀|활동|뭐\s*하지|뭐\s*할까|취미|산책|영화|독서"
        r"|심심|퇴근|할\s*거|할\s*일|기분\s*전환|쉬고\s*싶|혼자\s*시간",
        message,
    ):
        return "leisure"
    return None


def _conditions(message: str, previous: dict) -> tuple[dict, str | None]:
    conditions = deepcopy(previous)
    uncertainty = None
    meal = re.search(r"아침|점심|저녁", message)
    if meal and not re.search(r"간식|후식|디저트|야식", message):
        conditions["meal"] = meal[0]
    if re.search(
        r"매운.{0,8}(?:빼|제외|싫|말고|안\s*먹)|맵지\s*않|안\s*(?:맵|매운)|맵게\s*말고", message
    ):
        conditions["spicy"] = False
    elif re.search(r"매운\s*(?:것|거|음식|메뉴)|맵게", message):
        conditions["spicy"] = True
    if re.search(r"매워도\s*(?:돼|괜찮)|맵기.{0,5}(?:상관없|상관\s*없)", message):
        conditions.pop("spicy", None)
    negative_location = re.search(
        r"(?:집\s*안에서|집에서|실내(?:에서)?|실외(?:에서)?|야외(?:에서)?|밖에서)"
        r".{0,20}(?:싫|안\s*(?:하|할|놀)|(?:하|놀|가|싶)지\s*않)",
        message,
    )
    if negative_location:
        conditions["unverified_location"] = message
    else:
        if re.search(r"집에서|집\s*안에서|실내|밖\s*말고", message):
            conditions["indoor"] = True
            conditions.pop("unverified_location", None)
        elif re.search(r"야외|실외|밖에서", message):
            conditions["indoor"] = False
            conditions.pop("unverified_location", None)
        if re.search(r"집에서|집\s*안에서", message):
            conditions["home"] = True
        elif re.search(r"집\s*말고|외출|밖에서|야외", message):
            conditions["home"] = False
            conditions.pop("unverified_location", None)
    if re.search(r"저렴|싸게|가성비|돈.{0,3}(?:적게|아끼)", message):
        conditions["cost_max"] = "low"
    if re.search(r"무료|돈\s*(?:안|없이)|비용\s*없이", message):
        conditions["cost_max"] = "free"
    if re.search(r"(?:가격|돈|비용|예산).{0,6}상관\s*없", message):
        conditions.pop("cost_max", None)
        conditions.pop("budget_won", None)
    budget = re.search(r"(\d[\d,]*)\s*(만\s*)?원", message)
    if budget:
        value = int(budget[1].replace(",", "")) * (10000 if budget[2] else 1)
        conditions["budget_won"] = value
    if "budget_won" in conditions:
        uncertainty = (
            "실제 가격을 확인할 수 없어요. "
            "예산을 대략적인 저렴한 가격대로 바꾸거나 조건을 수정해 주세요."
        )
        if re.search(r"대략|가격대|저렴한\s*(?:걸|것|거)|가격은\s*상관", message) and not budget:
            conditions.pop("budget_won", None)
            conditions["cost_max"] = "low"
            uncertainty = None
    durations = list(re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(분|시간)", message))
    if durations:
        duration = durations[0]
        minutes = float(duration[1]) * (60 if duration[2] == "시간" else 1)
        unsupported_duration = (
            len(durations) != 1
            or not 0 < minutes <= 1440
            or re.match(r"\s*(?:이상|초과|넘|보다|반)", message[duration.end() :])
            or re.search(r"최소\s*$|\d\s*[~∼〜–-]\s*$", message[: duration.start()])
        )
        if unsupported_duration:
            conditions["unverified_duration"] = message
        else:
            conditions["duration_max"] = int(minutes) if minutes.is_integer() else minutes
            conditions.pop("unverified_duration", None)
    elif re.search(r"짧게|잠깐|금방|짧은", message):
        conditions["duration_max"] = 30
        conditions.pop("unverified_duration", None)
    if "unverified_duration" in conditions:
        uncertainty = (
            "시간 조건을 확인하고 싶어요. 현재는 '30분 이내'처럼 최대 시간을 정할 수 있어요."
        )
    if "unverified_location" in conditions:
        uncertainty = (
            "원하는 장소를 확인하고 싶어요. "
            "'집에서', '집 말고', '실내에서', '야외에서'처럼 다시 알려주세요."
        )
    if re.search(r"간단|간편|수고.{0,3}(?:적|덜)|가볍게", message):
        conditions["effort"] = "low"
    if re.search(r"혼자|나\s*혼자", message):
        conditions["company"] = "alone"
    elif re.search(r"함께|같이|친구랑|둘이", message):
        conditions["company"] = "together"
    if re.search(r"(?:싫|빼|제외).{0,5}(?:않|마)|너무.{0,5}맵.{0,5}않", message):
        conditions["unverified_expression"] = message
    if "unverified_expression" in conditions:
        uncertainty = "조건의 뜻을 정확히 확인하고 싶어요. 원하는 조건을 짧게 다시 알려주세요."
    if re.search(r"채식|비건|베지테리언|할랄|코셔|알레르기|글루텐\s*프리|락토\s*프리", message):
        conditions["unverified_diet"] = message
    if "unverified_diet" in conditions:
        uncertainty = (
            "현재 후보에는 식이 조건이나 알레르기 관련 확인된 정보가 없어요. "
            "이 조건을 보장하며 추천할 수 없어요. 다른 기준으로 고르려면 "
            "'식이 조건 해제'를 입력하거나 새 질문으로 시작해 주세요."
        )
    return conditions, uncertainty


def _eligibility(candidate: dict, conditions: dict) -> bool | None:
    attrs = candidate.get("attributes", {})
    unknown = False
    for key in ("spicy", "indoor", "effort"):
        if key in conditions:
            if attrs.get(key) is None:
                unknown = True
            elif attrs[key] != conditions[key]:
                return False
    if "home" in conditions:
        tags = candidate.get("tags", [])
        if "집" not in tags and "외출" not in tags:
            unknown = True
        elif ("집" if conditions["home"] else "외출") not in tags:
            return False
    if "duration_max" in conditions:
        if attrs.get("duration_minutes") is None:
            unknown = True
        elif attrs["duration_minutes"] > conditions["duration_max"]:
            return False
    if "cost_max" in conditions:
        if attrs.get("cost_level") not in _COST:
            unknown = True
        elif _COST[attrs["cost_level"]] > _COST[conditions["cost_max"]]:
            return False
    if "company" in conditions:
        if attrs.get("company") is None:
            unknown = True
        elif attrs["company"] not in (conditions["company"], "either"):
            return False
    return None if unknown else True


class RecommendationEngine:
    def __init__(self, catalog: list[dict], ranker: Ranker) -> None:
        self.catalog = deepcopy(catalog)
        self.ranker = ranker
        self.aliases: dict[str, dict] = {}
        for candidate in self.catalog:
            for name in [candidate["name"], *candidate.get("aliases", [])]:
                self.aliases.setdefault(_normalized(name), candidate)

    def _user_candidates(self, values: list[str]) -> list[dict]:
        if not 1 <= len(values) <= 10 or any(
            not isinstance(v, str) or not v.strip() for v in values
        ):
            raise ValueError("Provide between 1 and 10 non-empty candidates")
        result = []
        seen = set()
        for name in values:
            candidate = deepcopy(self.aliases.get(_normalized(name)))
            if candidate is None:
                key = "user-" + hashlib.sha256(_normalized(name).encode()).hexdigest()[:16]
                candidate = {
                    "id": key,
                    "name": name.strip(),
                    "domain": "user",
                    "family": "user",
                    "experience_group": key,
                    "aliases": [],
                    "tags": [],
                    "attributes": {},
                }
            if candidate["id"] not in seen:
                result.append(candidate)
                seen.add(candidate["id"])
        return result

    def _exclusions(self, message: str, state: dict) -> str | None:
        remaining = re.sub(r"(?:조건|제외).{0,4}(?:없애|해제|상관\s*없)", "", message)
        for alias, item in self.aliases.items():
            # Preserve whitespace-insensitive matching for catalog names, without consuming prose.
            pattern = r"(?<![\w가-힣])" + r"\s*".join(re.escape(ch) for ch in alias)
            pattern += r"(?:은|는|이|가|을|를|도)?\s*" + _REJECTION
            if re.search(pattern, remaining):
                state["excluded_ids"] = list(dict.fromkeys([*state["excluded_ids"], item["id"]]))
                remaining = re.sub(pattern, "", remaining)
        remaining = re.sub(
            r"매운\s*(?:음식|메뉴|것|거|건|걸)?(?:은|는|이|가|을|를|도)?\s*" + _REJECTION,
            "",
            remaining,
        )
        if not any(c.get("domain") == "user" for c in state.get("user_candidates", [])):
            for keywords, predicate in _CATEGORY_EXCLUSIONS:
                pattern = (
                    r"(?<![\w가-힣])(?:"
                    + keywords
                    + r")(?:\s*(?:있는\s*)?(?:요리|음식|메뉴|활동|것|거|건|걸))?"
                    + r"(?:은|는|이|가|을|를|도)?\s*"
                    + _REJECTION
                )
                if re.search(pattern, remaining):
                    matched_ids = [item["id"] for item in self.catalog if predicate(item)]
                    if matched_ids:
                        state["excluded_ids"] = list(
                            dict.fromkeys([*state["excluded_ids"], *matched_ids])
                        )
                    remaining = re.sub(pattern, "", remaining)
        remaining = re.sub(r"(?:그건|그거|밖|집)\s*(?:빼(?:고|줘)?|제외|말고)", "", remaining)
        if re.search(r"빼|제외|말고|알레르기|못\s*먹|안\s*먹|싫", remaining):
            state["constraints"]["unverified_exclusion"] = message
        if state["constraints"].get("unverified_exclusion"):
            return (
                "제외할 대상의 정보를 아직 확인할 수 없어요. "
                "다른 기준으로 고르려면 '제외 조건 해제'를 입력하거나 새 질문으로 시작해 주세요."
            )
        return None

    def _finish(
        self,
        status: str,
        reply: str,
        state: dict,
        recommendation: dict | None = None,
        **metadata: Any,
    ) -> dict:
        state["pending_candidates"] = status == "needs_candidates"
        return {
            "status": status,
            "reply": reply,
            "recommendation": recommendation,
            "state": state,
            "metadata": {
                **self.ranker.info(),
                "rules_version": "2026-11-28.1",
                "personalization": (
                    "explicit_feedback"
                    if state.get("preferences", {}).get("has_preferences")
                    else "cold_start"
                ),
                **metadata,
            },
        }

    def _ask(self, state: dict, reply: str, status: str, skip: bool) -> dict:
        count = state.get("clarification_count", 0)
        if skip or count >= 2:
            if state.get("constraints", {}).get("unverified_exclusion"):
                reply = (
                    "제외 조건에 맞는지 확인할 정보가 없어요. 다른 기준으로 고르려면 "
                    "'제외 조건 해제'를 입력하거나 새 질문으로 시작해 주세요."
                )
            elif state.get("constraints", {}).get("unverified_diet"):
                reply = (
                    "식이 조건에 맞는지 확인할 정보가 없어요. 다른 기준으로 고르려면 "
                    "'식이 조건 해제'를 입력하거나 새 질문으로 시작해 주세요."
                )
            else:
                reply = (
                    "후보를 입력하면 이어서 골라볼 수 있어요. "
                    "다른 고민은 새 질문으로 시작할 수 있어요."
                    if status == "needs_candidates"
                    else (
                        "아직 조건에 맞는지 확인하기 어려워요. "
                        "조건을 바꾸거나 확인된 후보를 입력해 주세요."
                    )
                )
        else:
            state["clarification_count"] = count + 1
        return self._finish(status, reply, state, allowed_actions=["message", "new_conversation"])

    def recommend(
        self,
        *,
        message: str,
        state: dict,
        action: str = "message",
        candidates: list[str] | None = None,
        skip_clarification: bool = False,
    ) -> dict:
        if action not in ("message", "another"):
            raise ValueError("Unknown recommendation action")
        current = deepcopy(state)
        current.setdefault("constraints", {})
        current.setdefault("shown_ids", [])
        current.setdefault("shown_groups", [])
        current.setdefault("shown_families", [])
        current.setdefault("clarification_count", 0)
        current.setdefault("excluded_ids", [])
        current.setdefault("turn", 0)
        text = message.strip()
        if not current.get("original_question") and text:
            current["original_question"] = text
        parsed = candidates if candidates is not None else _explicit_candidates(text)
        if parsed is None and current.get("pending_candidates"):
            parsed = _candidate_reply(text)
        detected = _domain(text)
        unsupported = re.search(r"선물|노트북|휴대폰|이직|주식|보험|자동차|옷|신발|구매", text)
        if parsed is None and current.get("domain") in ("food", "leisure"):
            if (detected and detected != current["domain"]) or unsupported:
                return self._finish(
                    "needs_clarification",
                    "다른 주제의 고민은 새 질문으로 시작해 주세요. 현재 대화의 조건은 유지했어요.",
                    current,
                    allowed_actions=["message", "new_conversation"],
                )
        if parsed is not None:
            current["user_candidates"] = self._user_candidates(parsed)
            current["domain"] = "user"
        elif not current.get("user_candidates"):
            detected = _domain(text)
            if detected:
                current["domain"] = detected
        before = json.dumps(current["constraints"], sort_keys=True)
        # Only an explicit reset clears unresolved constraints; follow-up requests retain them.
        if re.search(r"(?:조건|제외).{0,4}(?:없애|해제|상관\s*없)", text):
            current["constraints"].pop("unverified_expression", None)
            current["constraints"].pop("unverified_exclusion", None)
            current["constraints"].pop("unverified_location", None)
            current["constraints"].pop("unverified_duration", None)
            current["constraints"].pop("unverified_diet", None)
        elif current["constraints"].get("unverified_expression") and re.search(
            r"안\s*맵|맵지\s*않|매운.{0,4}(?:빼|원해)", text
        ):
            current["constraints"].pop("unverified_expression", None)
        conditions, uncertainty = _conditions(text, current["constraints"])
        current["constraints"] = conditions
        uncertainty = uncertainty or self._exclusions(text, current)
        if re.search(r"그건\s*(?:빼|제외)|그거\s*(?:빼|말고)", text) and current.get(
            "last_recommendation"
        ):
            current["excluded_ids"] = list(
                dict.fromkeys([*current["excluded_ids"], current["last_recommendation"]["id"]])
            )
        if before != json.dumps(conditions, sort_keys=True):
            # Changed conditions form a new context; old outcomes remain in the DB history.
            current["shown_ids"] = []
            current["shown_groups"] = []
        if uncertainty:
            return self._ask(current, uncertainty, "needs_clarification", skip_clarification)
        if current.get("user_candidates"):
            pool = current["user_candidates"]
        elif current.get("domain") in ("food", "leisure"):
            pool = [c for c in self.catalog if c["domain"] == current["domain"]]
            if current["domain"] == "food" and conditions.get("meal"):
                pool = [c for c in pool if conditions["meal"] in c.get("tags", [])]
        else:
            return self._ask(
                current,
                "고민 중인 후보를 알려주면 그중에서 골라볼게요.",
                "needs_candidates",
                skip_clarification,
            )
        eligible = []
        unknown = []
        for candidate in pool:
            if candidate["id"] in current["excluded_ids"]:
                continue
            match = _eligibility(candidate, conditions)
            if match is True:
                eligible.append(candidate)
            elif match is None:
                unknown.append(candidate)
        if not eligible and unknown:
            return self._ask(
                current,
                (
                    "후보가 조건에 맞는지 확인하기 어려워요. "
                    "조건에 맞는 후보나 바꿀 조건을 알려주세요."
                ),
                "needs_clarification",
                skip_clarification,
            )
        available = [
            c
            for c in eligible
            if c["id"] not in current["shown_ids"]
            and c["experience_group"] not in current["shown_groups"]
        ]
        if not available:
            reply = (
                (
                    "현재 조건에서 새로 제안할 후보를 모두 살펴봤어요. "
                    "이전 추천을 보거나 후보·조건을 바꿔 주세요."
                )
                if eligible
                else "현재 조건에 맞는 후보가 없어요. 조건을 바꾸거나 후보를 알려주세요."
            )
            return self._finish(
                "no_candidates",
                reply,
                current,
                allowed_actions=["message", "view_previous", "new_conversation"],
            )
        shortlist = self._shortlist(available, current, user=bool(current.get("user_candidates")))
        preferences = current.get("preferences", {})
        ranked = self.ranker.rank(
            current.get("original_question", text),
            shortlist,
            {"constraints": conditions, **preferences},
        )
        by_id = {c["id"]: c for c in shortlist}
        if not ranked or set(ranked) != set(by_id) or len(set(ranked)) != len(ranked):
            raise ModelUnavailable("Ranker returned an invalid candidate order")
        picked = deepcopy(by_id[ranked[0]])
        # A modest deterministic diversity adjustment among the top three Laya choices.
        # It changes neither the user's hard constraints nor the supplied candidate set.
        recent = current.get("recent_recommendations", [])[-20:]
        recent_ids = {c.get("id") for c in recent}
        recent_groups = {c.get("experience_group") for c in recent}
        recent_families = current["shown_families"][-2:] + [c.get("family") for c in recent[-2:]]
        preferred = min(
            ranked[:3],
            key=lambda key: (
                -preference_score(by_id[key], preferences),
                by_id[key]["id"] in recent_ids or by_id[key]["experience_group"] in recent_groups,
                by_id[key]["family"] in recent_families,
                ranked.index(key) * 0.1 - temperament_bonus(by_id[key], preferences),
            ),
        )
        picked = deepcopy(by_id[preferred])
        current["shown_ids"].append(picked["id"])
        current["shown_groups"].append(picked["experience_group"])
        current["shown_families"].append(picked["family"])
        current["last_recommendation"] = deepcopy(picked)
        supplied = bool(current.get("user_candidates"))
        reason = self._reason(conditions, supplied, picked, preferences)
        templates = _TEMPLATES_BY_TEMPERAMENT.get(
            preferences.get("temperament"), _TEMPLATES_BY_TEMPERAMENT["default"]
        )
        template_index = current["turn"] % len(templates)
        recent_templates = {c.get("template_id") for c in recent[-2:]}
        for _ in templates:
            if f"recommend-{template_index + 1}" not in recent_templates:
                break
            template_index = (template_index + 1) % len(templates)
        reply = templates[template_index].format(
            name=picked["name"],
            reason=reason,
            topic=_particle(picked["name"], "은", "는"),
            object=_particle(picked["name"], "을", "를"),
            subject=_particle(picked["name"], "이", "가"),
        )
        current["turn"] = template_index + 1
        picked["reason"] = reason
        return self._finish(
            "succeeded",
            reply,
            current,
            picked,
            candidate_count=len(eligible),
            compared_count=len(shortlist),
            template_id=f"recommend-{template_index + 1}",
            allowed_actions=["another", "message", "new_conversation"],
        )

    @staticmethod
    def _shortlist(available: list[dict], state: dict, *, user: bool) -> list[dict]:
        if user:
            return available
        families: dict[str, list[dict]] = defaultdict(list)
        for candidate in available:
            families[candidate["family"]].append(candidate)
        recent = state.get("recent_recommendations", [])[-20:]
        recent_ids = {c.get("id") for c in recent}
        recent_groups = {c.get("experience_group") for c in recent}
        recent_families = state["shown_families"][-2:] + [c.get("family") for c in recent[-2:]]
        for values in families.values():
            values.sort(
                key=lambda c: (
                    -preference_score(c, state.get("preferences", {})),
                    c["id"] in recent_ids,
                    c["experience_group"] in recent_groups,
                )
            )
        keys = sorted(families, key=lambda key: (key in recent_families, key))
        result = []
        while len(result) < 12 and any(families.values()):
            for key in keys:
                if families[key]:
                    result.append(families[key].pop(0))
                    if len(result) == 12:
                        break
        return result

    @staticmethod
    def _reason(
        conditions: dict,
        supplied: bool,
        picked: dict | None = None,
        preferences: dict | None = None,
    ) -> str:
        facts = []
        if conditions.get("spicy") is False:
            facts.append("맵지 않은 후보")
        if conditions.get("spicy") is True:
            facts.append("매운 후보")
        if conditions.get("home") is True:
            facts.append("집에서 할 수 있는 후보")
        elif conditions.get("indoor") is True:
            facts.append("실내에서 할 수 있는 후보")
        if conditions.get("indoor") is False:
            facts.append("야외에서 할 수 있는 후보")
        if conditions.get("effort") == "low":
            facts.append("수고가 적은 후보")
        if "duration_max" in conditions:
            facts.append(f"예상 시간이 {conditions['duration_max']}분 이내인 후보")
        if "cost_max" in conditions:
            facts.append("대략적인 비용이 적은 후보")

        exp = (
            explain_personalization(picked, preferences)
            if picked is not None and preferences
            else None
        )
        temperament_phrases = {
            "calm": "편안한 선택으로 골라봤어요.",
            "curious": "색다른 선택으로 골라봤어요.",
            "practical": "부담 적은 선택으로 골라봤어요.",
        }
        temp_key = exp["temperament"] if exp else None
        temp_msg = (
            f"{TEMPERAMENT_LABELS[temp_key]}의 고르미가 {temperament_phrases[temp_key]}"
            if temp_key in TEMPERAMENT_LABELS and temp_key in temperament_phrases
            else None
        )

        if facts:
            base = "말씀한 조건에 맞춰 " + ", ".join(facts) + "에서 골랐"
            if exp and (exp["matched_tags"] or exp["matched_name"]):
                if exp["matched_tags"]:
                    return (
                        base
                        + f"고, 평소 좋아하신 '{exp['matched_tags'][0]}' 취향도 함께 반영했어요."
                    )
                return base + "고, 평소 자주 고르신 취향도 함께 반영했어요."
            if exp and exp["temperament_matched"] and not supplied and temp_msg:
                return base + "어요. " + temp_msg
            return base + "어요."

        if exp and (exp["matched_tags"] or exp["matched_name"]):
            prefix = "알려주신 후보 안에서 " if supplied else ""
            if exp["matched_tags"]:
                return (
                    prefix
                    + f"평소 좋아하신 '{exp['matched_tags'][0]}' 취향을 함께 반영해 골랐어요."
                )
            return prefix + "평소 자주 고르신 취향을 함께 반영해 골랐어요."

        if exp and exp["temperament_matched"] and not supplied and temp_msg:
            return temp_msg

        if supplied:
            return "알려주신 후보 안에서 골랐어요."
        return "현재 질문에 맞는 준비된 후보들 중에서 골랐어요."
