"""Unit tests for council ranking parsing and aggregation logic."""

from backend.council import calculate_aggregate_rankings, parse_ranking_from_text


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
