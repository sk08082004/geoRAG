export type ResearchScope = "global" | "document";
export type DocumentIngestionStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed"
  | "unknown";

export interface DocumentStatusInfo {
  status: DocumentIngestionStatus;
  label: string;
  canAskFocusedResearch: boolean;
  message: string | null;
}

export interface ContextDocument {
  id: string;
  filename: string;
  version_id?: string;
  status?: unknown;
  [key: string]: unknown;
}

export function activateDocumentContext<T extends ContextDocument>(document: T): {
  selectedDocument: T;
  researchScope: "document";
};

export function getDocumentStatusInfo(
  status: unknown,
  errorMessage?: string | null,
): DocumentStatusInfo;

export function isExplicitDocumentReference(query: string): boolean;

export function buildAskPayload(
  query: string,
  limit: number,
  researchScope: ResearchScope,
  selectedDocument: ContextDocument | null,
): {
  query: string;
  limit: number;
  document_id: string | null;
  version_id: string | null;
};

export function getDocumentQuestionClarification(
  query: string,
  researchScope: ResearchScope,
  selectedDocument: ContextDocument | null,
): string | null;
