"""Agents callproof can drive: the offline rule agent and its broken copies, and any OpenAI-compatible chat model."""

from __future__ import annotations

from typing import Protocol

from ..record import ToolBox
from .rule import BROKEN, RuleAgent


class Agent(Protocol):
    label: str
    hung_up: bool

    def greet(self) -> str: ...

    def respond(self, said: str) -> str: ...


OFFLINE = {RuleAgent.label: RuleAgent, **{cls.label: cls for cls in BROKEN}}


def offline_agent(label: str, tools: ToolBox) -> Agent:
    if label not in OFFLINE:
        raise KeyError(f"unknown offline agent {label!r}; known: {sorted(OFFLINE)}")
    return OFFLINE[label](tools)


__all__ = ["Agent", "BROKEN", "OFFLINE", "RuleAgent", "offline_agent"]
