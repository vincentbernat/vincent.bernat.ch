r"""Render LaTeX formulas with KaTeX.

A formula is written between $` and `$, like $`\sqrt{2}`$. This syntax is from
GitLab. A code block with the "math" language is a formula on its own line.

Temml, which outputs MathML, was tried and dropped. MathML rendering is still
bad in Safari and Chromium, and fonts were broken in Ungoogled Chromium from
Flatpak.

"""

import functools
import json
import re
from typing import Any
from xml.etree.ElementTree import Element

import markdown
from markdown.extensions import codehilite

from .. import deps
from ..tools import ProcessHelper

# Read one formula per line as a JSON array with the formula and the display
# mode, write one answer per line as JSON
RENDERER = """
const katex = require("katex");
const lines = require("readline").createInterface({ input: process.stdin });
lines.on("line", (line) => {
  let answer;
  try {
    const [formula, displayMode] = JSON.parse(line);
    answer = { html: katex.renderToString(formula, { displayMode }) };
  } catch (e) {
    answer = { error: e.message };
  }
  process.stdout.write(JSON.stringify(answer) + "\\n");
});
"""

renderer = ProcessHelper("node", "-e", RENDERER)


def render(formula: str, display: bool = False) -> str:
    """Turn one LaTeX formula into HTML."""
    deps.tool("node")
    with renderer:
        renderer.send(json.dumps([formula, display]) + "\n")
        answer = json.loads(renderer.readline())
    if "error" in answer:
        raise RuntimeError(f"cannot render {formula!r}: {answer['error']}")
    return answer["html"]


class KaTeXPattern(markdown.inlinepatterns.InlineProcessor):
    def __init__(self, md: Any) -> None:
        super().__init__(r"(?<!\\)\$`(.+?)`\$", md)

    def handleMatch(  # type: ignore[override]
        self, m: re.Match[str], data: str
    ) -> tuple[Element | str | None, int | None, int | None]:
        formula = f"<x-latex>{render(m.group(1))}</x-latex>"
        return self.md.htmlStash.store(formula), m.start(0), m.end(0)


@functools.cache
def patch() -> None:
    """Render code blocks with the "math" language as formulas."""
    previous = codehilite.CodeHilite.hilite

    def hilite(self: codehilite.CodeHilite, shebang: bool = True) -> str:
        self.src = self.src.strip("\n")
        if self.lang is None and shebang:
            self._parseHeader()  # type: ignore[attr-defined]
        if self.lang == "math":
            formula = render(self.src, display=True)
            return f'<div class="lf-math"><x-latex>{formula}</x-latex></div>'
        return previous(self, shebang=False)

    codehilite.CodeHilite.hilite = hilite  # type: ignore[method-assign]


class KaTeXExtension(markdown.Extension):
    def extendMarkdown(self, md: Any) -> None:
        patch()
        # Needs to come before backtick and escape matching: a formula is not
        # code and \ is pretty important in LaTeX
        md.inlinePatterns.register(KaTeXPattern(md), "katex", 195)


def makeExtension(**kwargs: Any) -> KaTeXExtension:
    return KaTeXExtension(**kwargs)
