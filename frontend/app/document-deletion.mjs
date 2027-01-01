export function cancelDocumentDeletion() {
  return null;
}

export function applyDocumentDeletionState(state, documentId) {
  const deletedOpenDocument =
    state.viewedDocument?.document?.id === documentId;
  const deletedSelectedDocument =
    state.selectedDocument?.id === documentId;

  return {
    documents: state.documents.filter(
      (document) => document.id !== documentId,
    ),
    selectedDocument: deletedSelectedDocument
      ? null
      : state.selectedDocument,
    researchScope:
      deletedSelectedDocument && state.researchScope === "document"
        ? "global"
        : state.researchScope,
    viewedDocument: deletedOpenDocument
      ? null
      : state.viewedDocument,
    viewMode:
      deletedOpenDocument
        ? "research"
        : state.viewMode,
    mobilePanel:
      deletedOpenDocument
        ? "chat"
        : state.mobilePanel,
  };
}

export async function requestDocumentDeletion(
  url,
  signal,
  fetchImpl = fetch,
) {
  const response = await fetchImpl(url, {
    method: "DELETE",
    signal,
  });
  const data = await response.json();
  return {
    ok: response.ok,
    data,
  };
}
