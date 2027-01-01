import test from "node:test";
import assert from "node:assert/strict";

import {
  applyResearchStreamEvent,
  createRequestGuard,
  createSseParser,
  parseSseJson,
} from "../app/research-stream.mjs";

const encoder = new TextEncoder();

function feedText(parser, text) {
  return parser.feed(encoder.encode(text));
}

test("SSE parser handles multiple events and multiple data lines", () => {
  const parser = createSseParser();
  const events = feedText(
    parser,
    "event: answer_delta\ndata: {\"delta\":\"First \"}\n\n"
      + "event: answer_delta\ndata: {\"delta\":\"second\"}\n\n",
  );

  assert.deepEqual(events, [
    { type: "answer_delta", data: "{\"delta\":\"First \"}" },
    { type: "answer_delta", data: "{\"delta\":\"second\"}" },
  ]);

  const multiline = feedText(
    parser,
    "event: error\ndata: {\"detail\":\"first\"\ndata: \"second\"}\n\n",
  );
  assert.equal(multiline.length, 1);
  assert.equal(multiline[0].data, "{\"detail\":\"first\"\n\"second\"}");
});

test("SSE parser keeps split events and UTF-8 fragments intact", () => {
  const parser = createSseParser();
  const encoded = encoder.encode(
    "event: answer_delta\ndata: {\"delta\":\"é\"}\n\n",
  );
  const splitAt = encoded.indexOf(0xc3) + 1;
  const first = parser.feed(encoded.slice(0, splitAt));
  const second = parser.feed(encoded.slice(splitAt));

  assert.deepEqual(first, []);
  assert.deepEqual(second, [
    { type: "answer_delta", data: "{\"delta\":\"é\"}" },
  ]);
  assert.equal(parseSseJson(second[0]).delta, "é");
});

test("SSE parser waits for incomplete event completion", () => {
  const parser = createSseParser();
  assert.deepEqual(
    feedText(parser, "event: answer_delta\ndata: {\"delta\":\"First"),
    [],
  );
  assert.deepEqual(
    feedText(parser, "\"}\n\n"),
    [{ type: "answer_delta", data: "{\"delta\":\"First\"}" }],
  );
});

test("malformed SSE JSON is rejected", () => {
  assert.throws(
    () => parseSseJson({ type: "answer_delta", data: "{bad json" }),
    /malformed event data/,
  );
});

test("multiple deltas append and citations survive fragmented chunks", () => {
  let message = {
    id: "assistant",
    role: "assistant",
    content: "",
    sources: [],
    streaming: true,
  };
  for (const delta of ["Finding ", "[S", "1", "]"]) {
    message = applyResearchStreamEvent(
      message,
      "answer_delta",
      { delta },
    );
  }
  assert.equal(message.content, "Finding [S1]");
  assert.equal(message.streaming, true);
});

test("sources arrive before answer text and done finalizes", () => {
  let message = {
    id: "assistant",
    role: "assistant",
    content: "",
    sources: [],
    streaming: true,
  };
  const sources = [{ source_id: "S1", document_id: null }];
  message = applyResearchStreamEvent(
    message,
    "sources",
    { sources },
  );
  assert.deepEqual(message.sources, sources);
  assert.equal(message.content, "");

  message = applyResearchStreamEvent(
    message,
    "answer_delta",
    { delta: "Answer [S1]." },
  );
  message = applyResearchStreamEvent(
    message,
    "done",
    { answer: "Answer [S1].", sources },
  );
  assert.equal(message.content, "Answer [S1].");
  assert.equal(message.streaming, false);
  assert.deepEqual(message.sources, sources);
});

test("answer_replace replaces provisional text and preserves sources", () => {
  let message = {
    id: "assistant",
    role: "assistant",
    content: "Provisional [S99].",
    sources: [{ source_id: "S1" }],
    streaming: true,
  };
  message = applyResearchStreamEvent(
    message,
    "answer_replace",
    { answer: "Citation-supported fallback." },
  );
  assert.equal(message.content, "Citation-supported fallback.");
  assert.deepEqual(message.sources, [{ source_id: "S1" }]);
  assert.equal(message.streaming, true);
});

test("structured error marks stream complete without claiming success", () => {
  const message = applyResearchStreamEvent(
    {
      id: "assistant",
      role: "assistant",
      content: "Partial",
      streaming: true,
    },
    "error",
    {
      code: "question_answering_failed",
      detail: "Generation failed.",
      request_id: "request-1",
    },
  );
  assert.equal(message.streaming, false);
  assert.match(message.content, /Generation failed/);
});

test("request guard prevents stale updates after cancel and abort", () => {
  const guard = createRequestGuard();
  const firstRequest = guard.begin();
  const controller = new AbortController();
  guard.cancel();
  controller.abort();

  assert.equal(controller.signal.aborted, true);
  assert.equal(guard.isCurrent(firstRequest), false);

  const secondRequest = guard.begin();
  assert.equal(guard.isCurrent(firstRequest), false);
  assert.equal(guard.isCurrent(secondRequest), true);
});
