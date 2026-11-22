"""Prompts live in YAML files next to the stage that uses them (e.g. intake/prompts/interviewer.yaml).

    P = load_prompts(Path(__file__).parent / "prompts" / "interviewer.yaml")
    P.render("system", occasion="Birthday", ...)

Each top-level key is a template using $name placeholders (string.Template, so JSON braces need no escaping).
render() fails loudly on a missing placeholder, so a prompt can't silently go out half-filled.
"""

from pathlib import Path
from string import Template

import yaml


class Prompts:
    def __init__(self, path: Path):
        data = yaml.safe_load(path.read_text())
        if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
            raise ValueError(f"{path}: expected a mapping of name -> template string")
        self.path = path
        self._templates = {name: Template(text) for name, text in data.items()}

    def render(self, name: str, **values) -> str:
        try:
            return self._templates[name].substitute(**values).strip()
        except KeyError as e:
            raise KeyError(f"{self.path.name}: missing prompt or placeholder {e}") from None


def load_prompts(path: Path) -> Prompts:
    return Prompts(path)
