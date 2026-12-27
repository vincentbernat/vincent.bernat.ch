// Search the site with Pagefind and return the results as an HTML page.
//
//   node search.mjs ADDRESS PORT
//
// Without arguments, use the socket provided by systemd and exit when idle.
//
// Caddy sends requests for /LANG/search?q=QUERY to this server. It runs from the
// root of the built site: the index is in pagefind/ and results are added to
// LANG/search.html. Restart the server after an index update.
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { Server } from "node:net";

const PAGE_SIZE = 10;
const MAX_QUERY = 100; // characters
const MAX_PENDING = 50; // searches
const IDLE_TIMEOUT = 600; // seconds
const INDEX = new URL("pagefind/", import.meta.url);
const SITE = new URL("./", import.meta.url);

// Pagefind has no search API for Node. We need to mock some of the environment.
// See https://github.com/Pagefind/pagefind/issues/519.
globalThis.fetch = async (url) => new Response(await readFile(new URL(url)));
globalThis.document = {
  currentScript: null,
  documentElement: { lang: null },
  querySelector: () => ({ getAttribute: () => document.documentElement.lang }),
};

class Engine {
  static #count = 0;
  #pagefind;
  #last = Promise.resolve();

  static async load(lang) {
    // The WebAssembly instance is global to the module: use a different URL to
    // get a new one each time.
    const url = new URL(`pagefind.js?${++Engine.#count}`, INDEX);
    const { createInstance } = await import(url);
    const engine = new Engine();
    document.documentElement.lang = lang;
    engine.#pagefind = createInstance({
      noWorker: true,
      baseUrl: "/",
      basePath: INDEX.href,
      ranking: { metaWeights: { author: 2.0, date: 0.0 } },
    });
    await engine.#pagefind.init();
    return engine;
  }

  // Searches share the memory of the WebAssembly instance: run them one after
  // the other. It's OK to serialize, since it avoid DoSing the server.
  search(query) {
    const result = this.#last.then(() => this.#pagefind.search(query));
    this.#last = result.catch(() => {});
    return result;
  }
}

const engines = new Map();
let pending = 0;

// Return one page of results and the total number of results.
async function search({ lang, query, page }) {
  try {
    if (!engines.has(lang)) engines.set(lang, Engine.load(lang));
    const { results } = await (await engines.get(lang)).search(query);
    const hits = results.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    const items = await Promise.all(hits.map((hit) => hit.data()));
    return { total: results.length, items };
  } catch (error) {
    // The WebAssembly instance may not be usable after an error
    engines.delete(lang);
    throw error;
  }
}

function escapeHTML(text) {
  return String(text ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

// Render one search item.
function renderItem(lang, { url, meta, excerpt }) {
  const day = meta.date && new Date(meta.date.slice(0, 10));
  const date = day?.toLocaleDateString(lang, {
    dateStyle: "long",
    timeZone: "UTC",
  });
  const info = [date, meta.author].filter(Boolean).join(" — ");
  return `
<div class="lf-search-result">
  <h3><a href="${escapeHTML(url.replace(/\.html$/, ""))}">${escapeHTML(meta.title)}</a></h3>
  ${info ? `<p class="lf-search-meta">${escapeHTML(info)}</p>` : ""}
  ${excerpt ? `<p class="lf-search-excerpt">${excerpt}</p>` : "" /* excerpt is already escaped */}
</div>
`;
}

// Fill the search page. Node has not builtin functions to manipulate the DOM.
// We use string-replacements to avoid introducing an external dependency.
function render(template, { lang, query, page }, results) {
  const { total, items } = results ?? { total: null, items: [] };
  const more = total > page * PAGE_SIZE;
  const next = new URLSearchParams({ q: query, page: page + 1 });
  const list = '<div id="lf-search-results">';
  const show = (id) => [`id="${id}" hidden`, `id="${id}"`];
  const changes = [
    ['name="q" value=""', `name="q" value="${escapeHTML(query)}"`],
    total === null && show("lf-search-unavailable"),
    total === 0 && show("lf-search-noresults"),
    more && show("lf-search-more"),
    more && [
      '<a href="#" rel="next">',
      `<a href="/${lang}/search?${escapeHTML(next)}" rel="next">`,
    ],
    // Last, as excerpts may contain the strings above
    [list, `${list}\n${items.map((item) => renderItem(lang, item)).join("")}`],
  ];
  return changes.filter(Boolean).reduce((html, [from, to]) => {
    if (!html.includes(from)) throw new Error(`no ${from} in the search page`);
    return html.replace(from, () => to);
  }, template);
}

async function handle(url) {
  const params = new URL(url, "http://localhost").searchParams;
  const request = {
    lang: params.get("lang"),
    query: (params.get("q") ?? "").trim().slice(0, MAX_QUERY),
    page: Math.max(1, parseInt(params.get("page"), 10) || 1),
  };
  if (!/^[a-z]{2}$/.test(request.lang)) return { status: 400 };
  const file = new URL(`${request.lang}/search.html`, SITE);
  let template;
  try {
    template = await readFile(file, "utf8");
  } catch (error) {
    if (error.code === "ENOENT") return { status: 404 };
    throw error;
  }
  if (!request.query) return { status: 200, body: template };
  if (pending >= MAX_PENDING) {
    return { status: 503, body: render(template, request, null) };
  }
  pending++;
  try {
    const results = await search(request);
    return { status: 200, body: render(template, request, results) };
  } catch (error) {
    console.error("Search failed:", error);
    return { status: 503, body: render(template, request, null) };
  } finally {
    pending--;
  }
}

const [host, port] = process.argv.slice(2);
const socket = host ? { host, port: Number(port) } : { fd: 3 }; // without arguments, use FD 3 from systemd
const server = createServer(async ({ url }, response) => {
  const { status, body = "" } = await handle(url).catch((error) => {
    console.error("Request failed:", error);
    return { status: 500 };
  });
  response.statusCode = status;
  response.setHeader("Content-Type", "text/html; charset=utf-8");
  response.setHeader("Connection", "close");
  response.end(body);
});
server.listen(socket, () => {
  const { address, port } = server.address();
  console.log(`listening on ${address}:${port}`);
});

// Stop accepting connections and serve the current ones before exiting. The
// close() method for HTTP also closes connections still waiting for a request.
function shutdown() {
  Server.prototype.close.call(server);
  setTimeout(() => server.closeIdleConnections(), 1000).unref();
}
process.on("SIGTERM", shutdown);

// When idle, shutdown the server
if (!host) {
  const idle = setTimeout(shutdown, IDLE_TIMEOUT * 1000).unref();
  server.on("request", () => idle.refresh());
}
