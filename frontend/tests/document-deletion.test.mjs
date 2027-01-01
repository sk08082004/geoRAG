import test from "node:test";
import assert from "node:assert/strict";

import {
  applyDocumentDeletionState,
  cancelDocumentDeletion,
  requestDocumentDeletion,
} from "../app/document-deletion.mjs";

const documentA = {
  id: "a",
  filename: "A.pdf",
};
const documentB = {
  id: "b",
  filename: "B.pdf",
};

test("successful deletion removes only target and updates count", () => {
  const next = applyDocumentDeletionState(
    {
      documents: [documentA, documentB],
      selectedDocument: documentB,
      researchScope: "document",
      viewedDocument: null,
      viewMode: "research",
      mobilePanel: "chat",
    },
    "a",
  );

  assert.deepEqual(next.documents, [documentB]);
  assert.equal(next.documents.length, 1);
  assert.deepEqual(next.selectedDocument, documentB);
  assert.equal(next.researchScope, "document");
});

test("cancelled deletion preserves candidate and state", () => {
  assert.equal(cancelDocumentDeletion(), null);
  assert.deepEqual(
    applyDocumentDeletionState(
      {
        documents: [documentA, documentB],
        selectedDocument: documentA,
        researchScope: "document",
        viewedDocument: {
          document: documentA,
          title: "A.pdf",
          url: "/a.pdf",
        },
        viewMode: "document",
        mobilePanel: "pdf",
      },
      "not-deleted",
    ).documents,
    [documentA, documentB],
  );
});

test("failed deletion request preserves document state", async () => {
  const fetchImpl = async () => ({
    ok: false,
    json: async () => ({ detail: "Deletion failed." }),
  });
  const result = await requestDocumentDeletion(
    "/api/documents/a",
    new AbortController().signal,
    fetchImpl,
  );
  assert.equal(result.ok, false);
  assert.deepEqual(result.data, { detail: "Deletion failed." });
});

test("deleting current open document closes viewer and resets context", () => {
  const next = applyDocumentDeletionState(
    {
      documents: [documentA, documentB],
      selectedDocument: documentA,
      researchScope: "document",
      viewedDocument: {
        document: documentA,
        title: "A.pdf",
        url: "/a.pdf",
      },
      viewMode: "document",
      mobilePanel: "pdf",
    },
    "a",
  );

  assert.deepEqual(next.documents, [documentB]);
  assert.equal(next.selectedDocument, null);
  assert.equal(next.researchScope, "global");
  assert.equal(next.viewedDocument, null);
  assert.equal(next.viewMode, "research");
  assert.equal(next.mobilePanel, "chat");
});

test("unrelated document remains intact", () => {
  const next = applyDocumentDeletionState(
    {
      documents: [documentA, documentB],
      selectedDocument: documentB,
      researchScope: "document",
      viewedDocument: {
        document: documentB,
        title: "B.pdf",
        url: "/b.pdf",
      },
      viewMode: "document",
      mobilePanel: "pdf",
    },
    "a",
  );
  assert.deepEqual(next.documents, [documentB]);
  assert.deepEqual(next.selectedDocument, documentB);
  assert.deepEqual(next.viewedDocument.document, documentB);
});
