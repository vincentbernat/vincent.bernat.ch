/* Remove soft hyphens, zero-width and no-break spaces from copied text */

luffy.do(() => {
  document.addEventListener("copy", (event) => {
    const selection = document.getSelection();
    const raw = selection.toString();
    // Move the LaTeX source of each formula next to the formula. The class
    // hides the formula.
    const sources = document.querySelectorAll(".katex annotation");
    sources.forEach((tex) => tex.closest(".katex").prepend(tex.firstChild));
    document.documentElement.classList.add("lf-copying");
    const text = selection
      .toString()
      // SOFT HYPHEN, ZERO WIDTH SPACE
      .replace(/[\u00ad\u200b]/g, "")
      // NO-BREAK SPACE, NARROW NO-BREAK SPACE
      .replace(/[\u00a0\u202f]/g, " ");
    document.documentElement.classList.remove("lf-copying");
    sources.forEach((tex) => tex.append(tex.closest(".katex").firstChild));
    if (text === raw) return;
    const div = document.createElement("div");
    for (let i = 0; i < selection.rangeCount; i++)
      div.appendChild(selection.getRangeAt(i).cloneContents());
    event.clipboardData.setData("text/plain", text);
    event.clipboardData.setData("text/html", div.innerHTML);
    event.preventDefault();
  });
});
