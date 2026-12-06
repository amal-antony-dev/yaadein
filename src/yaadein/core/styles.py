"""The gift's looks (theme.style). The player draws them (player/src/runtime/styles.ts: materials, outlines, light, a
texture over the picture); this side names them, tells the Director what each looks like, and says which components
can be used in each. A test keeps both lists the same.

A component lists the styles it was made for (component.json "styles"; empty = any). The two later styles build on an
earlier one's materials (`family`): a component made for "pastel" works in "watercolour", one made for "toon" in
"paper_cut". Component versions are immutable, so a new style never needs new versions.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    family: str
    looks: str            # for the Director: what it looks like and what it suits
    fonts: tuple[str, ...]   # theme fonts that sit well with it, best first


STYLES: dict[str, Style] = {
    "low_poly": Style("low_poly", "clean faceted shapes, crisp light; calm and modern, suits journeys and places",
                      ("sans_clean", "serif_soft", "rounded")),
    "toon": Style("toon", "cartoon shading in bold steps with ink outlines; playful, bright, suits fun and friendship",
                  ("rounded", "handwritten", "sans_clean")),
    "pastel": Style("pastel", "soft pale colours, gentle light and a light haze; dreamy, tender, suits love and calm",
                    ("serif_soft", "handwritten", "rounded")),
    "watercolour": Style("pastel", "a painted look: washed colours with pigment pooling on paper, soft lines; "
                         "nostalgic and gentle, suits old memories and family; works best with a light or warm palette",
                         ("handwritten", "serif_soft")),
    "paper_cut": Style("toon", "layered paper craft: flat card in two tones with cut edges and a paper grain; "
                       "handmade and warm, suits birthdays, childhood and stories",
                       ("rounded", "handwritten", "sans_clean")),
}
NAMES = tuple(STYLES)


def family(style: str) -> str:
    return STYLES[style].family if style in STYLES else style


def supports(component_styles: list[str], style: str) -> bool:
    """Whether a component made for `component_styles` can be drawn in `style` (empty = any style)."""
    return not component_styles or style in component_styles or family(style) in component_styles


def menu() -> str:
    """The looks, one per line, for prompts (placed after 4 spaces of indentation: later lines carry their own)."""
    return "\n    ".join(f"{name}: {s.looks} (fonts: {', '.join(s.fonts)})" for name, s in STYLES.items())
