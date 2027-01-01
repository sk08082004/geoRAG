"use client";

import type { RefObject } from "react";
import {
  Eye,
  FileText,
  Globe2,
  Library,
  Plus,
  RefreshCw,
  Shield,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { getDocumentStatusInfo } from "../document-context.mjs";

export type DocumentSidebarDocument = {
  id: string;
  filename: string;
  title: string;
  page_count: number;
  size_bytes: number;
  uploaded_at: string;
  extracted_characters: number;
  version_id?: string;
  version_number?: number;
  job_id?: string | null;
  status?: unknown;
  stage?: string;
  error_message?: string | null;
};

type DocumentSidebarProps = {
  sidebarRef: RefObject<HTMLElement | null>;
  libraryRef: RefObject<HTMLDivElement | null>;
  mobileNavigationOpen: boolean;
  isMobileViewport: boolean;
  sidebarOpen: boolean;
  documents: DocumentSidebarDocument[];
  selectedDocument: DocumentSidebarDocument | null;
  researchScope: "global" | "document";
  hasLoadedDocuments: boolean;
  loadingDocuments: boolean;
  libraryError: string;
  uploading: boolean;
  uploadProgress: number;
  retryingDocumentId: string;
  health: "checking" | "online" | "offline" | "unknown";
  onCloseSidebar: () => void;
  onBackdropClose: () => void;
  onStartNewResearch: () => void;
  onChooseGlobal: () => void;
  onScrollLibrary: () => void;
  onLoadDocuments: () => void;
  onUploadClick: () => void;
  onSelectDocument: (document: DocumentSidebarDocument) => void;
  onRetryIngestion: (document: DocumentSidebarDocument) => void;
  onOpenDocument: (document: DocumentSidebarDocument) => void;
  deleteCandidate: DocumentSidebarDocument | null;
  deletingDocumentId: string;
  onRequestDelete: (document: DocumentSidebarDocument) => void;
  onCancelDelete: () => void;
  onConfirmDelete: () => void;
};

function formatSize(bytes: number) {
  return bytes < 1024 * 1024
    ? `${(bytes / 1024).toFixed(1)} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function DocumentSidebar({
  sidebarRef,
  libraryRef,
  mobileNavigationOpen,
  isMobileViewport,
  sidebarOpen,
  documents,
  selectedDocument,
  researchScope,
  hasLoadedDocuments,
  loadingDocuments,
  libraryError,
  uploading,
  uploadProgress,
  retryingDocumentId,
  health,
  onCloseSidebar,
  onBackdropClose,
  onStartNewResearch,
  onChooseGlobal,
  onScrollLibrary,
  onLoadDocuments,
  onUploadClick,
  onSelectDocument,
  onRetryIngestion,
  onOpenDocument,
  deleteCandidate,
  deletingDocumentId,
  onRequestDelete,
  onCancelDelete,
  onConfirmDelete,
}: DocumentSidebarProps) {
  return (
    <>
      {mobileNavigationOpen && (
        <button
          className="sidebar-backdrop"
          type="button"
          aria-hidden="true"
          tabIndex={-1}
          onClick={onBackdropClose}
        />
      )}

      <aside
        ref={sidebarRef}
        className={`sidebar ${mobileNavigationOpen ? "sidebar-open" : ""}`}
        role={mobileNavigationOpen ? "dialog" : undefined}
        aria-modal={mobileNavigationOpen ? true : undefined}
        aria-label={mobileNavigationOpen ? "Research navigation" : undefined}
        aria-hidden={isMobileViewport && !sidebarOpen}
        inert={isMobileViewport && !sidebarOpen}
      >
        <div className="brand">
          <span className="brand-mark"><Shield size={17} /></span>
          <span>geo<span className="brand-accent">RAG</span></span>
          <button
            className="icon-button sidebar-close"
            aria-label="Close navigation"
            onClick={onCloseSidebar}
          >
            <X size={17} />
          </button>
        </div>

        <button className="new-research" onClick={onStartNewResearch}>
          <Plus size={16} />
          New research
        </button>

        <nav className="sidebar-nav" aria-label="Research navigation">
          <button
            className={`nav-link ${researchScope === "global" ? "active" : ""}`}
            onClick={onChooseGlobal}
          >
            <Globe2 size={16} />
            Global research
          </button>
          <button
            className="nav-link"
            onClick={onScrollLibrary}
          >
            <Library size={16} />
            Document library
            <span className="document-count">{documents.length}</span>
          </button>
        </nav>

        <div className="library-section" ref={libraryRef}>
          <div className="section-heading">
            <span>DOCUMENTS</span>
            <div className="library-actions">
              <button
                className="icon-button"
                aria-label="Refresh document library"
                disabled={loadingDocuments}
                onClick={onLoadDocuments}
              >
                <RefreshCw size={14} />
              </button>
              <button
                className="icon-button"
                aria-label="Upload a PDF"
                disabled={uploading}
                onClick={onUploadClick}
              >
                <Upload size={15} />
              </button>
            </div>
          </div>
          {loadingDocuments && (
            <p className="library-note" role="status">
              {hasLoadedDocuments
                ? "Refreshing document library…"
                : "Loading document library…"}
            </p>
          )}
          {libraryError && (
            <p className="inline-error" role="alert">{libraryError}</p>
          )}
          {hasLoadedDocuments && documents.length === 0 && (
            <p className="library-note" role="status">
              {!loadingDocuments && !libraryError && "Library loaded successfully. "}
              Your uploaded PDFs will appear here.
            </p>
          )}
          {hasLoadedDocuments && documents.length > 0 && !loadingDocuments && !libraryError && (
            <p className="library-note" role="status">
              Library loaded successfully · {documents.length}{" "}
              {documents.length === 1 ? "document." : "documents."}
            </p>
          )}
          {hasLoadedDocuments && documents.length > 0 && (
            <div className="document-list">
              {documents.map((document) => (
                <div
                  key={document.id}
                  className={`document-row ${selectedDocument?.id === document.id ? "selected" : ""}`}
                >
                  <button
                    className="document-select"
                    onClick={() => onSelectDocument(document)}
                    title={`${document.filename} — select for focused research`}
                  >
                    <FileText size={15} />
                    <span>
                      <strong>{document.filename}</strong>
                      <small>
                        {document.page_count} pages · {formatSize(document.size_bytes)} · {
                          getDocumentStatusInfo(document.status).label
                        }
                      </small>
                      {document.status === "failed" && document.error_message && (
                        <small className="document-error" title={document.error_message}>
                          {document.error_message}
                        </small>
                      )}
                    </span>
                  </button>
                  {document.status === "failed" && (
                    <button
                      className="document-retry"
                      disabled={retryingDocumentId === document.id}
                      onClick={() => onRetryIngestion(document)}
                      title={document.error_message || "Retry document indexing"}
                    >
                      {retryingDocumentId === document.id ? "Retrying…" : "Retry"}
                    </button>
                  )}
                  <button
                    className="icon-button preview-button"
                    aria-label={`Preview ${document.filename}`}
                    onClick={() => onOpenDocument(document)}
                  >
                    <Eye size={15} />
                  </button>
                  <button
                    className="icon-button document-delete"
                    aria-label={`Delete ${document.filename}`}
                    title={`Delete ${document.filename}`}
                    disabled={deletingDocumentId === document.id}
                    onClick={(event) => {
                      event.stopPropagation();
                      onRequestDelete(document);
                    }}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
            </div>
          )}
          {uploading && (
            <div className="upload-progress" aria-live="polite">
              <span>Uploading PDF · {uploadProgress}%</span>
              <progress max="100" value={uploadProgress} />
            </div>
          )}
        </div>

        <div className="sidebar-footer">
          <span className={`status-dot ${health}`} />
          {health === "online"
            ? "Research API connected"
            : health === "offline"
              ? "Research API unavailable"
              : health === "unknown"
                ? "API health status unknown"
                : "Checking research API…"}
        </div>
      </aside>
      {deleteCandidate && (
        <>
          <button
            className="delete-confirm-backdrop"
            type="button"
            aria-hidden="true"
            tabIndex={-1}
            onClick={onCancelDelete}
          />
          <div
            className="delete-confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-document-title"
            aria-describedby="delete-document-warning"
            onKeyDown={(event) => {
              if (event.key === "Escape") onCancelDelete();
            }}
          >
            <strong id="delete-document-title">Delete document?</strong>
            <p id="delete-document-warning">
              Delete <b>{deleteCandidate.filename}</b> from the geoRAG library?
              This removes its document metadata, versions, extracted chunks,
              vectors and stored PDF.
            </p>
            <div className="delete-confirm-actions">
              <button
                type="button"
                className="delete-cancel"
                autoFocus
                disabled={deletingDocumentId === deleteCandidate.id}
                onClick={onCancelDelete}
              >
                Cancel
              </button>
              <button
                type="button"
                className="delete-confirm"
                disabled={deletingDocumentId === deleteCandidate.id}
                onClick={onConfirmDelete}
              >
                {deletingDocumentId === deleteCandidate.id
                  ? "Deleting…"
                  : "Delete"}
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );
}
