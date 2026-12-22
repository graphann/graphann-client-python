"""A repr never shows a secret; the attribute and the JSON body keep it."""

from __future__ import annotations

from typing import Any

import pytest

from graphann import models as M

SECRET = "ak_secret_0123456789"


@pytest.mark.parametrize(
    ("model", "field"),
    [
        (M.ApiKey(id="key_1", plaintext=SECRET), "plaintext"),
        (M.LLMSettings(api_key=SECRET), "api_key"),
        (
            M.HotModelSwitchRequest(
                embedding_backend="openai", model="m", dimension=8, api_key=SECRET
            ),
            "api_key",
        ),
    ],
)
def test_repr_hides_the_secret(model: Any, field: str) -> None:
    assert SECRET not in repr(model) + str(model) + repr([model])
    assert getattr(model, field) == SECRET
    assert model.model_dump()[field] == SECRET
