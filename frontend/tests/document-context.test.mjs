import test from "node:test";
import assert from "node:assert/strict";

import {
  activateDocumentContext,
  buildAskPayload,
  getDocumentStatusInfo,
  getDocumentQuestionClarification,
  isExplicitDocumentReference,
} from "../app/document-context.mjs";

const document = {
  id: "document-a",
  filename: "paper.pdf",
  version_id: "version-a",
  status: "completed",
};

test("opening or selecting a document activates focused context", () => {
  assert.deepEqual(activateDocumentContext(document), {
    selectedDocument: document,
    researchScope: "document",
  });
});

test("focused requests send document and version IDs", () => {
  assert.deepEqual(
    buildAskPayload(
      "What are the main findings?",
      5,
      "document",
      document,
    ),
    {
      query: "What are the main findings?",
      limit: 5,
      document_id: "document-a",
      version_id: "version-a",
    },
  );
});

test("global requests send null IDs", () => {
  assert.deepEqual(
    buildAskPayload("Compare the papers", 5, "global", document),
    {
      query: "Compare the papers",
      limit: 5,
      document_id: null,
      version_id: null,
    },
  );
});

test("explicit global mode does not switch on payload construction", () => {
  const payload = buildAskPayload(
    "Compare across sources",
    5,
    "global",
    null,
  );
  assert.equal(payload.document_id, null);
  assert.equal(payload.version_id, null);
});

test("document references are detected for clarification", () => {
  assert.equal(isExplicitDocumentReference("Summarize this paper"), true);
  assert.equal(isExplicitDocumentReference("Explain this PDF"), true);
  assert.equal(isExplicitDocumentReference("Compare defence doctrines"), false);
});

test("this-document questions require a selection in global mode", () => {
  assert.match(
    getDocumentQuestionClarification(
      "What is this document about?",
      "global",
      null,
    ),
    /select a document/i,
  );
});

test("a selected document in global mode asks the user to focus", () => {
  assert.match(
    getDocumentQuestionClarification(
      "Summarize this paper",
      "global",
      document,
    ),
    /Switch to Focused mode/i,
  );
});

test("focused payload never uses placeholder IDs", () => {
  assert.throws(
    () => buildAskPayload("Summarize", 5, "document", null),
    /requires a selected document and version/,
  );
});

test("pending documents are clearly marked and cannot be focused yet", () => {
  const status = getDocumentStatusInfo("pending");

  assert.equal(status.status, "pending");
  assert.equal(status.label, "Waiting to start");
  assert.equal(status.canAskFocusedResearch, false);
  assert.match(status.message, /ingestion is waiting to start/i);
});

test("processing documents are marked as actively indexing", () => {
  const status = getDocumentStatusInfo("processing");

  assert.equal(status.status, "processing");
  assert.equal(status.label, "Indexing…");
  assert.equal(status.canAskFocusedResearch, false);
  assert.match(status.message, /ingestion is in progress/i);
});

test("completed documents are indexed and allow focused research", () => {
  const status = getDocumentStatusInfo("completed");

  assert.equal(status.status, "completed");
  assert.equal(status.label, "Indexed");
  assert.equal(status.canAskFocusedResearch, true);
  assert.equal(status.message, null);
});

test("failed documents preserve the failure detail and retry guidance", () => {
  const status = getDocumentStatusInfo("failed", "Vector store unavailable");

  assert.equal(status.status, "failed");
  assert.equal(status.label, "Indexing failed");
  assert.equal(status.canAskFocusedResearch, false);
  assert.match(status.message, /Vector store unavailable/);
  assert.match(status.message, /Retry indexing/);
});

test("unknown, missing, and null statuses are neutral and allow API attempts", () => {
  for (const value of ["queued", "", undefined, null, 42]) {
    const status = getDocumentStatusInfo(value);

    assert.equal(status.status, "unknown");
    assert.equal(status.label, "Status unavailable");
    assert.equal(status.canAskFocusedResearch, true);
    assert.match(status.message, /focused research will be attempted/i);
  }
});

test("focused payload construction does not reject an unknown status", () => {
  const unknownStatusDocument = { ...document, status: "queued" };

  assert.deepEqual(
    buildAskPayload(
      "Summarize this document",
      5,
      "document",
      unknownStatusDocument,
    ),
    {
      query: "Summarize this document",
      limit: 5,
      document_id: "document-a",
      version_id: "version-a",
    },
  );
});
