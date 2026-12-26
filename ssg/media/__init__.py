"""Process media files: stylesheets, scripts and SVG images."""

from typing import Any

from .. import templates
from ..tools import run
lazy from ..model.resource import Resource
lazy from ..model.site import Site


def text(site: Site, resource: Resource) -> str:
    """Text of a resource before processing specific to its kind."""
    output = templates.render_body(site, resource)
    return "".join([output] + [r.source_text for r in resource.combined])


def python(site: Site, resource: Resource) -> str:
    """Run a Python resource. It defines `run(site, resource)` returning the
    content."""
    namespace: dict[str, Any] = {}
    exec(resource.source_text, namespace)  # noqa: S102
    return namespace["run"](site, resource)


def js(site: Site, resource: Resource, text: str) -> str:
    # Video.js only loads in browsers running ES2022.
    es = "es2022" if resource.name == "videojs.js" else "es2015"
    args = ["esbuild", f"--target={es}", "--log-level=warning"]
    if site.mode.production:
        args.append("--minify")
    return run(*args, input=text)
