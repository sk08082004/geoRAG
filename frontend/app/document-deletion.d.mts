export type DeletionState<TDocument, TViewedDocument> = {
  documents: TDocument[];
  selectedDocument: TDocument | null;
  researchScope: "global" | "document";
  viewedDocument: TViewedDocument | null;
  viewMode: "research" | "document";
  mobilePanel: "pdf" | "chat";
};

export function cancelDocumentDeletion(): null;

export function applyDocumentDeletionState<
  TDocument extends { id: string },
  TViewedDocument extends {
    document: TDocument | null;
  },
>(
  state: DeletionState<TDocument, TViewedDocument>,
  documentId: string,
): {
  documents: TDocument[];
  selectedDocument: TDocument | null;
  researchScope: "global" | "document";
  viewedDocument: TViewedDocument | null;
  viewMode: "research" | "document";
  mobilePanel: "pdf" | "chat";
};

export function requestDocumentDeletion(
  url: string,
  signal: AbortSignal,
  fetchImpl?: typeof fetch,
): Promise<{ ok: boolean; data: unknown }>;
