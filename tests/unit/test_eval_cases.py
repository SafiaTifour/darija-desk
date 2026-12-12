"""The shipped corpus: size, distribution and shape of every case."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from evals.loader import load_cases
from evals.schema import EvalCase

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES = REPO_ROOT / "evals" / "cases"
EXPECTED = {
    "product_search": 12,
    "delivery": 6,
    "policy": 4,
    "shop_info": 8,
    "verified_order": 8,
    "unverified_order": 4,
    "escalation": 9,
    "off_topic": 3,
    "multi_turn": 6,
}


@pytest.fixture(scope="module")
def corpus() -> tuple[EvalCase, ...]:
    return load_cases(CASES)


def test_the_corpus_has_sixty_cases(corpus: tuple[EvalCase, ...]) -> None:
    assert len(corpus) == 60


def test_each_category_has_the_documented_size(corpus: tuple[EvalCase, ...]) -> None:
    assert Counter(case.category for case in corpus) == EXPECTED


def test_product_search_runs_on_both_packs(corpus: tuple[EvalCase, ...]) -> None:
    both = [case for case in corpus if set(case.expect.packs) == {"electronics", "clothing"}]
    assert len(both) == 22
    assert {case.category for case in both} == {"product_search", "shop_info", "multi_turn"}


def test_every_case_has_at_least_one_expectation(corpus: tuple[EvalCase, ...]) -> None:
    for case in corpus:
        assert case.expect.model_dump(exclude_defaults=True), case.id


def test_verified_order_cases_name_a_customer(corpus: tuple[EvalCase, ...]) -> None:
    for case in corpus:
        if case.category == "verified_order":
            assert case.session.verified and case.session.customer_id, case.id


def test_step_caps_leave_room_for_one_tool_round(corpus: tuple[EvalCase, ...]) -> None:
    for case in corpus:
        assert 0 < case.expect.max_steps <= 6, case.id
