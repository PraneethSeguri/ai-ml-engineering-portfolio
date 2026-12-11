import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data"))

from loader import (  # noqa: E402
    Document,
    DocumentValidationError,
    load_builtin_corpus,
    load_from_directory,
    load_from_records,
)


def test_document_rejects_empty_doc_id():
    with pytest.raises(DocumentValidationError):
        Document(doc_id="", title="t", source="s", text="hello")


def test_document_rejects_empty_text():
    with pytest.raises(DocumentValidationError):
        Document(doc_id="d1", title="t", source="s", text="   \n\n  ")


def test_load_from_records_basic_shape():
    records = [
        {"doc_id": "a", "title": "A", "source": "test", "text": "hello world"},
        {"doc_id": "b", "title": "B", "source": "test", "text": "goodbye world"},
    ]
    docs = load_from_records(records)
    assert len(docs) == 2
    assert docs[0].doc_id == "a"
    assert docs[0].text == "hello world"
    assert docs[1].doc_id == "b"


def test_load_from_records_rejects_missing_field():
    records = [{"doc_id": "a", "title": "A", "text": "no source field"}]
    with pytest.raises(DocumentValidationError, match="missing required field"):
        load_from_records(records)


def test_load_from_records_rejects_duplicate_doc_id():
    records = [
        {"doc_id": "dup", "title": "A", "source": "test", "text": "first"},
        {"doc_id": "dup", "title": "B", "source": "test", "text": "second"},
    ]
    with pytest.raises(DocumentValidationError, match="duplicate doc_id"):
        load_from_records(records)


def test_load_from_records_rejects_all_whitespace_text():
    records = [{"doc_id": "a", "title": "A", "source": "test", "text": "   \n\t  "}]
    with pytest.raises(DocumentValidationError):
        load_from_records(records)


def test_normalization_strips_trailing_whitespace_and_crlf():
    records = [
        {
            "doc_id": "a",
            "title": "A",
            "source": "test",
            "text": "line one   \r\nline two\r\n\r\nline three   ",
        }
    ]
    docs = load_from_records(records)
    assert "\r" not in docs[0].text
    # trailing whitespace on each line should be gone
    assert "line one\n" in docs[0].text + "\n"
    assert not docs[0].text.endswith(" ")


def test_metadata_preserves_char_counts():
    records = [{"doc_id": "a", "title": "A", "source": "test", "text": "hello"}]
    docs = load_from_records(records)
    assert docs[0].metadata["char_count"] == len(docs[0].text)
    assert docs[0].metadata["original_char_count"] == len("hello")


def test_load_from_directory_reads_txt_files_sorted(tmp_path):
    (tmp_path / "b.txt").write_text("second file content", encoding="utf-8")
    (tmp_path / "a.txt").write_text("first file content", encoding="utf-8")
    (tmp_path / "ignore.md").write_text("should not be loaded", encoding="utf-8")

    docs = load_from_directory(str(tmp_path))
    assert len(docs) == 2
    # sorted by filename: a.txt before b.txt
    assert docs[0].doc_id == "a"
    assert docs[1].doc_id == "b"
    assert all(d.source == "local-file" for d in docs)


def test_load_from_directory_missing_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_from_directory(str(tmp_path / "does-not-exist"))


def test_load_builtin_corpus_returns_nonempty_unique_docs():
    docs = load_builtin_corpus()
    assert len(docs) >= 5
    doc_ids = [d.doc_id for d in docs]
    assert len(doc_ids) == len(set(doc_ids)), "doc_ids must be unique"
    assert all(len(d.text) > 0 for d in docs)
    assert all(d.title for d in docs)


def test_load_builtin_corpus_is_deterministic():
    docs1 = load_builtin_corpus()
    docs2 = load_builtin_corpus()
    assert [d.doc_id for d in docs1] == [d.doc_id for d in docs2]
    assert [d.text for d in docs1] == [d.text for d in docs2]
