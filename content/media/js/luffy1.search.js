luffy.do(() => {
  const form = document.getElementById("lf-search-form");
  const input = document.getElementById("lf-search-input");
  const results = document.getElementById("lf-search-results");
  const more = document.getElementById("lf-search-more");
  const next = more.querySelector("a");

  // Load the next page of results when reaching the end of the current one.
  // On error, the link to the next page still works.
  async function loadMore() {
    const response = await fetch(next.href);
    if (!response.ok) throw new Error(`Search failed: ${response.status}`);
    const page = new DOMParser().parseFromString(
      await response.text(),
      "text/html",
    );
    more.before(...page.querySelectorAll(".lf-search-result"));
    const following = page.getElementById("lf-search-more");
    more.hidden = following.hidden;
    next.href = following.querySelector("a").getAttribute("href");
    if (!more.hidden) observer.observe(more);
  }
  const observer =
    window.IntersectionObserver &&
    new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      observer.disconnect();
      loadMore().catch((e) => console.error(e));
    });
  if (!more.hidden) observer?.observe(more);

  // Scroll to show as many elements as possible, in priority order.
  function scrollToShow(elements) {
    const els = elements.filter(Boolean);
    if (els.length === 0) return;
    let top, bottom;
    for (const el of els) {
      const rect = el.getBoundingClientRect();
      const absTop = window.scrollY + rect.top;
      const absBottom = window.scrollY + rect.bottom;
      if (top === undefined) {
        top = absTop;
        bottom = absBottom;
        continue;
      }
      const newTop = Math.min(top, absTop);
      const newBottom = Math.max(bottom, absBottom);
      if (newBottom - newTop > window.innerHeight) break;
      top = newTop;
      bottom = newBottom;
    }
    const viewTop = window.scrollY;
    const viewBottom = viewTop + window.innerHeight;
    if (top >= viewTop && bottom <= viewBottom) return;
    if (top < viewTop) {
      window.scrollTo(0, top);
    } else {
      window.scrollTo(0, bottom - window.innerHeight);
    }
  }

  input.addEventListener("focus", () => {
    window.scrollTo(0, 0);
  });

  // Navigate results with arrow keys
  document.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    const links = [...results.querySelectorAll(".lf-search-result a")];
    const active = document.activeElement;
    const idx = links.indexOf(active);
    const resultEl = (i) =>
      i < 0
        ? form
        : links[i]?.closest(".lf-search-result") || (more.hidden ? null : more);
    if (links.length === 0) return;

    if (e.key === "ArrowDown") {
      // Going down.
      let newIdx;
      if (active === input) {
        newIdx = 0;
      } else if (idx >= 0 && idx < links.length - 1) {
        newIdx = idx + 1;
      } else {
        return;
      }
      links[newIdx].focus();
      // Priority: current element, next one, previous one, the second next one.
      scrollToShow([
        resultEl(newIdx),
        resultEl(newIdx + 1),
        resultEl(newIdx - 1),
        resultEl(newIdx + 2),
      ]);
      e.preventDefault();
    } else {
      // Going up.
      if (idx === 0) {
        input.focus();
        e.preventDefault();
      } else if (idx > 0) {
        const newIdx = idx - 1;
        links[newIdx].focus();
        // Priority: current element, previous one, next one, the second previous one.
        scrollToShow([
          resultEl(newIdx),
          resultEl(newIdx - 1),
          resultEl(newIdx + 1),
          resultEl(newIdx - 2),
        ]);
        e.preventDefault();
      }
    }
  });
});
