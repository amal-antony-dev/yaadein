"""The model table: every role has models, the per-role settings are the defaults, MODELS overrides a role."""

import pytest

from yaadein.core import models
from yaadein.core.config import settings


def test_every_role_has_a_model():
    assert all(models.for_role(r) for r in models.ROLES)


def test_the_per_role_settings_are_the_defaults(monkeypatch):
    monkeypatch.setattr(settings(), "matcher_model", "groq/some-model")
    assert models.first("matcher") == "groq/some-model"
    monkeypatch.setattr(settings(), "director_extra_models", [])
    assert models.for_role("director") == [settings().director_model, settings().director_fallback_model]


def test_models_overrides_a_role(monkeypatch):
    monkeypatch.setattr(settings(), "models", {"author": ["paid/coder", "paid/coder"]})
    assert models.for_role("author") == ["paid/coder"] and models.first("matcher") == settings().matcher_model


def test_an_unknown_role_is_an_error():
    with pytest.raises(KeyError, match="no model role"):
        models.for_role("painter")
