"""LaTeX source of formulas."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .dom import remove, select, set_flag

if TYPE_CHECKING:
    import lxml.etree


def fix(root: lxml.etree._Element) -> None:
    """Move the LaTeX source of each formula from the MathML annotation to
    a hidden span at the start of x-latex. It is displayed when copying."""
    for annotation in select(root, "x-latex annotation"):
        formula = next(annotation.iterancestors("x-latex"))
        source = formula.makeelement("span", {"class": "lf-tex"})
        set_flag(source, "hidden")
        mark = "$$" if select(formula, ".katex-display") else "$"
        source.text = f"{mark}{annotation.text}{mark}"
        formula.insert(0, source)
        remove(annotation)
