#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The shape of an answer: five tiers, six words, deterministic bytes.

Why a shape and not plain text: the same answer is read by a person in a terminal and
by an agent that must not burn 5 KB of context on it. One object, two renderings, and
a hard budget on both - so "ask a question" stays cheaper than "read six files".

Two rules are enforced here rather than left to discipline:

* every tier is present, even when it has nothing to say. A missing tier reads as
  "that tier does not exist", which is a different claim from "that tier was not
  checked"; the second one is what is usually true. It is spelled `unknown`.
* the object is deterministic apart from `generated_at`. Same tree, same bytes: that
  is what makes the answer diffable, and what lets a test assert on it at all.

Exit codes are the caller's business (cli.py), not this module's.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# Weakest first. The order is the reading order and it is stable on purpose: a reader
# who knows where to look should never have to re-find the line.
LEVEL_ORDER = ("declared", "wired", "host", "sim", "device")
LEVEL_LABEL = {
    "declared": "能力表里有",
    "wired": "接进了注册表",
    "host": "宿主测试",
    "sim": "模拟器帧",
    "device": "板上帧",
}

# The one vocabulary. `unknown` is not failure and `not_run` is not failure either:
# collapsing either into `fail` sends someone to debug something that was never run,
# and collapsing either into `ok` ships something that was never checked.
STATE_WORDS = ("ok", "fail", "not_run", "blocked", "not_applicable", "unknown")

MAX_JSON_BYTES = 4096
MAX_HUMAN_LINES = 20
MAX_NEXT = 3
MAX_SOURCES = 3
LOCAL_TZ = timezone(timedelta(hours=8))


def now_local() -> str:
    """Timezone-aware stamp. A naive timestamp is not comparable across machines."""
    return datetime.now(LOCAL_TZ).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class Level:
    """One tier of evidence, and what it currently says about the subject."""

    level: str
    state: str
    source: str = ""
    frame: str | None = None
    frames: int | None = None
    note: str = ""

    def __post_init__(self) -> None:
        if self.level not in LEVEL_ORDER:
            raise ValueError("unknown level %r" % (self.level,))
        if self.state not in STATE_WORDS:
            raise ValueError("unknown state %r" % (self.state,))
        if "\n" in self.note:
            raise ValueError("note must be one line: %r" % (self.note,))
        if self.frame is not None and not self.frame.startswith("frame:"):
            raise ValueError("frame must look like frame:<12 hex>: %r" % (self.frame,))


@dataclass
class Answer:
    """Four questions, five tiers, one object."""

    subject: str
    route: str = "none"
    runs: str = ""
    levels: list[Level] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    next_steps: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    # -- construction -------------------------------------------------------------

    def complete(self) -> "Answer":
        """Fill any tier that was not collected, so five tiers always arrive.

        The filler says `unknown` and why. An empty string here would be cheaper and
        worse: it looks like "nothing to report" instead of "nobody looked".
        """
        have = {level.level for level in self.levels}
        for name in LEVEL_ORDER:
            if name not in have:
                self.levels.append(
                    Level(name, "unknown", note="没有采集到（本轮只读既有产物）"))
        return self

    def trim(self) -> "Answer":
        """Cap the parts that grow without bound."""
        self.next_steps = self.next_steps[:MAX_NEXT]
        self.sources = self.sources[:MAX_SOURCES]
        return self

    # -- shape -------------------------------------------------------------------

    def ordered(self) -> list[Level]:
        rank = {name: index for index, name in enumerate(LEVEL_ORDER)}
        return sorted(self.levels, key=lambda level: rank[level.level])

    def to_dict(self, *, with_time: bool = True) -> dict:
        payload = {
            "schema": "lsdk-answer/1",
            "subject": self.subject,
            "route": self.route,
            "runs": self.runs,
            "levels": [
                {key: value for key, value in
                 (("level", level.level), ("state", level.state),
                  ("source", level.source), ("frame", level.frame),
                  ("frames", level.frames), ("note", level.note))
                 if value not in (None, "")}
                for level in self.ordered()
            ],
            "missing": self.missing,
            "next": self.next_steps,
            "sources": self.sources,
        }
        if with_time:
            payload["generated_at"] = now_local()
        return payload

    def to_json(self, *, indent: int | None = None) -> str:
        text = json.dumps(self.to_dict(), ensure_ascii=False, indent=indent,
                          sort_keys=False)
        size = len(text.encode("utf-8"))
        if size > MAX_JSON_BYTES:
            # Truncating silently would be the worst outcome: the reader cannot tell a
            # short answer from a cut one. Say so, and let the caller widen the budget.
            raise ValueError("answer is %d bytes, budget is %d" % (size, MAX_JSON_BYTES))
        return text

    # -- the human rendering ------------------------------------------------------

    def render(self) -> str:
        """At most twenty lines, four questions in a fixed order.

        Fixed order is the whole point: a reader learns where `missing?` sits once. A
        reader who has to search for it is a reader who will miss it.
        """
        head = "%s  ·  route %s  ·  %s" % (self.subject, self.route,
                                           now_local()[:10])
        lines = [head, ""]
        lines.append("  runs?     %s" % (self.runs or "unknown"))
        proven = [level for level in self.ordered()
                  if level.state not in ("not_applicable", "unknown")]
        if not proven:
            lines.append("  proven?   没有可引用的证据（只读既有产物，不跑东西）")
        else:
            for index, level in enumerate(proven):
                label = "  proven?  " if index == 0 else "            "
                detail = level.state
                if level.frame:
                    detail += "  " + level.frame
                if level.frames:
                    detail += "  %d 帧" % level.frames
                if level.note:
                    detail += "  (" + level.note + ")"
                lines.append("%s%-10s %s" % (label, level.level, detail))
        if self.missing:
            for index, item in enumerate(self.missing):
                label = "  missing?  " if index == 0 else "            "
                lines.append(label + item)
        else:
            lines.append("  missing?  没有已知缺口")
        for index, step in enumerate(self.next_steps):
            label = "  next?     " if index == 0 else "            "
            lines.append(label + step["cmd"])
        if self.sources:
            lines.extend(["", "  sources:  " + " · ".join(self.sources)])
        if len(lines) > MAX_HUMAN_LINES:
            raise ValueError("human answer is %d lines, budget is %d"
                             % (len(lines), MAX_HUMAN_LINES))
        return "\n".join(lines)

    # -- the gate's rendering -----------------------------------------------------

    def unmet(self) -> list[Level]:
        """Tiers that are not `ok`, for `--strict`.

        `not_applicable` is satisfied by definition: asking a host-only subject for a
        device frame and then failing the call would make every such subject red.
        """
        return [level for level in self.ordered()
                if level.state not in ("ok", "not_applicable")]
