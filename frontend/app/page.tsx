"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type {
  ChangeEvent,
  FormEvent,
  KeyboardEvent as ReactKeyboardEvent,
  MouseEvent,
} from "react";
import DocumentSidebar from "./components/DocumentSidebar";
import PdfWorkspace from "./components/PdfWorkspace";
import ResearchPanel from "./components/ResearchPanel";
import { usePdfViewer } from "./hooks/usePdfViewer";
import {
  activateDocumentContext,
  buildAskPayload,
  getDocumentStatusInfo,
  getDocumentQuestionClarification,
} from "./document-context.mjs";
import {
  applyDocumentDeletionState,
  requestDocumentDeletion,
} from "./document-deletion.mjs";
import {
  applyResearchStreamEvent,
  createRequestGuard,
  createSseParser,
  parseSseJson,
} from "./research-stream.mjs";

type Document = {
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

type Source = {
  source_id: string;
  document_id: string | null;
  document_title: string | null;
  version_id: string | null;
  version_number: number | null;
  original_filename: string | null;
  chunk_id: string | null;
  chunk_index: number | null;
  start_page: number | null;
  end_page: number | null;
  reranker_score: number | null;
  text: string | null;
  pdf_url: string | null;
  page_url: string | null;
};

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  streaming?: boolean;
};

type ViewedDocument = {
  document: Document | null;
  title: string;
  url: string;
};

const API = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
const MAX_FILE_SIZE = 20 * 1024 * 1024;
const DOCUMENTS_REQUEST_TIMEOUT_MS = 30_000;
const QUESTION_REQUEST_TIMEOUT_MS = 60_000;
const UPLOAD_REQUEST_TIMEOUT_MS = 120_000;

function isDocument(value: unknown): value is Document {
  if (typeof value !== "object" || value === null) return false;
  const document = value as Record<string, unknown>;
  return (
    typeof document.id === "string" &&
    typeof document.filename === "string" &&
    typeof document.title === "string" &&
    typeof document.page_count === "number" &&
    typeof document.size_bytes === "number" &&
    typeof document.uploaded_at === "string" &&
    typeof document.extracted_characters === "number" &&
    (typeof document.version_id === "string" ||
      document.version_id === undefined) &&
    (typeof document.version_number === "number" ||
      document.version_number === undefined) &&
    (typeof document.job_id === "string" ||
      document.job_id === null ||
      document.job_id === undefined) &&
    (typeof document.stage === "string" ||
      document.stage === undefined) &&
    (typeof document.error_message === "string" ||
      document.error_message === null ||
      document.error_message === undefined)
  );
}

function isSource(value: unknown): value is Source {
  if (typeof value !== "object" || value === null) return false;
  const source = value as Record<string, unknown>;
  return (
    typeof source.source_id === "string" &&
    (typeof source.document_id === "string" || source.document_id === null) &&
    (typeof source.document_title === "string" || source.document_title === null) &&
    (typeof source.version_id === "string" || source.version_id === null) &&
    (typeof source.version_number === "number" || source.version_number === null) &&
    (typeof source.original_filename === "string" || source.original_filename === null) &&
    (typeof source.chunk_id === "string" || source.chunk_id === null) &&
    (typeof source.chunk_index === "number" || source.chunk_index === null) &&
    (typeof source.start_page === "number" || source.start_page === null) &&
    (typeof source.end_page === "number" || source.end_page === null) &&
    (typeof source.reranker_score === "number" ||
      source.reranker_score === null) &&
    (typeof source.text === "string" || source.text === null) &&
    (typeof source.pdf_url === "string" || source.pdf_url === null) &&
    (typeof source.page_url === "string" || source.page_url === null)
  );
}

function responseDetail(value: unknown, fallback: string) {
  if (
    typeof value === "object" &&
    value !== null &&
    "detail" in value &&
    typeof value.detail === "string"
  ) {
    return value.detail;
  }
  return fallback;
}

function apiUrl(path: string) {
  return `${API.replace(/\/$/, "")}${path}`;
}

export default function Home() {
  const [health, setHealth] = useState<
    "checking" | "online" | "offline" | "unknown"
  >("checking");
  const [documents, setDocuments] = useState<Document[]>([]);
  const [hasLoadedDocuments, setHasLoadedDocuments] = useState(false);
  const [selectedDocument, setSelectedDocument] = useState<Document | null>(null);
  const [researchScope, setResearchScope] = useState<"global" | "document">("global");
  const [scopeError, setScopeError] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState("");
  const [uploadSuccess, setUploadSuccess] = useState("");
  const [retryingDocumentId, setRetryingDocumentId] = useState("");
  const [deleteCandidate, setDeleteCandidate] =
    useState<Document | null>(null);
  const [deletingDocumentId, setDeletingDocumentId] = useState("");
  const [libraryError, setLibraryError] = useState("");
  const [loadingDocuments, setLoadingDocuments] = useState(true);
  const [viewMode, setViewMode] = useState<"research" | "document">("research");
  const [viewedDocument, setViewedDocument] = useState<ViewedDocument | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(false);
  const [mobilePanel, setMobilePanel] = useState<"pdf" | "chat">("chat");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const mobilePanelTabRefs = useRef<{
    pdf: HTMLButtonElement | null;
    chat: HTMLButtonElement | null;
  }>({ pdf: null, chat: null });
  const sidebarRef = useRef<HTMLElement>(null);
  const menuTriggerRef = useRef<HTMLButtonElement>(null);
  const mobileNavigationWasOpenRef = useRef(false);
  const documentRequestIdRef = useRef(0);
  const requestGuardRef = useRef(createRequestGuard());
  const activeControllerRef = useRef<AbortController | null>(null);
  const activeAssistantIdRef = useRef<string | null>(null);
  const conversationRef = useRef<HTMLDivElement>(null);
  const libraryRef = useRef<HTMLDivElement>(null);
  const mobileNavigationOpen = isMobileViewport && sidebarOpen;
  const mobileWorkspaceTabsEnabled =
    isMobileViewport && viewMode === "document";
  const {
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
  } = usePdfViewer(viewedDocument?.url ?? null);

  const openMobileNavigation = (event: MouseEvent<HTMLButtonElement>) => {
    menuTriggerRef.current = event.currentTarget;
    setSidebarOpen(true);
  };

  const handleWorkspaceTabKeyDown = (
    event: ReactKeyboardEvent<HTMLButtonElement>,
    currentPanel: "pdf" | "chat",
  ) => {
    let nextPanel: "pdf" | "chat";
    if (event.key === "Home") {
      nextPanel = "pdf";
    } else if (event.key === "End") {
      nextPanel = "chat";
    } else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      nextPanel = currentPanel === "pdf" ? "chat" : "pdf";
    } else {
      return;
    }

    event.preventDefault();
    setMobilePanel(nextPanel);
    mobilePanelTabRefs.current[nextPanel]?.focus();
  };

  const loadDocuments = useCallback(async (showLoading = true) => {
    const requestId = ++documentRequestIdRef.current;
    if (showLoading) setLoadingDocuments(true);
    if (showLoading) setLibraryError("");

    try {
      const response = await fetch(apiUrl("/api/documents"), {
        signal: AbortSignal.timeout(DOCUMENTS_REQUEST_TIMEOUT_MS),
      });
      if (!response.ok) {
        throw new Error(
          response.status >= 500
            ? "The document library could not be loaded. Check backend database connectivity and try again."
            : "Could not load documents.",
        );
      }

      const data: unknown = await response.json();
      if (
        typeof data !== "object" ||
        data === null ||
        !("documents" in data) ||
        !Array.isArray(data.documents)
      ) {
        throw new Error("The document library returned an invalid response.");
      }

      if (!data.documents.every(isDocument)) {
        throw new Error("The document library contains invalid document details.");
      }

      if (requestId !== documentRequestIdRef.current) return;

      const list: Document[] = data.documents;
      setDocuments(list);
      setHasLoadedDocuments(true);
      setSelectedDocument((current) =>
        current ? list.find((document) => document.id === current.id) ?? null : null,
      );
      setLibraryError("");
    } catch (error) {
      if (requestId !== documentRequestIdRef.current) return;

      console.error("Document loading failed:", error);
      setLibraryError(
        error instanceof DOMException && error.name === "TimeoutError"
          ? "Loading the document library timed out. Check the backend database connection and try again."
          : error instanceof TypeError
            ? "Could not reach the document library. Check the backend connection and try again."
            : error instanceof Error
              ? error.message
              : "Could not load the document library.",
      );
    } finally {
      if (requestId === documentRequestIdRef.current) setLoadingDocuments(false);
    }
  }, []);

  useEffect(() => {
    fetch(apiUrl("/api/health"), {
      signal: AbortSignal.timeout(DOCUMENTS_REQUEST_TIMEOUT_MS),
    })
      .then((response) => {
        if (!response.ok) throw new Error("API unavailable");
        return response.json();
      })
      .then((data: { status?: string }) => {
        setHealth(data.status === "ok" ? "online" : "unknown");
      })
      .catch(() => setHealth("offline"));

    void loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    const mobileViewport = window.matchMedia("(max-width: 900px)");
    const updateViewport = () => {
      setIsMobileViewport(mobileViewport.matches);
      if (!mobileViewport.matches) setSidebarOpen(false);
    };

    updateViewport();
    mobileViewport.addEventListener("change", updateViewport);
    return () => mobileViewport.removeEventListener("change", updateViewport);
  }, []);

  useEffect(() => {
    if (mobileNavigationOpen) {
      mobileNavigationWasOpenRef.current = true;
      sidebarRef.current?.querySelector<HTMLButtonElement>(".sidebar-close")?.focus();
      return;
    }

    if (mobileNavigationWasOpenRef.current) {
      mobileNavigationWasOpenRef.current = false;
      const trigger = menuTriggerRef.current;
      const visibleTrigger =
        trigger?.isConnected && trigger.getClientRects().length > 0
          ? trigger
          : Array.from(document.querySelectorAll<HTMLButtonElement>(".menu-button"))
              .find((button) => button.getClientRects().length > 0);

      if (visibleTrigger) {
        visibleTrigger.focus();
      } else if (!isMobileViewport) {
        sidebarRef.current
          ?.querySelector<HTMLButtonElement>(".sidebar-nav button:not([disabled])")
          ?.focus();
      }
    }
  }, [isMobileViewport, mobileNavigationOpen]);

  useEffect(() => {
    if (!mobileNavigationOpen) return;

    const handleNavigationKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setSidebarOpen(false);
        return;
      }

      if (event.key !== "Tab") return;

      const sidebar = sidebarRef.current;
      if (!sidebar) return;

      const focusableElements = Array.from(
        sidebar.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((element) => element.getClientRects().length > 0);
      const firstElement = focusableElements[0];
      const lastElement = focusableElements[focusableElements.length - 1];
      const activeElement = document.activeElement;

      if (!firstElement || !lastElement) {
        event.preventDefault();
      } else if (
        event.shiftKey &&
        (activeElement === firstElement || !sidebar.contains(activeElement))
      ) {
        event.preventDefault();
        lastElement.focus();
      } else if (
        !event.shiftKey &&
        (activeElement === lastElement || !sidebar.contains(activeElement))
      ) {
        event.preventDefault();
        firstElement.focus();
      }
    };

    document.addEventListener("keydown", handleNavigationKeyDown);
    return () => document.removeEventListener("keydown", handleNavigationKeyDown);
  }, [mobileNavigationOpen]);

  useEffect(() => {
    if (!documents.some((document) =>
      document.status === "processing" || document.status === "pending"
    )) {
      return;
    }

    const timer = window.setInterval(() => {
      void loadDocuments(false);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [documents, loadDocuments]);

  useEffect(() => {
    if (conversationRef.current) {
      conversationRef.current.scrollTop = conversationRef.current.scrollHeight;
    }
  }, [messages, asking]);

  function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    setUploadError("");
    setUploadSuccess("");

    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setUploadError("Please select a PDF file.");
      return;
    }
    if (file.size > MAX_FILE_SIZE) {
      setUploadError("Maximum PDF size is 20 MB.");
      return;
    }

    const body = new FormData();
    body.append("file", file);
    const request = new XMLHttpRequest();
    request.open("POST", apiUrl("/api/documents/upload"));
    request.timeout = UPLOAD_REQUEST_TIMEOUT_MS;
    request.upload.onprogress = (progress) => {
      if (progress.lengthComputable) {
        setUploadProgress(Math.round((progress.loaded / progress.total) * 100));
      }
    };

    setUploading(true);
    setUploadProgress(0);
    request.onload = () => {
      let data: unknown;
      try {
        data = JSON.parse(request.responseText);
      } catch {
        setUploadError("The upload returned an invalid response.");
        setUploading(false);
        return;
      }

      if (request.status < 200 || request.status >= 300) {
        const detail =
          typeof data === "object" &&
            data !== null &&
            "detail" in data &&
            typeof data.detail === "string"
            ? data.detail
            : "PDF upload failed.";
        setUploadError(detail);
        setUploading(false);
        return;
      }

      if (!isDocument(data)) {
        setUploadError("The upload returned incomplete document details.");
        setUploading(false);
        return;
      }

      setUploadSuccess(
        data.status === "completed"
          ? `${data.filename} is already indexed and ready.`
          : `${data.filename} was uploaded. Indexing is in progress.`,
      );
      setUploading(false);
      void loadDocuments();
    };
    request.onerror = () => {
      setUploadError("Upload failed. Check the API connection and try again.");
      setUploading(false);
    };
    request.ontimeout = () => {
      setUploadError("Upload timed out. Check the API connection and try again.");
      setUploading(false);
    };
    request.send(body);
  }

  async function retryIngestion(document: Document) {
    setRetryingDocumentId(document.id);
    setUploadError("");
    setUploadSuccess(`Retrying indexing for ${document.filename}…`);
    try {
      const response = await fetch(
        apiUrl(`/api/documents/${document.id}/ingest`),
        {
          method: "POST",
          signal: AbortSignal.timeout(QUESTION_REQUEST_TIMEOUT_MS),
        },
      );
      const data: unknown = await response.json();
      if (!response.ok) {
        throw new Error(responseDetail(data, "Could not retry document indexing."));
      }

      setUploadSuccess(`${document.filename} is indexed and ready.`);
      await loadDocuments(false);
    } catch (error) {
      setUploadError(
        error instanceof Error ? error.message : "Could not retry document indexing.",
      );
      await loadDocuments(false);
    } finally {
      setRetryingDocumentId("");
    }
  }

  async function deleteDocument() {
    const document = deleteCandidate;
    if (!document || deletingDocumentId) return;
    setDeletingDocumentId(document.id);
    setUploadError("");
    try {
      const result = await requestDocumentDeletion(
        apiUrl(`/api/documents/${document.id}`),
        AbortSignal.timeout(DOCUMENTS_REQUEST_TIMEOUT_MS),
      );
      if (!result.ok) {
        throw new Error(
          responseDetail(result.data, "Could not delete the document."),
        );
      }
      const nextState = applyDocumentDeletionState(
        {
          documents,
          selectedDocument,
          researchScope,
          viewedDocument,
          viewMode,
          mobilePanel,
        },
        document.id,
      );
      setDocuments(nextState.documents);
      setSelectedDocument(nextState.selectedDocument);
      setResearchScope(nextState.researchScope);
      setViewedDocument(nextState.viewedDocument);
      setViewMode(nextState.viewMode);
      setMobilePanel(nextState.mobilePanel);
      setScopeError("");
      setDeleteCandidate(null);
      setUploadSuccess(
        `${document.filename} was deleted from the geoRAG library.`,
      );
      await loadDocuments(false);
    } catch (error) {
      setUploadError(
        error instanceof Error
          ? error.message
          : "Could not delete the document.",
      );
    } finally {
      setDeletingDocumentId("");
    }
  }

  async function sendQuestion(event?: FormEvent) {
    event?.preventDefault();
    const query = question.trim();
    const clarification = getDocumentQuestionClarification(
      query,
      researchScope,
      selectedDocument,
    );
    if (clarification) {
      setQuestion("");
      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "user", content: query },
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: clarification,
          sources: [],
        },
      ]);
      return;
    }

    if (
      !query ||
      asking ||
      health !== "online" ||
      (researchScope === "document" && !selectedDocument)
    ) {
      if (researchScope === "document" && !selectedDocument) {
        setScopeError("Select a document in the library before using focused research.");
      }
      return;
    }

    if (researchScope === "document" && selectedDocument) {
      const statusInfo = getDocumentStatusInfo(
        selectedDocument.status,
        selectedDocument.error_message,
      );
      if (!statusInfo.canAskFocusedResearch) {
        const detail = statusInfo.message ?? statusInfo.label;
        setQuestion("");
        setMessages((current) => [
          ...current,
          { id: crypto.randomUUID(), role: "user", content: query },
          { id: crypto.randomUUID(), role: "assistant", content: detail, sources: [] },
        ]);
        return;
      }
    }

    setQuestion("");
    setUploadError("");
    setUploadSuccess("");
    const userMessageId = crypto.randomUUID();
    const assistantMessageId = crypto.randomUUID();
    const requestId = requestGuardRef.current.begin();
    const controller = new AbortController();
    activeControllerRef.current = controller;
    activeAssistantIdRef.current = assistantMessageId;
    setMessages((current) => [
      ...current,
      { id: userMessageId, role: "user", content: query },
      {
        id: assistantMessageId,
        role: "assistant",
        content: "",
        sources: [],
        streaming: true,
      },
    ]);
    setAsking(true);

    try {
      const payload = buildAskPayload(
        query,
        5,
        researchScope,
        selectedDocument,
      );
      const response = await fetch(apiUrl("/api/ask/stream"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: controller.signal,
      });
      if (!response.ok) {
        const data: unknown = await response.json();
        throw new Error(responseDetail(data, "Question answering failed."));
      }
      if (!response.body) {
        throw new Error("The research stream was unavailable.");
      }

      const reader = response.body.getReader();
      const parser = createSseParser();
      let doneReceived = false;
      let streamFailed = false;

      const applyEvent = (event: {
        type: string;
        data: string;
      }) => {
        if (!requestGuardRef.current.isCurrent(requestId)) return;
        if (streamFailed) return;
        let data: unknown;
        try {
          data = parseSseJson(event);
        } catch (error) {
          const errorMessage =
            error instanceof Error
              ? error.message
              : "The research stream returned malformed event data.";
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantMessageId
                ? {
                    ...item,
                    content: `I couldn't complete your request: ${errorMessage}`,
                    streaming: false,
                  }
                : item,
            ),
          );
          streamFailed = true;
          doneReceived = true;
          return;
        }

        if (event.type === "sources") {
          if (
            typeof data !== "object"
            || data === null
            || !("sources" in data)
            || !Array.isArray(data.sources)
            || !data.sources.every(isSource)
          ) {
            setMessages((current) =>
              current.map((message) =>
                message.id === assistantMessageId
                  ? {
                      ...message,
                      content:
                        "I couldn't complete your request: The sources event contained invalid source metadata.",
                      streaming: false,
                    }
                  : message,
              ),
            );
            streamFailed = true;
            doneReceived = true;
            return;
          }
        }

        if (
          event.type === "done"
          && (
            typeof data !== "object"
            || data === null
            || !("answer" in data)
            || typeof data.answer !== "string"
            || !("sources" in data)
            || !Array.isArray(data.sources)
            || !data.sources.every(isSource)
          )
        ) {
          setMessages((current) =>
            current.map((message) =>
              message.id === assistantMessageId
                ? {
                    ...message,
                    content:
                      "I couldn't complete your request: The done event contained invalid final data.",
                    streaming: false,
                  }
                : message,
            ),
          );
          streamFailed = true;
          doneReceived = true;
          return;
        }

        setMessages((current) =>
          current.map((message) =>
            message.id === assistantMessageId
              ? applyResearchStreamEvent(message, event.type, data)
              : message,
          ),
        );

        if (event.type === "done") doneReceived = true;
        if (event.type === "error") doneReceived = true;
      };

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        for (const event of parser.feed(value)) applyEvent(event);
      }

      for (const event of parser.finish()) applyEvent(event);

      if (
        requestGuardRef.current.isCurrent(requestId)
        && !doneReceived
      ) {
        setMessages((current) =>
          current.map((message) =>
            message.id === assistantMessageId
              ? {
                  ...message,
                  content:
                    "I couldn't complete your request: The research stream ended before completion.",
                  streaming: false,
                }
              : message,
          ),
        );
      }
    } catch (error) {
      if (!requestGuardRef.current.isCurrent(requestId)) return;
      const message =
        error instanceof Error ? error.message : "Something went wrong.";
      setMessages((current) =>
        current.map((item) =>
          item.id === assistantMessageId
            ? {
                ...item,
                content: `I couldn't complete your request: ${message}`,
                streaming: false,
              }
            : item,
        ),
      );
    } finally {
      if (requestGuardRef.current.isCurrent(requestId)) {
        activeControllerRef.current = null;
        activeAssistantIdRef.current = null;
        setAsking(false);
      }
    }
  }

  function stopGeneration() {
    const controller = activeControllerRef.current;
    const assistantId = activeAssistantIdRef.current;
    if (!controller) return;
    requestGuardRef.current.cancel();
    activeControllerRef.current = null;
    activeAssistantIdRef.current = null;
    controller.abort();
    setAsking(false);
    if (assistantId) {
      setMessages((current) =>
        current.map((message) =>
          message.id === assistantId
            ? { ...message, streaming: false }
            : message,
        ),
      );
    }
  }

  function openDocument(document: Document) {
    const context = activateDocumentContext(document);
    setSelectedDocument(context.selectedDocument);
    setResearchScope(context.researchScope);
    setScopeError("");
    setViewedDocument({
      document,
      title: document.filename,
      url: apiUrl(
        document.version_id
          ? `/api/documents/${document.id}/versions/${document.version_id}/file`
          : `/api/documents/${document.id}/file`,
      ),
    });
    setViewMode("document");
    setMobilePanel("pdf");
    setSidebarOpen(false);
  }

  function openCitation(source: Source) {
    const path = source.page_url || source.pdf_url;
    if (!path) return;
    const document = documents.find(
      (item) => item.id === source.document_id,
    ) ?? null;
    const citationDocument = document
      ? {
          ...document,
          version_id: source.version_id ?? document.version_id,
          version_number: source.version_number ?? document.version_number,
        }
      : null;
    if (citationDocument) {
      const context = activateDocumentContext(citationDocument);
      setSelectedDocument(context.selectedDocument);
      setResearchScope(context.researchScope);
      setScopeError("");
    }
    setViewedDocument({
      document: citationDocument,
      title:
        source.original_filename ||
        source.document_title ||
        document?.filename ||
        "Source document",
      url: apiUrl(path),
    });
    setViewMode("document");
    setMobilePanel("pdf");
  }

  function closeDocumentWorkspace() {
    setViewedDocument(null);
    setViewMode("research");
    setMobilePanel("chat");
  }

  function chooseResearchScope(nextScope: "global" | "document") {
    if (nextScope === "document" && !selectedDocument) {
      setScopeError("Select a document in the library before using focused research.");
      return;
    }
    setResearchScope(nextScope);
    setScopeError("");
  }

  function startNewResearch() {
    setMessages([]);
    setQuestion("");
    setUploadError("");
    setUploadSuccess("");
    setSidebarOpen(false);
  }

  function selectDocument(document: Document) {
    const context = activateDocumentContext(document);
    setSelectedDocument(context.selectedDocument);
    setResearchScope(context.researchScope);
    setScopeError("");
    setSidebarOpen(false);
  }

  function chooseGlobalResearch() {
    chooseResearchScope("global");
    setSidebarOpen(false);
  }

  function scrollDocumentLibrary() {
    libraryRef.current?.scrollIntoView({ behavior: "smooth" });
    setSidebarOpen(false);
  }

  const hasConversation = messages.length > 0;
  const focusedStatusInfo =
    researchScope === "document" && selectedDocument
      ? getDocumentStatusInfo(
          selectedDocument.status,
          selectedDocument.error_message,
        )
      : null;
  const composerNote =
    scopeError ||
    focusedStatusInfo?.message ||
    (researchScope === "global"
      ? "Global knowledge base"
      : selectedDocument
        ? "Selected document only"
        : "Choose a document in the library for focused research");

  return (
    <main className="shell">
      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,application/pdf"
        hidden
        onChange={handleUpload}
      />

      <DocumentSidebar
        sidebarRef={sidebarRef}
        libraryRef={libraryRef}
        mobileNavigationOpen={mobileNavigationOpen}
        isMobileViewport={isMobileViewport}
        sidebarOpen={sidebarOpen}
        documents={documents}
        selectedDocument={selectedDocument}
        researchScope={researchScope}
        hasLoadedDocuments={hasLoadedDocuments}
        loadingDocuments={loadingDocuments}
        libraryError={libraryError}
        uploading={uploading}
        uploadProgress={uploadProgress}
        retryingDocumentId={retryingDocumentId}
        health={health}
        onCloseSidebar={() => setSidebarOpen(false)}
        onBackdropClose={() => setSidebarOpen(false)}
        onStartNewResearch={startNewResearch}
        onChooseGlobal={chooseGlobalResearch}
        onScrollLibrary={scrollDocumentLibrary}
        onLoadDocuments={() => void loadDocuments()}
        onUploadClick={() => fileInputRef.current?.click()}
        onSelectDocument={selectDocument}
        onRetryIngestion={(document) => void retryIngestion(document)}
        onOpenDocument={openDocument}
        deleteCandidate={deleteCandidate}
        deletingDocumentId={deletingDocumentId}
        onRequestDelete={setDeleteCandidate}
        onCancelDelete={() => setDeleteCandidate(null)}
        onConfirmDelete={() => void deleteDocument()}
      />

      <div className={`research-layout ${viewMode === "document" ? "document-mode" : ""}`}>
        {viewMode === "document" && (
          <nav
            className="mobile-panel-tabs"
            role={mobileWorkspaceTabsEnabled ? "tablist" : undefined}
            aria-label={mobileWorkspaceTabsEnabled ? "Document workspace panels" : undefined}
            aria-orientation={mobileWorkspaceTabsEnabled ? "horizontal" : undefined}
          >
            <button
              ref={(button) => {
                mobilePanelTabRefs.current.pdf = button;
              }}
              id="pdf-workspace-tab"
              type="button"
              role={mobileWorkspaceTabsEnabled ? "tab" : undefined}
              aria-selected={mobileWorkspaceTabsEnabled ? mobilePanel === "pdf" : undefined}
              aria-controls={mobileWorkspaceTabsEnabled ? "pdf-workspace-panel" : undefined}
              tabIndex={
                mobileWorkspaceTabsEnabled
                  ? mobilePanel === "pdf" ? 0 : -1
                  : undefined
              }
              className={mobilePanel === "pdf" ? "active" : ""}
              onClick={() => setMobilePanel("pdf")}
              onKeyDown={(event) => handleWorkspaceTabKeyDown(event, "pdf")}
            >
              PDF workspace
            </button>
            <button
              ref={(button) => {
                mobilePanelTabRefs.current.chat = button;
              }}
              id="research-chat-tab"
              type="button"
              role={mobileWorkspaceTabsEnabled ? "tab" : undefined}
              aria-selected={mobileWorkspaceTabsEnabled ? mobilePanel === "chat" : undefined}
              aria-controls={mobileWorkspaceTabsEnabled ? "research-chat-panel" : undefined}
              tabIndex={
                mobileWorkspaceTabsEnabled
                  ? mobilePanel === "chat" ? 0 : -1
                  : undefined
              }
              className={mobilePanel === "chat" ? "active" : ""}
              onClick={() => setMobilePanel("chat")}
              onKeyDown={(event) => handleWorkspaceTabKeyDown(event, "chat")}
            >
              Research chat
            </button>
          </nav>
        )}

        <PdfWorkspace
          viewedDocument={viewedDocument}
          pdfLoading={pdfLoading}
          pdfError={pdfError}
          pdfPageStatus={pdfPageStatus}
          pageNumber={pageNumber}
          pageCount={pageCount}
          mobileWorkspaceTabsEnabled={mobileWorkspaceTabsEnabled}
          mobilePanel={mobilePanel}
          pdfScrollRef={pdfScrollRef}
          pdfPageRefs={pdfPageRefs}
          pdfCanvasRefs={pdfCanvasRefs}
          onOpenNavigation={openMobileNavigation}
          onPreviousPage={previousPage}
          onNextPage={nextPage}
          onPageNumberChange={changePage}
          onCloseDocument={closeDocumentWorkspace}
          onRetryPage={retryPage}
        />

        <ResearchPanel
          viewMode={viewMode}
          mobileWorkspaceTabsEnabled={mobileWorkspaceTabsEnabled}
          mobilePanel={mobilePanel}
          hasConversation={hasConversation}
          messages={messages}
          asking={asking}
          health={health}
          conversationRef={conversationRef}
          question={question}
          researchScope={researchScope}
          selectedDocument={selectedDocument}
          focusedDocumentStatusLabel={
            selectedDocument
              ? getDocumentStatusInfo(selectedDocument.status).label
              : ""
          }
          composerScopeError={Boolean(
            scopeError ||
            (focusedStatusInfo && !focusedStatusInfo.canAskFocusedResearch),
          )}
          composerNote={composerNote}
          uploadError={uploadError}
          uploadSuccess={uploadSuccess}
          uploading={uploading}
          uploadProgress={uploadProgress}
          onOpenNavigation={openMobileNavigation}
          onSuggestion={(suggestion) => setQuestion(suggestion)}
          onOpenCitation={openCitation}
          onDismissFeedback={() => {
            setUploadError("");
            setUploadSuccess("");
          }}
          onSwitchGlobal={() => chooseResearchScope("global")}
          onQuestionChange={setQuestion}
          onSubmit={(event) => void sendQuestion(event)}
          onSubmitQuestion={() => void sendQuestion()}
          onStopGeneration={stopGeneration}
          onChooseScope={chooseResearchScope}
          onUploadClick={() => fileInputRef.current?.click()}
        />
      </div>
    </main>
  );
}
