"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";

export function usePdfViewer(viewedPdfUrl: string | null) {
  const [pdfDocument, setPdfDocument] = useState<PDFDocumentProxy | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState("");
  const [pdfPageStatus, setPdfPageStatus] = useState<
    Record<number, "loading" | "failed">
  >({});
  const [pageNumber, setPageNumber] = useState(1);
  const [pageCount, setPageCount] = useState(0);
  const pdfScrollRef = useRef<HTMLDivElement>(null);
  const pdfPageRefs = useRef<(HTMLDivElement | null)[]>([]);
  const pdfCanvasRefs = useRef<(HTMLCanvasElement | null)[]>([]);
  const pdfObserverRef = useRef<IntersectionObserver | null>(null);

  useEffect(() => {
    if (!viewedPdfUrl) {
      setPdfDocument(null);
      setPdfLoading(false);
      setPageCount(0);
      setPageNumber(1);
      setPdfError("");
      setPdfPageStatus({});
      return;
    }

    let cancelled = false;
    const url = viewedPdfUrl.split("#", 1)[0];
    const requestedPage = Number(
      new URLSearchParams(viewedPdfUrl.split("#")[1] || "").get("page"),
    );
    let loadingTask: ReturnType<
      typeof import("pdfjs-dist").getDocument
    > | null = null;
    setPdfLoading(true);
    setPdfError("");
    setPdfPageStatus({});
    setPdfDocument(null);
    setPageCount(0);
    setPageNumber(1);

    void (async () => {
      try {
        const pdfjs = await import("pdfjs-dist");
        if (cancelled) return;
        pdfjs.GlobalWorkerOptions.workerSrc = new URL(
          "pdfjs-dist/build/pdf.worker.min.mjs",
          import.meta.url,
        ).toString();
        loadingTask = pdfjs.getDocument({ url });
        const document = await loadingTask.promise;
        if (cancelled) return;
        setPdfDocument(document);
        setPageCount(document.numPages);
        setPageNumber(
          Number.isInteger(requestedPage) && requestedPage > 0
            ? Math.min(requestedPage, document.numPages)
            : 1,
        );
      } catch (error) {
        if (
          cancelled ||
          (error instanceof Error &&
            error.name === "RenderingCancelledException")
        ) {
          return;
        }
        console.error("PDF loading failed:", error);
        setPdfError(
          error instanceof Error ? error.message : "Could not load this PDF.",
        );
      } finally {
        if (!cancelled) setPdfLoading(false);
      }
    })();

    return () => {
      cancelled = true;
      if (loadingTask) void loadingTask.destroy();
    };
  }, [viewedPdfUrl]);

  useEffect(() => {
    const scrollArea = pdfScrollRef.current;
    if (!pdfDocument || !scrollArea) return;
    let cancelled = false;
    const renderTasks = new Set<{ cancel: () => void }>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          observer.unobserve(entry.target);
          const number = Number(
            (entry.target as HTMLDivElement).dataset.page,
          );
          setPdfPageStatus((current) => ({ ...current, [number]: "loading" }));
          void (async () => {
            let renderTask: {
              cancel: () => void;
              promise: Promise<void>;
            } | null = null;
            try {
              const page = await pdfDocument.getPage(number);
              if (cancelled) return;

              const canvas = pdfCanvasRefs.current[number - 1];
              if (!canvas) throw new Error("The page canvas is unavailable.");
              const context = canvas.getContext("2d");
              if (!context) throw new Error("Could not prepare the page for rendering.");

              const sourceViewport = page.getViewport({ scale: 1 });
              const scale = Math.min(
                1.6,
                Math.max(0.5, (scrollArea.clientWidth - 36) / sourceViewport.width),
              );
              const viewport = page.getViewport({ scale });
              const pixelRatio = window.devicePixelRatio || 1;
              canvas.width = Math.floor(viewport.width * pixelRatio);
              canvas.height = Math.floor(viewport.height * pixelRatio);
              canvas.style.width = `${viewport.width}px`;
              canvas.style.height = `${viewport.height}px`;
              renderTask = page.render({
                canvas,
                canvasContext: context,
                viewport,
                transform:
                  pixelRatio === 1
                    ? undefined
                    : [pixelRatio, 0, 0, pixelRatio, 0, 0],
              });
              renderTasks.add(renderTask);
              await renderTask.promise;
              if (cancelled) return;
              canvas.style.visibility = "visible";
              canvas.parentElement?.style.setProperty("min-height", "0");
              setPdfPageStatus((current) => {
                if (!(number in current)) return current;
                const next = { ...current };
                delete next[number];
                return next;
              });
            } catch (error) {
              if (
                cancelled ||
                (error instanceof Error &&
                  error.name === "RenderingCancelledException")
              ) {
                return;
              }
              console.error(`PDF page ${number} rendering failed:`, error);
              setPdfPageStatus((current) => ({ ...current, [number]: "failed" }));
            } finally {
              if (renderTask) renderTasks.delete(renderTask);
            }
          })();
        }
      },
      { root: scrollArea, rootMargin: "700px 0px" },
    );
    pdfObserverRef.current = observer;

    for (const page of pdfPageRefs.current) {
      if (page) observer.observe(page);
    }

    return () => {
      cancelled = true;
      observer.disconnect();
      if (pdfObserverRef.current === observer) pdfObserverRef.current = null;
      for (const task of renderTasks) task.cancel();
    };
  }, [pdfDocument]);

  useEffect(() => {
    if (!pdfDocument || !pageNumber) return;
    pdfCanvasRefs.current[pageNumber - 1]?.scrollIntoView({
      behavior: "auto",
      block: "start",
    });
  }, [pdfDocument, pageNumber]);

  const previousPage = useCallback(() => {
    setPageNumber((page) => Math.max(1, page - 1));
  }, []);

  const nextPage = useCallback(() => {
    setPageNumber((page) => Math.min(pageCount, page + 1));
  }, [pageCount]);

  const changePage = useCallback((value: string) => {
    const page = Number(value);
    if (Number.isInteger(page) && page > 0) {
      setPageNumber(pageCount ? Math.min(page, pageCount) : page);
    }
  }, [pageCount]);

  const retryPage = useCallback((number: number) => {
    const slot = pdfPageRefs.current[number - 1];
    const canvas = pdfCanvasRefs.current[number - 1];
    const observer = pdfObserverRef.current;
    if (!pdfDocument || !slot || !canvas || !observer) return;

    canvas.style.visibility = "hidden";
    canvas.parentElement?.style.removeProperty("min-height");
    setPdfPageStatus((current) => ({ ...current, [number]: "loading" }));
    observer.observe(slot);
  }, [pdfDocument]);

  return {
    pdfLoading,
    pdfError,
    pdfPageStatus,
    pageNumber,
    pageCount,
    pdfScrollRef,
    pdfPageRefs,
    pdfCanvasRefs,
    previousPage,
    nextPage,
    changePage,
    retryPage,
  };
}
