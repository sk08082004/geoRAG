"use client";

import type { MouseEvent, RefObject } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  FileText,
  Loader2,
  Menu,
  X,
} from "lucide-react";

type ViewedPdf = {
  title: string;
  url: string;
};

type PdfWorkspaceProps = {
  viewedDocument: ViewedPdf | null;
  pdfLoading: boolean;
  pdfError: string;
  pdfPageStatus: Record<number, "loading" | "failed">;
  pageNumber: number;
  pageCount: number;
  mobileWorkspaceTabsEnabled: boolean;
  mobilePanel: "pdf" | "chat";
  pdfScrollRef: RefObject<HTMLDivElement | null>;
  pdfPageRefs: RefObject<(HTMLDivElement | null)[]>;
  pdfCanvasRefs: RefObject<(HTMLCanvasElement | null)[]>;
  onOpenNavigation: (event: MouseEvent<HTMLButtonElement>) => void;
  onPreviousPage: () => void;
  onNextPage: () => void;
  onPageNumberChange: (value: string) => void;
  onCloseDocument: () => void;
  onRetryPage: (number: number) => void;
};

export default function PdfWorkspace({
  viewedDocument,
  pdfLoading,
  pdfError,
  pdfPageStatus,
  pageNumber,
  pageCount,
  mobileWorkspaceTabsEnabled,
  mobilePanel,
  pdfScrollRef,
  pdfPageRefs,
  pdfCanvasRefs,
  onOpenNavigation,
  onPreviousPage,
  onNextPage,
  onPageNumberChange,
  onCloseDocument,
  onRetryPage,
}: PdfWorkspaceProps) {
  return (
    <section
      id={mobileWorkspaceTabsEnabled ? "pdf-workspace-panel" : undefined}
      role={mobileWorkspaceTabsEnabled ? "tabpanel" : undefined}
      aria-labelledby={mobileWorkspaceTabsEnabled ? "pdf-workspace-tab" : undefined}
      tabIndex={mobileWorkspaceTabsEnabled ? 0 : undefined}
      className={`pdf-workspace ${mobilePanel === "pdf" ? "mobile-panel-active" : ""}`}
      aria-label="PDF workspace"
    >
      <header className="pdf-header">
        <button
          className="icon-button menu-button"
          aria-label="Open navigation"
          onClick={onOpenNavigation}
        >
          <Menu size={18} />
        </button>
        <div className="pdf-title">
          <FileText size={15} />
          <strong>{viewedDocument?.title || "PDF workspace"}</strong>
        </div>
        {viewedDocument && (
          <div className="pdf-controls">
            <button
              className="icon-button"
              aria-label="Previous PDF page"
              disabled={pageNumber <= 1}
              onClick={onPreviousPage}
            >
              <ChevronLeft size={16} />
            </button>
            <label className="page-control">
              <input
                type="number"
                min={1}
                max={pageCount || undefined}
                value={pageNumber}
                aria-label="PDF page number"
                onChange={(event) => onPageNumberChange(event.target.value)}
              />
              <span>/ {pageCount || "…"}</span>
            </label>
            <button
              className="icon-button"
              aria-label="Next PDF page"
              disabled={!pageCount || pageNumber >= pageCount}
              onClick={onNextPage}
            >
              <ChevronRight size={16} />
            </button>
            <button
              className="icon-button close-pdf"
              aria-label="Close PDF"
              onClick={onCloseDocument}
            >
              <X size={16} />
            </button>
          </div>
        )}
      </header>
      <div className="pdf-scroll" ref={pdfScrollRef}>
        {!viewedDocument ? (
          <div className="pdf-empty">
            <FileText size={23} />
            <strong>No document open</strong>
            <span>Choose View beside a document to read it here.</span>
          </div>
        ) : pdfLoading ? (
          <div className="pdf-message"><Loader2 className="spin" size={18} /> Loading PDF…</div>
        ) : pdfError ? (
          <div className="pdf-message pdf-error"><AlertCircle size={17} /> {pdfError}</div>
        ) : (
          <div className="pdf-pages">
            {Array.from({ length: pageCount }, (_, index) => (
              <div
                key={`${viewedDocument.url}-${index + 1}`}
                ref={(page) => {
                  pdfPageRefs.current[index] = page;
                }}
                className="pdf-page-slot"
                data-page={index + 1}
              >
                <canvas
                  ref={(canvas) => {
                    pdfCanvasRefs.current[index] = canvas;
                  }}
                  className="pdf-page"
                  aria-label={`PDF page ${index + 1}`}
                />
                {pdfPageStatus[index + 1] === "loading" && (
                  <div className="pdf-page-state" role="status">
                    <Loader2 className="spin" size={18} />
                    <span>Rendering page {index + 1}…</span>
                  </div>
                )}
                {pdfPageStatus[index + 1] === "failed" && (
                  <div className="pdf-page-state pdf-page-failure" role="alert">
                    <AlertCircle size={18} />
                    <span>Page {index + 1} could not be rendered.</span>
                    <button
                      className="document-retry"
                      aria-label={`Retry PDF page ${index + 1}`}
                      onClick={() => onRetryPage(index + 1)}
                    >
                      Retry page
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
