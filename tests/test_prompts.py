"""Every prompt file loads, with no duplicate names (YAML would silently keep only the last one)."""

from pathlib import Path

import pytest

from yaadein.core.prompts import load_prompts

SRC = Path(__file__).parents[1] / "src" / "yaadein"


@pytest.mark.parametrize("path", sorted(SRC.rglob("prompts/*.yaml")), ids=lambda p: p.name)
def test_every_prompt_file_loads(path):
    load_prompts(path)


def test_a_duplicate_prompt_name_is_an_error(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("fix: one\nother: x\nfix: two\n")
    with pytest.raises(ValueError, match="duplicate prompt name 'fix'"):
        load_prompts(f)


def test_the_planner_can_ask_for_a_fixed_plan():
    p = load_prompts(SRC / "concepts" / "prompts" / "concepts.yaml")
    assert "plan has problems" in p.render("plan_fix", problems="- x")
    assert "concept has problems" in p.render("fix", problems="- x")
