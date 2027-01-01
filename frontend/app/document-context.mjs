export function activateDocumentContext(document) {
  return {
    selectedDocument: document,
    researchScope: "document",
  };
}

export function getDocumentStatusInfo(status, errorMessage) {
  const normalizedStatus = [
    "pending",
    "processing",
    "completed",
    "failed",
  ].includes(status)
    ? status
    : "unknown";

  switch (normalizedStatus) {
    case "pending":
      return {
        status: normalizedStatus,
        label: "Waiting to start",
        canAskFocusedResearch: false,
        message: "Ingestion is waiting to start. Focused research will be available when indexing completes.",
      };
    case "processing":
      return {
        status: normalizedStatus,
        label: "Indexing…",
        canAskFocusedResearch: false,
        message: "Ingestion is in progress. Focused research will be available when indexing completes.",
      };
    case "completed":
      return {
        status: normalizedStatus,
        label: "Indexed",
        canAskFocusedResearch: true,
        message: null,
      };
    case "failed":
      return {
        status: normalizedStatus,
        label: "Indexing failed",
        canAskFocusedResearch: false,
        message: `Indexing failed${errorMessage ? `: ${errorMessage}` : "."} Retry indexing from the document library before asking questions.`,
      };
    default:
      return {
        status: normalizedStatus,
        label: "Status unavailable",
        canAskFocusedResearch: true,
        message: "Status unavailable. Focused research will be attempted.",
      };
  }
}

export function isExplicitDocumentReference(query) {
  return /\b(this|that)\s+(document|paper|pdf)\b/i.test(query)
    || /\b(the|my)\s+(current|selected)\s+(document|paper|pdf)\b/i.test(query);
}

export function buildAskPayload(query, limit, researchScope, selectedDocument) {
  if (researchScope === "document") {
    if (
      !selectedDocument
      || typeof selectedDocument.id !== "string"
      || !selectedDocument.id
      || typeof selectedDocument.version_id !== "string"
      || !selectedDocument.version_id
    ) {
      throw new Error(
        "A focused request requires a selected document and version.",
      );
    }

    return {
      query,
      limit,
      document_id: selectedDocument.id,
      version_id: selectedDocument.version_id,
    };
  }

  return {
    query,
    limit,
    document_id: null,
    version_id: null,
  };
}

export function getDocumentQuestionClarification(query, researchScope, selectedDocument) {
  if (!isExplicitDocumentReference(query)) {
    return null;
  }

  if (researchScope === "document") {
    return null;
  }

  if (selectedDocument) {
    return `This appears to refer to a specific selected document. Switch to Focused mode to restrict the answer to ${selectedDocument.filename}.`;
  }

  return "Please select a document from the library for this document-specific question, or explicitly ask a global research question.";
}
