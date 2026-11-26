"""The bundled demo shop: backend, agent prompt and tool schema."""

from importlib import resources
import json

from .backend import Shop, today_line


def prompt() -> str:
    text = resources.files(__package__).joinpath("prompt.md").read_text(encoding="utf-8")
    return text.replace("{today}", today_line())


def tool_schema() -> list[dict]:
    return json.loads(resources.files(__package__).joinpath("tools.json").read_text(encoding="utf-8"))


__all__ = ["Shop", "prompt", "tool_schema", "today_line"]
