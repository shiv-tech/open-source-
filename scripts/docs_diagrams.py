"""Replace Mermaid fences in MkDocs only. Keep GitHub-renderable source in the repository."""

import hashlib
import os
import re
from pathlib import Path

from mkdocs.exceptions import PluginError
from mkdocs.structure.pages import Page

BLOCK = re.compile(r"^`{3}mermaid\n([\s\S]*?)\n`{3}$", re.MULTILINE)


def on_page_markdown(markdown: str, *, page: Page, **_kwargs: object) -> str:
    if not BLOCK.search(markdown):
        return markdown
    if page.file.abs_src_path is None:
        raise PluginError("A page with Mermaid diagrams must have a source path")
    source = Path(page.file.abs_src_path)
    counter = 0

    def local(block: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        stem = page.file.src_uri[:-3].replace("/", "-")
        name = f"{stem}-{counter}.svg"
        path = Path(__file__).resolve().parents[1] / "docs/assets/diagrams" / name
        digest = hashlib.sha256(block.group(1).encode()).hexdigest()
        if not path.is_file() or not path.read_text(encoding="utf-8").startswith(
            f"<!-- sensorflow-source {digest} -->"
        ):
            raise PluginError(f"Run npm --prefix tools/diagrams run render to update {name}")
        url = Path(os.path.relpath(path, source.parent)).as_posix()
        headings = re.findall(r"^#+ (.+)", markdown[: block.start()], re.MULTILINE)
        title = headings[-1] if headings else "Architecture"
        return f"[![{title} diagram]({url})]({url})"

    return BLOCK.sub(local, markdown)


def on_post_page(output: str, **_kwargs: object) -> str:
    """Keep decorative icon glyphs out of the accessible names of navigation links."""
    # The MkDocs 1.6 theme toggles both highlight styles even when the CDN is disabled.
    # Supply local styles with the hooks it expects to keep the manual offline.
    styles = (
        '<style id="hljs-light">pre code{color:#e6faf8}</style>'
        '<style id="hljs-dark">pre code{color:#e5f4ff}</style>'
    )
    output = output.replace("</head>", styles + "</head>")
    return output.replace('<i class="fa', '<i aria-hidden="true" class="fa')
