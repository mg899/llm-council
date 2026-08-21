"""Unit tests for council ranking parsing and aggregation logic."""

import json

from backend.council import (
    calculate_aggregate_rankings,
    parse_ranking_from_text,
    parse_structured_ranking,
)


def test_parse_well_formatted_ranking():
    text = """Response A is detailed but verbose. Response B is concise.

FINAL RANKING:
1. Response C
2. Response A
3. Response B"""
    assert parse_ranking_from_text(text) == ["Response C", "Response A", "Response B"]


def test_parse_ranking_with_bold_labels():
    # Models sometimes wrap labels in markdown bold despite instructions
    text = """Evaluations here.

FINAL RANKING:
1. **Response B**
2. **Response A**"""
    assert parse_ranking_from_text(text) == ["Response B", "Response A"]


def test_parse_ranking_without_header_falls_back():
    text = "I think Response B is best, then Response A, then Response C."
    assert parse_ranking_from_text(text) == ["Response B", "Response A", "Response C"]


def test_parse_ranking_empty_text():
    assert parse_ranking_from_text("") == []


def test_calculate_aggregate_rankings():
    label_to_model = {
        "Response A": "vendor/model-a",
        "Response B": "vendor/model-b",
    }
    stage2 = [
        {"model": "vendor/model-a", "ranking": "FINAL RANKING:\n1. Response A\n2. Response B"},
        {"model": "vendor/model-b", "ranking": "FINAL RANKING:\n1. Response B\n2. Response A"},
        {"model": "vendor/model-c", "ranking": "FINAL RANKING:\n1. Response A\n2. Response B"},
    ]
    agg = calculate_aggregate_rankings(stage2, label_to_model)
    assert agg[0] == {"model": "vendor/model-a", "average_rank": 1.33, "rankings_count": 3}
    assert agg[1] == {"model": "vendor/model-b", "average_rank": 1.67, "rankings_count": 3}


def test_aggregate_ignores_labels_not_in_mapping():
    label_to_model = {"Response A": "vendor/model-a"}
    stage2 = [{"model": "m", "ranking": "FINAL RANKING:\n1. Response Z\n2. Response A"}]
    agg = calculate_aggregate_rankings(stage2, label_to_model)
    assert len(agg) == 1
    assert agg[0]["model"] == "vendor/model-a"
    assert agg[0]["average_rank"] == 2.0


def test_parse_numbered_ranking_with_bold_labels():
    text = "eval\n\nFINAL RANKING:\n1. **Response B**\n2. **Response A**"
    assert parse_ranking_from_text(text) == ["Response B", "Response A"]


def test_parse_ranking_dedupes_repeated_labels():
    text = "FINAL RANKING:\n1. Response A\n2. Response B\n3. Response A"
    assert parse_ranking_from_text(text) == ["Response A", "Response B"]


def test_parse_structured_ranking():
    content = json.dumps({
        "evaluation": "Response A is thorough. Response B is terse.",
        "ranking": ["Response B", "Response A"],
    })
    evaluation, ranking = parse_structured_ranking(content)
    assert evaluation == "Response A is thorough. Response B is terse."
    assert ranking == ["Response B", "Response A"]


def test_parse_structured_ranking_accepts_bare_letters():
    content = json.dumps({"evaluation": "text", "ranking": ["C", "a", "B"]})
    _, ranking = parse_structured_ranking(content)
    assert ranking == ["Response C", "Response A", "Response B"]


def test_parse_structured_ranking_dedupes_and_drops_junk():
    content = json.dumps({
        "evaluation": "text",
        "ranking": ["Response A", "Response A", "not a label", "Response B"],
    })
    _, ranking = parse_structured_ranking(content)
    assert ranking == ["Response A", "Response B"]


def test_parse_structured_ranking_returns_none_for_prose():
    # Plain text must fall through to the regex parser
    assert parse_structured_ranking("FINAL RANKING:\n1. Response A") is None
    assert parse_structured_ranking("") is None


def test_parse_structured_ranking_returns_none_for_wrong_shape():
    assert parse_structured_ranking(json.dumps({"evaluation": "x"})) is None
    assert parse_structured_ranking(json.dumps({"ranking": "not a list"})) is None
    assert parse_structured_ranking('{"ranking": [], "evaluation": "x"}') is None
    assert parse_structured_ranking('{"broken json') is None


def test_aggregate_prefers_parsed_ranking_over_display_text():
    # Structured mode: display text is prose with no labels in ranked order
    label_to_model = {"Response A": "vendor/a", "Response B": "vendor/b"}
    stage2 = [{
        "model": "vendor/a",
        "ranking": "Both answers were solid, with one clearly ahead.",
        "parsed_ranking": ["Response B", "Response A"],
    }]
    agg = calculate_aggregate_rankings(stage2, label_to_model)
    assert [entry["model"] for entry in agg] == ["vendor/b", "vendor/a"]


def test_stage2_only_polls_models_that_answered_stage1(monkeypatch):
    """A model that failed Stage 1 must not be re-queried for rankings."""
    import asyncio

    from backend import council

    polled = {}

    async def fake_parallel(models, messages, response_format=None):
        polled['models'] = list(models)
        return {
            model: {"content": '{"evaluation": "e", "ranking": ["Response A"]}'}
            for model in models
        }

    monkeypatch.setattr(council, "query_models_parallel", fake_parallel)

    # Stage 1 produced two answers; the wider COUNCIL_MODELS list has more
    stage1 = [
        {"model": "vendor/alive-1", "response": "a"},
        {"model": "vendor/alive-2", "response": "b"},
    ]
    results, label_to_model = asyncio.run(council.stage2_collect_rankings("q", stage1))

    assert polled['models'] == ["vendor/alive-1", "vendor/alive-2"]
    assert [r["model"] for r in results] == ["vendor/alive-1", "vendor/alive-2"]
    assert label_to_model == {
        "Response A": "vendor/alive-1",
        "Response B": "vendor/alive-2",
    }
