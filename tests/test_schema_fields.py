"""Field-level coverage: every property of a mirrored response schema has a model field.

``test_spec_coverage`` checks operations only. A schema property that the
hand-written models leave out is dropped without an error, so a server field
that the SDK never exposes passes CI. Each entry of ``MIRRORED`` pairs a spec
schema with the model that mirrors it. ``KNOWN_GAPS`` lists the properties that
are left out on purpose, each with its reason.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel

from graphann import models as M

PYTHON_DIR = Path(__file__).resolve().parent.parent
_spec_path = PYTHON_DIR / "api" / "openapi" / "spec.yaml"
if not _spec_path.is_file():
    _spec_path = PYTHON_DIR.parent / "api" / "openapi" / "spec.yaml"

SCHEMAS = yaml.safe_load(_spec_path.read_text())["components"]["schemas"]

MIRRORED: dict[str, type[BaseModel]] = {
    "IndexInfo": M.Index,
    "Job": M.Job,
    "JobListResponse": M.JobList,
    "ClusterIndexCounts": M.ClusterIndexCounts,
    "ClusterJobs": M.ClusterJobList,
}

KNOWN_GAPS: dict[str, dict[str, str]] = {}


def _properties(schema: dict) -> set[str]:
    names = set(schema.get("properties", {}))
    for part in schema.get("allOf", []):
        names |= _properties(part)
    return names


@pytest.mark.parametrize("schema", sorted(MIRRORED))
def test_every_spec_property_has_a_model_field(schema: str) -> None:
    model = MIRRORED[schema]
    missing = _properties(SCHEMAS[schema]) - set(model.model_fields)
    missing -= set(KNOWN_GAPS.get(schema, {}))
    assert not missing, (
        f"{model.__name__} has no field for {schema} properties {sorted(missing)}: "
        "add the field, or list it in KNOWN_GAPS with a reason"
    )
