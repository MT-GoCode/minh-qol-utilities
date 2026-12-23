"""`bites mcp`: an MCP server that lets an agent make a bite and show it as a card in the chat (an MCP App).

The agent's session starts it on stdio and stops it. It keeps one thing, the last card, because a chat reads a card after
the tool that shows it has answered."""
import hashlib
import json
import shutil
from typing import Literal, get_args

from mcp.server.apps import APP_MIME_TYPE, Apps
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.resources import FunctionResource
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from . import HOME, RUNTIME, BiteError, built
from .build import build
from .cli import WHERE, grid_jpeg, locked, pictures

CARD = "ui://bites/card"
LIMIT = 5 * 1024 * 1024  # bytes. T3 Code 0.1.16 drops a bigger card and tells nobody (McpAppSnapshot.ts)
Screen = Literal["laptop", "phone"]


class Edit(BaseModel):
    old: str
    new: str


def _bite(slug: str):
    bite = HOME / f"{slug}.bite"
    if "/" in slug or not (bite / "bite.html").exists():
        raise ToolError(f"there is no bite {slug!r}. `bites ls <words>` finds one")
    return bite


def _build(bite, screen: Screen) -> list[str | Image]:
    try:
        return [build(bite, (screen,), (screen,)), Image(data=grid_jpeg(bite), format="jpeg")]
    except BiteError as e:
        raise ToolError(f"{e}\nThe source is kept. Fix it with edit.") from e


def card(slug: str, screen: Screen, beat: str | None) -> str:
    """The page of a built bite inside card.html, open at a beat."""
    bite = _bite(slug)
    with locked(bite):
        meta = built(bite)
        page = (bite / "index.html").read_text() if meta else ""
        now = {"source": (bite / "bite.html").read_text(), "page": page}
        if any(meta.get(k) != hashlib.sha256(text.encode()).hexdigest() for k, text in now.items()) or screen not in meta["passed"]:
            raise ToolError(f"{slug} as it is now has not passed the build for a {screen}. Build it with edit (no edits needed), then show it")
        shots = {}
        for o, folder in pictures(bite, [v for v in meta["passed"] if v in get_args(Screen)]).items():
            # A card stays in the chat after the bite changes, so it names its own copy of the pictures.
            kept = bite / ".build/shown" / meta["page"][:16] / folder.name
            shutil.copytree(folder, kept, dirs_exist_ok=True)
            shots[o] = str(kept)
    if beat is not None and beat not in meta["beats"]:
        raise ToolError(f"{slug} has no beat {beat!r}. It has: {', '.join(meta['beats'])}")
    data = json.dumps({"slug": slug, "screen": screen, "page": page, "asked": beat, "beat": beat or meta["beats"][0], "shots": shots, "where": WHERE})
    whole = (RUNTIME / "card.html").read_text().replace("{{bite}}", data.replace("<", "\\u003c"))
    if (size := len(whole.encode())) > LIMIT:
        raise ToolError(f"the card of {slug} is {size / 2**20:.1f} MB, and T3 Code shows at most 5 MB. Use smaller images or fewer matplotlib points")
    return whole


def server() -> MCPServer:
    apps = Apps()
    last: list[str] = []

    @apps.tool(resource_uri=CARD, annotations=ToolAnnotations(read_only_hint=True))
    def show(slug: str, screen: Screen = "laptop", beat: str | None = None) -> str:
        """Show a built bite as a card in the chat, for Minh, on the screen it was built for. Call it after the check of the captions, and again after every
        change, with the beat that changed, because a card never updates. A beat is its concept and its name in lowercase with
        dashes: queue-and-stack/remove-one. Never call two shows in parallel.
        Questions and caption edits from the card arrive as a message that starts "About the bite"."""
        last[:] = [card(slug, screen, beat)]
        return f"The card of {slug} is in the chat."

    def read() -> str:
        if not last:
            raise ValueError("no bite was shown yet")
        return last[0]

    apps.add_resource(FunctionResource(uri=CARD, name="card", mime_type=APP_MIME_TYPE, fn=read))
    mcp = MCPServer("bites", extensions=[apps], log_level="WARNING")

    @mcp.tool(structured_output=False)
    def create(slug: str, html: str, screen: Screen = "laptop") -> list[str | Image]:
        """Write a new bite, build it, and return the picture of its beats on that screen: laptop is landscape, phone is
        portrait. Only that screen is checked. Nothing shows in the chat yet. A slug that exists is refused. The bites skill has the format of html. Read it first."""
        bite = HOME / f"{slug}.bite"
        if not slug.replace("-", "").isalnum() or not slug.isascii() or slug != slug.lower():
            raise ToolError("a slug is lowercase letters, digits and dashes")
        try:
            bite.mkdir(parents=True)
        except FileExistsError:
            raise ToolError(f"the slug {slug} is taken. Choose another, or change that bite with edit") from None
        with locked(bite):
            (bite / "bite.html").write_text(html)
            return _build(bite, screen)

    @mcp.tool(structured_output=False)
    def edit(slug: str, edits: list[Edit], screen: Screen = "laptop") -> list[str | Image]:
        """Replace text in a bite's bite.html, build it, and return the picture of the beats that changed. Each old text must
        be in the file exactly once. With no edits it only builds, which also gives the picture for another screen."""
        bite = _bite(slug)
        with locked(bite):
            src = (bite / "bite.html").read_text()
            for e in edits:
                if (n := src.count(e.old)) != 1:
                    raise ToolError(f"nothing was changed: this text is in bite.html {n} times, not once:\n{e.old}")
                src = src.replace(e.old, e.new)
            (bite / "bite.html").write_text(src)
            return _build(bite, screen)

    return mcp
