"""Pattern detectors for secrets and PII inside string values (ADR-0004)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Detector:
    name: str
    pattern: re.Pattern[str]
    group: int = 0
    """Which regex group is the sensitive part. Group 0 masks the whole match."""
    check: Callable[[str], bool] | None = None
    """Optional extra test on the candidate, to cut false positives."""

    def find(self, text: str) -> list[tuple[int, int]]:
        spans = []
        for m in self.pattern.finditer(text):
            candidate = m.group(self.group)
            if candidate and (self.check is None or self.check(candidate)):
                spans.append(m.span(self.group))
        return spans


def _mixed_case_and_digit(s: str) -> bool:
    return (
        any(c.isupper() for c in s) and any(c.islower() for c in s) and any(c.isdigit() for c in s)
    )


BUILTIN_DETECTORS: dict[str, Detector] = {
    d.name: d
    for d in (
        Detector(
            "private_key",
            re.compile(
                r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
            ),
        ),
        Detector("aws_access_key_id", re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b")),
        # 40 characters of the AWS secret-key alphabet, with mixed case and a digit, standing alone.
        Detector(
            "aws_secret_access_key",
            re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])"),
            check=_mixed_case_and_digit,
        ),
        Detector(
            "jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}")
        ),
        Detector("bearer_token", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9\-._~+/]{8,}=*)"), group=1),
        Detector(
            "authorization_value",
            re.compile(
                r"(?i)\b(?:authorization|x-api-key|api[_-]?key|access[_-]?token|secret[_-]?key|password)"
                r"[\"']?\s*[:=]\s*[\"']?((?:basic|bearer)\s+)?([^\s\"',;}]{4,})"
            ),
            group=2,
        ),
        Detector(
            "email",
            re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
        ),
    )
}


def custom_detector(name: str, regex: str) -> Detector:
    return Detector(name=name, pattern=re.compile(regex))


def find_all(text: str, detectors: tuple[Detector, ...]) -> list[tuple[int, int, str]]:
    """Non-overlapping matches, earliest first; earlier detectors win on overlap."""
    hits: list[tuple[int, int, str]] = []
    for d in detectors:
        for start, end in d.find(text):
            if not any(start < e and s < end for s, e, _ in hits):
                hits.append((start, end, d.name))
    return sorted(hits)


def mask(text: str, detectors: tuple[Detector, ...], template: str) -> tuple[str, list[str]]:
    """Replace every match with ``template.format(detector=name)``. Returns the names matched."""
    hits = find_all(text, detectors)
    if not hits:
        return text, []
    out: list[str] = []
    pos = 0
    for start, end, name in hits:
        out.append(text[pos:start])
        out.append(template.format(detector=name))
        pos = end
    out.append(text[pos:])
    return "".join(out), [n for _, _, n in hits]
