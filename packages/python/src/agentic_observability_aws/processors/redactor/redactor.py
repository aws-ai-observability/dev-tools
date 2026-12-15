"""Redactor for span attributes, span events and exception stack traces (backlog V-10, ADR-0004).

Two mechanisms run together:

* **By name**: content attributes (``gen_ai.input.messages``, ``gen_ai.tool.call.arguments`` …)
  and content events (Strands ``gen_ai.*.message`` / ``gen_ai.choice``, and
  ``gen_ai.client.inference.operation.details``) are removed (default), masked, or kept.
* **By pattern**: every remaining string value is scanned with the detectors and matches are
  masked. Exception stack traces are scanned too, and their file paths cut to the basename.

If redacting a span raises, the span is kept but all span attributes, link attributes, status text and events are
dropped, and ``agentic_observability_aws.redaction.failures`` is incremented (fail closed).
"""

from __future__ import annotations

import fnmatch
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

from agentic_observability_aws.core.model import AttrValue, Event, Span
from agentic_observability_aws.processors.normalizer.engine import Report
from agentic_observability_aws.processors.redactor.detectors import (
    BUILTIN_DETECTORS,
    Detector,
    custom_detector,
    mask,
)

RULE_ID = "redact"
FAILURE_METRIC = "agentic_observability_aws.redaction.failures"

DEFAULT_CONTENT_ATTRIBUTES: tuple[str, ...] = (
    # semantic-conventions-genai v0.1.0
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.system_instructions",
    "gen_ai.tool.call.arguments",
    "gen_ai.tool.call.result",
    "gen_ai.retrieval.documents",
    # pre-v0.1.0 and OpenLLMetry-style indexed content
    "gen_ai.prompt",
    "gen_ai.completion",
    "gen_ai.prompt.*",
    "gen_ai.completion.*",
    # OpenInference
    "input.value",
    "output.value",
    "llm.input_messages.*",
    "llm.output_messages.*",
)

DEFAULT_CONTENT_EVENTS: tuple[str, ...] = (
    "gen_ai.*.message",  # Strands default mode: system, user, assistant, tool
    "gen_ai.choice",
    "gen_ai.client.inference.operation.details",  # Strands latest-conventions mode
    "gen_ai.content.prompt",
    "gen_ai.content.completion",
)

# Keys inside events that hold content; masked in "mask" mode, and wherever they appear.
DEFAULT_CONTENT_EVENT_KEYS: tuple[str, ...] = (
    "content",
    "message",
    "tool.result",
    "gen_ai.input.messages",
    "gen_ai.output.messages",
    "gen_ai.system_instructions",
    "gen_ai.prompt",
    "gen_ai.completion",
)

STACKTRACE_KEYS = frozenset({"exception.stacktrace"})
_FILE_PATH = re.compile(r'File "([^"]+)"')
_ABS_PATH = re.compile(r"(?:(?<=\s)|^)(?:[A-Za-z]:\\|/)(?:[^\s\"':]+[/\\])+([^\s\"'/\\:]+)")


@dataclass(frozen=True)
class RedactionPolicy:
    """What to redact. The defaults implement ADR-0004."""

    content: Literal["remove", "mask", "keep"] = "remove"
    content_attributes: tuple[str, ...] = DEFAULT_CONTENT_ATTRIBUTES
    content_events: tuple[str, ...] = DEFAULT_CONTENT_EVENTS
    content_event_keys: tuple[str, ...] = DEFAULT_CONTENT_EVENT_KEYS
    detectors: tuple[str, ...] = tuple(BUILTIN_DETECTORS)
    custom_patterns: dict[str, str] = field(default_factory=dict)
    stacktrace_paths: Literal["basename", "keep"] = "basename"
    placeholder: str = "[REDACTED:{detector}]"
    content_placeholder: str = "[REDACTED]"

    def __hash__(self) -> int:
        return hash((self.content, self.detectors, tuple(sorted(self.custom_patterns.items()))))


class NamePatterns:
    def __init__(self, patterns: tuple[str, ...]) -> None:
        self.exact = frozenset(p for p in patterns if not any(c in p for c in "*?["))
        self.globs = tuple(p for p in patterns if p not in self.exact)
        self.matches = lru_cache(maxsize=4096)(self._matches)

    def _matches(self, name: str) -> bool:
        return name in self.exact or any(fnmatch.fnmatchcase(name, g) for g in self.globs)


def _basename(path: str) -> str:
    return re.split(r"[/\\]", path)[-1]


DEFAULT_POLICY = RedactionPolicy()


class Redactor:
    def __init__(self, policy: RedactionPolicy | None = None) -> None:
        self.policy = policy or RedactionPolicy()
        unknown = set(self.policy.detectors) - BUILTIN_DETECTORS.keys()
        if unknown:
            raise ValueError(f"unknown detectors: {sorted(unknown)}")
        self.detectors: tuple[Detector, ...] = tuple(
            BUILTIN_DETECTORS[n] for n in self.policy.detectors
        ) + tuple(custom_detector(n, rx) for n, rx in self.policy.custom_patterns.items())
        self._content_attrs = NamePatterns(self.policy.content_attributes)
        self._content_events = NamePatterns(self.policy.content_events)
        self._content_keys = frozenset(self.policy.content_event_keys)
        self.failures = 0
        self._counter: Any = None

    # -- public -----------------------------------------------------------------------------

    def redact(self, span: Span, report: Report | None = None) -> None:
        stats: Counter[str] = Counter()
        try:
            self._redact(span, stats)
        except Exception:  # fail closed: never let content through because a rule broke
            self._fail_closed(span)
            stats["failures"] += 1
            self.failures += 1
            self._count_failure()
        if report is not None and stats:
            report.change(RULE_ID, "redact", span, **dict(sorted(stats.items())))

    # -- internals --------------------------------------------------------------------------

    def _fail_closed(self, span: Span) -> None:
        span.events = []
        span.attributes = {}
        span.status.message = ""
        for link in span.links:
            link.attributes = {}

    def _count_failure(self) -> None:
        try:
            if self._counter is None:
                from opentelemetry import metrics

                self._counter = metrics.get_meter("agentic_observability_aws").create_counter(
                    FAILURE_METRIC, description="Spans whose redaction failed and was failed closed"
                )
            self._counter.add(1)
        except Exception:  # noqa: S110 - metrics must never break the export path
            pass

    def _scan(self, value: AttrValue, stats: Counter[str]) -> AttrValue:
        if isinstance(value, str):
            masked, names = mask(value, self.detectors, self.policy.placeholder)
            for n in names:
                stats[f"masked.{n}"] += 1
            return masked
        if isinstance(value, list):
            return [self._scan(v, stats) for v in value]
        if isinstance(value, dict):
            return {k: self._scan(v, stats) for k, v in value.items()}
        return value

    def _stacktrace(self, value: AttrValue, stats: Counter[str]) -> AttrValue:
        if not isinstance(value, str):
            return self._scan(value, stats)
        if self.policy.stacktrace_paths == "basename":
            value = _FILE_PATH.sub(lambda m: f'File "{_basename(m.group(1))}"', value)
            value = _ABS_PATH.sub(lambda m: m.group(1), value)
        return self._scan(value, stats)

    def _redact(self, span: Span, stats: Counter[str]) -> None:
        mode = self.policy.content
        attrs = span.attributes
        for key in list(attrs):
            if self._content_attrs.matches(key) and mode != "keep":
                if mode == "remove":
                    del attrs[key]
                    stats["attributes_removed"] += 1
                else:
                    attrs[key] = self.policy.content_placeholder
                    stats["attributes_masked"] += 1
            else:
                attrs[key] = self._scan(attrs[key], stats)

        events: list[Event] = []
        for ev in span.events:
            is_content = self._content_events.matches(ev.name)
            if is_content and mode == "remove":
                stats["events_removed"] += 1
                continue
            for key in list(ev.attributes):
                if (is_content or key in self._content_keys) and mode != "keep":
                    ev.attributes[key] = self.policy.content_placeholder
                    stats["event_attributes_masked"] += 1
                elif key in STACKTRACE_KEYS:
                    ev.attributes[key] = self._stacktrace(ev.attributes[key], stats)
                else:
                    ev.attributes[key] = self._scan(ev.attributes[key], stats)
            events.append(ev)
        span.events = events

        if span.status.message:
            span.status.message = self._scan(span.status.message, stats)
        for link in span.links:
            for key in list(link.attributes):
                link.attributes[key] = self._scan(link.attributes[key], stats)
