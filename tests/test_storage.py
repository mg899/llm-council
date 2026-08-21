"""Unit tests for JSON conversation storage."""

import pytest

from backend import storage


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    """Point storage at a temp directory for every test."""
    monkeypatch.setattr(storage, "DATA_DIR", str(tmp_path))
    return tmp_path


def test_create_and_get_roundtrip():
    conv = storage.create_conversation("abc")
    assert conv["title"] == "New Conversation"
    assert storage.get_conversation("abc") == conv


def test_get_missing_conversation_returns_none():
    assert storage.get_conversation("missing") is None


def test_messages_and_metadata_persisted():
    storage.create_conversation("abc")
    storage.add_user_message("abc", "hello")
    storage.add_assistant_message(
        "abc",
        stage1=[{"model": "m1", "response": "r1"}],
        stage2=[{"model": "m1", "ranking": "text", "parsed_ranking": []}],
        stage3={"model": "m1", "response": "final"},
        metadata={"label_to_model": {"Response A": "m1"}, "aggregate_rankings": []},
    )
    loaded = storage.get_conversation("abc")
    assert len(loaded["messages"]) == 2
    assistant = loaded["messages"][1]
    assert assistant["stage3"]["response"] == "final"
    assert assistant["metadata"]["label_to_model"] == {"Response A": "m1"}


def test_update_title():
    storage.create_conversation("abc")
    storage.update_conversation_title("abc", "My Title")
    assert storage.get_conversation("abc")["title"] == "My Title"


def test_list_conversations_skips_corrupt_files(data_dir):
    storage.create_conversation("good")
    (data_dir / "bad.json").write_text("{not json")
    convs = storage.list_conversations()
    assert [c["id"] for c in convs] == ["good"]


def test_save_leaves_no_tmp_files(data_dir):
    storage.create_conversation("abc")
    assert sorted(p.name for p in data_dir.iterdir()) == ["abc.json"]
