"""SearchFilter.omit_metadata serialisation."""

from __future__ import annotations

from graphann import models as M


def test_omit_metadata_serialises_when_set() -> None:
    wire = M.SearchFilter(omit_metadata=True).model_dump(exclude_none=True)
    assert wire["omit_metadata"] is True


def test_omit_metadata_absent_by_default() -> None:
    wire = M.SearchFilter().model_dump(exclude_none=True)
    assert "omit_metadata" not in wire
