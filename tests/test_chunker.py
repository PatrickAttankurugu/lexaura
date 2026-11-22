"""Tests for the structure-aware chunker (pure Python, no models)."""

from backend.ingestion.chunker import (
    Page,
    chunk_pages,
    find_headings,
    pack_units,
    split_units,
)

META = {"source_title": "Test Act", "country": "Nigeria"}


def test_split_units_respects_limit_and_offsets():
    text = "First paragraph here.\n\n" + "A long sentence about reporting. " * 40
    units = split_units(text, limit=200)
    assert all(end - start <= 200 for start, end in units)
    # Offsets index the original text exactly.
    assert text[units[0][0] : units[0][1]] == "First paragraph here."


def test_split_units_hard_splits_text_without_sentence_breaks():
    text = "word " * 300
    units = split_units(text.strip(), limit=120)
    assert len(units) > 5
    assert all(end - start <= 120 for start, end in units)


def test_pack_units_overlaps_consecutive_chunks():
    units = [(i * 100, i * 100 + 90) for i in range(10)]
    chunks = pack_units(units, chunk_size=300, chunk_overlap=100)
    assert len(chunks) > 1
    for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:]):
        assert next_start < prev_end, "consecutive chunks should share a unit"
    assert all(end - start <= 300 for start, end in chunks)


def test_pack_units_without_overlap_does_not_repeat():
    units = [(i * 100, i * 100 + 90) for i in range(6)]
    chunks = pack_units(units, chunk_size=200, chunk_overlap=0)
    for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:]):
        assert next_start >= prev_end


def test_find_headings_detects_structure_not_prose():
    text = (
        "PART I: GENERAL\n"
        "Section 12 of the Act continues to apply to banks.\n"
        "Regulation 5 - Reporting obligations\n"
        "Recommendation 10\n"
    )
    labels = [label for _, label in find_headings(text)]
    assert "PART I: GENERAL" in labels
    assert "Regulation 5 - Reporting obligations" in labels
    assert "Recommendation 10" in labels
    # A sentence that merely starts with "Section 12 of ..." is not a heading.
    assert not any(label.startswith("Section 12") for label in labels)


def test_chunks_carry_page_numbers():
    pages = [
        Page(number=1, text="Section 1: Scope\n" + "Banks shall verify identity. " * 30),
        Page(number=2, text="Section 2: Records\n" + "Records shall be kept for five years. " * 30),
    ]
    chunks = chunk_pages(pages, META, chunk_size=400, chunk_overlap=50)
    pages_seen = [c["metadata"]["page"] for c in chunks]
    assert pages_seen[0] == 1
    assert pages_seen[-1] == 2
    assert pages_seen == sorted(pages_seen)


def test_chunks_carry_nearest_section_heading():
    pages = [
        Page(number=1, text="Section 1: Scope\n\n" + "Banks shall verify identity. " * 40
             + "\n\nSection 2: Records\n\n" + "Records shall be kept for five years. " * 40),
    ]
    chunks = chunk_pages(pages, META, chunk_size=400, chunk_overlap=0)
    assert chunks[0]["metadata"]["section"] == "Section 1: Scope"
    assert chunks[-1]["metadata"]["section"] == "Section 2: Records"


def test_unpaged_text_has_no_page():
    chunks = chunk_pages([Page(number=None, text="Some OCR text about customer due diligence rules.")], META)
    assert len(chunks) == 1
    assert chunks[0]["metadata"]["page"] is None
    assert chunks[0]["metadata"]["total_chunks"] == 1


def test_empty_pages_are_skipped():
    assert chunk_pages([Page(number=1, text="   \n\n ")], META) == []


def test_chunk_indexes_are_contiguous():
    chunks = chunk_pages([Page(number=1, text="A rule applies here. " * 200)], META, chunk_size=300, chunk_overlap=60)
    assert [c["metadata"]["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert all(c["metadata"]["total_chunks"] == len(chunks) for c in chunks)
