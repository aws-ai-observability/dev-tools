import { describe, expect, it } from "vitest";
import { mask, BUILTIN_DETECTORS, newSpan, Redactor, Report } from "../src/index.js";

const detectors = Object.values(BUILTIN_DETECTORS);
const m = (s: string): string => mask(s, detectors, "[REDACTED:{detector}]")[0];

describe("detectors", () => {
  it.each([
    ["key AKIAIOSFODNN7EXAMPLE here", "key [REDACTED:aws_access_key_id] here"],
    ["secret wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY end", "secret [REDACTED:aws_secret_access_key] end"],
    ["Authorization: Bearer abcdefgh12345678", "Authorization: Bearer [REDACTED:bearer_token]"],
    ["token bearer abcdefgh12345678", "token bearer [REDACTED:bearer_token]"],
    ["mail jane.doe@example.com now", "mail [REDACTED:email] now"],
    ["eyJhbGciOi.eyJzdWIiOi.SflKxwRJSM", "[REDACTED:jwt]"],
    ['{"password": "hunter22"}', '{"password": "[REDACTED:authorization_value]"}'],
  ])("masks %s", (input, expected) => {
    expect(m(input)).toBe(expected);
  });

  it("leaves ordinary text alone", () => {
    expect(m("all lowercase forty characters of text ok")).toBe("all lowercase forty characters of text ok");
    expect(m("order 1234 shipped")).toBe("order 1234 shipped");
  });
});

describe("Redactor", () => {
  const span = () =>
    newSpan({
      traceId: "t",
      spanId: "s",
      name: "chat",
      attributes: {
        "gen_ai.input.messages": "[]",
        "gen_ai.prompt.0.content": "hi",
        "gen_ai.request.model": "m",
        note: "call jane@example.com",
      },
      events: [
        { name: "gen_ai.user.message", timeUnixNano: 1n, attributes: { content: "hi" }, droppedAttributesCount: 0 },
        {
          name: "exception",
          timeUnixNano: 2n,
          attributes: { "exception.stacktrace": 'File "/home/me/app/agent.py", line 3\n  at /srv/app/x.js:1' },
          droppedAttributesCount: 0,
        },
      ],
    });

  it("removes content and masks patterns by default", () => {
    const s = span();
    const report = new Report();
    new Redactor().redact(s, report);
    expect(s.attributes).toEqual({ "gen_ai.request.model": "m", note: "call [REDACTED:email]" });
    expect(s.events.map((e) => e.name)).toEqual(["exception"]);
    expect(s.events[0]!.attributes["exception.stacktrace"]).toBe('File "agent.py", line 3\n  at x.js:1');
    expect(report.changes[0]!.detail).toEqual({ attributes_removed: 2, events_removed: 1, "masked.email": 1 });
  });

  it("masks content in mask mode and keeps it in keep mode", () => {
    const masked = span();
    new Redactor({ content: "mask" }).redact(masked);
    expect(masked.attributes["gen_ai.input.messages"]).toBe("[REDACTED]");
    expect(masked.events[0]!.attributes.content).toBe("[REDACTED]");
    const kept = span();
    new Redactor({ content: "keep", detectors: [] }).redact(kept);
    expect(kept.attributes["gen_ai.input.messages"]).toBe("[]");
  });

  it("fails closed", () => {
    const s = span();
    const r = new Redactor({ customPatterns: { boom: "x" } });
    (r.detectors as unknown as { pattern: { [Symbol.matchAll]: unknown } }[]).at(-1)!.pattern[Symbol.matchAll] = () => {
      throw new Error("broken");
    };
    s.links.push({traceId: "1".repeat(32), spanId: "3".repeat(16), traceState: "", attributes: {custom: "private link payload"}, droppedAttributesCount: 0});
    s.status.message = "private status payload";
    s.attributes.custom = "private attribute payload";
    r.redact(s);
    expect(s.attributes).toEqual({});
    expect(s.status.message).toBe("");
    expect(s.links[0]!.attributes).toEqual({});
    expect(r.failures).toBe(1);
    expect(s.events).toEqual([]);
    expect(s.attributes["gen_ai.input.messages"]).toBeUndefined();
  });

  it("rejects unknown detectors", () => {
    expect(() => new Redactor({ detectors: ["nope"] })).toThrow(/unknown detectors/);
  });
});
