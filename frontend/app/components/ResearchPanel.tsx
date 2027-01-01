"use client";

import type {
  FormEvent,
  MouseEvent,
  RefObject,
} from "react";
import ReactMarkdown, { defaultUrlTransform } from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertCircle,
  Check,
  FileText,
  Globe2,
  Loader2,
  Menu,
  Send,
  Shield,
  Square,
  Upload,
  X,
} from "lucide-react";

export type ResearchSource = {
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

export type ResearchMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: ResearchSource[];
  streaming?: boolean;
};

type ResearchDocument = {
  filename: string;
  status?: unknown;
  error_message?: string | null;
};

type ResearchPanelProps = {
  viewMode: "research" | "document";
  mobileWorkspaceTabsEnabled: boolean;
  mobilePanel: "pdf" | "chat";
  hasConversation: boolean;
  messages: ResearchMessage[];
  asking: boolean;
  health: "checking" | "online" | "offline" | "unknown";
  conversationRef: RefObject<HTMLDivElement | null>;
  question: string;
  researchScope: "global" | "document";
  selectedDocument: ResearchDocument | null;
  focusedDocumentStatusLabel: string;
  composerScopeError: boolean;
  composerNote: string;
  uploadError: string;
  uploadSuccess: string;
  uploading: boolean;
  uploadProgress: number;
  onOpenNavigation: (event: MouseEvent<HTMLButtonElement>) => void;
  onSuggestion: (suggestion: string) => void;
  onOpenCitation: (source: ResearchSource) => void;
  onDismissFeedback: () => void;
  onSwitchGlobal: () => void;
  onQuestionChange: (value: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onSubmitQuestion: () => void;
  onStopGeneration: () => void;
  onChooseScope: (scope: "global" | "document") => void;
  onUploadClick: () => void;
};

function renderAnswer(
  answer: string,
  sources: ResearchSource[],
  onOpenCitation: (source: ResearchSource) => void,
) {
  const markdown = answer.replace(
    /\[S(\d+)\]/g,
    "[$&](citation:S$1)",
  );
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      urlTransform={(url) =>
        url.startsWith("citation:") ? url : defaultUrlTransform(url)
      }
      components={{
        a: ({ href, children }) => {
          if (href?.startsWith("citation:")) {
            const id = href.slice("citation:".length);
            const source = sources.find((item) => item.source_id === id);
            return source ? (
              <button
                type="button"
                className="citation"
                onClick={() => onOpenCitation(source)}
                disabled={!source.page_url && !source.pdf_url}
                title={`Open ${source.original_filename || "source document"} at page ${source.start_page ?? "unknown"}`}
              >
                {children}
              </button>
            ) : (
              <span>{children}</span>
            );
          }
          return (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          );
        },
      }}
    >
      {markdown}
    </ReactMarkdown>
  );
}

export default function ResearchPanel({
  viewMode,
  mobileWorkspaceTabsEnabled,
  mobilePanel,
  hasConversation,
  messages,
  asking,
  health,
  conversationRef,
  question,
  researchScope,
  selectedDocument,
  focusedDocumentStatusLabel,
  composerScopeError,
  composerNote,
  uploadError,
  uploadSuccess,
  uploading,
  uploadProgress,
  onOpenNavigation,
  onSuggestion,
  onOpenCitation,
  onDismissFeedback,
  onSwitchGlobal,
  onQuestionChange,
  onSubmit,
  onSubmitQuestion,
  onStopGeneration,
  onChooseScope,
  onUploadClick,
}: ResearchPanelProps) {
  return (
    <section
      id={mobileWorkspaceTabsEnabled ? "research-chat-panel" : undefined}
      role={mobileWorkspaceTabsEnabled ? "tabpanel" : undefined}
      aria-labelledby={mobileWorkspaceTabsEnabled ? "research-chat-tab" : undefined}
      tabIndex={mobileWorkspaceTabsEnabled ? 0 : undefined}
      className={`chat-panel ${viewMode === "research" || mobilePanel === "chat" ? "mobile-panel-active" : ""} ${!hasConversation ? "chat-empty" : ""}`}
      aria-label="Research chat"
    >
      <header className="chat-header">
        <button className="icon-button menu-button" aria-label="Open navigation" onClick={onOpenNavigation}>
          <Menu size={18} />
        </button>
        <div className="chat-title">
          <strong>{hasConversation ? "Research" : "Research Assistant"}</strong>
          <span className={`api-status ${health}`}>
            <span className="status-dot" />
            {health === "online"
              ? "Connected"
              : health === "offline"
                ? "API unavailable"
                : health === "unknown"
                  ? "Status unknown"
                  : "Checking"}
          </span>
        </div>
      </header>

      <div className="research-scroll" ref={conversationRef}>
        <div className="chat-content">
          {!hasConversation ? (
            <section className="chat-welcome">
              <div className="welcome-mark"><Globe2 size={18} /></div>
              <h1>What would you like to research?</h1>
              <p>Explore global defence policy, military doctrine, geopolitical developments and strategic documents.</p>
              <div className="suggestions" aria-label="Suggested research questions">
                {[
                  "Compare the defence doctrines of two countries.",
                  "Examine the evolution of NATO's strategic priorities.",
                  "Analyse the military implications of a policy.",
                  "Identify common themes across uploaded defence documents.",
                ].map((suggestion) => (
                  <button key={suggestion} className="suggestion" onClick={() => onSuggestion(suggestion)}>
                    {suggestion}
                  </button>
                ))}
              </div>
            </section>
          ) : (
            <div className="conversation">
              {messages.map((message) => (
                <article key={message.id} className={`message ${message.role}`}>
                  {message.role === "user" ? (
                    <div className="user-content">{message.content}</div>
                  ) : (
                    <div className="answer">
                      <div className="answer-label"><Shield size={14} /> geoRAG</div>
                      <div className="markdown-answer">{renderAnswer(message.content, message.sources || [], onOpenCitation)}</div>
                      {message.streaming && (
                        <div className="streaming-indicator" aria-live="polite">
                          <Loader2 className="spin" size={14} />
                          Generating answer…
                        </div>
                      )}
                      {!!message.sources?.length && (
                        <details className="sources">
                          <summary>{message.sources.length} sources</summary>

                          <div className="source-list">
                            {message.sources.map((source) => (
                              <div className="source-card" key={source.source_id}>
                                <button
                                  type="button"
                                  className="source"
                                  disabled={!source.page_url && !source.pdf_url}
                                  onClick={() => onOpenCitation(source)}
                                >
                                  <span className="source-id">{source.source_id}</span>

                                  <span className="source-description">
                                    <strong>
                                      {source.original_filename ||
                                        source.document_title ||
                                        "Source document"}
                                    </strong>

                                    <small>
                                      {source.version_number != null
                                        ? `Version ${source.version_number} · `
                                        : ""}
                                      {source.start_page == null
                                        ? "Page unavailable"
                                        : source.start_page === source.end_page
                                          ? `Page ${source.start_page}`
                                          : `Pages ${source.start_page}–${source.end_page}`}
                                    </small>
                                  </span>

                                  <span className="source-open">
                                    Open PDF ↗
                                  </span>
                                </button>

                                <div className="source-evidence">
                                  <div className="evidence-meta">
                                    <span>Reranker score</span>
                                    <strong>
                                      {source.reranker_score != null
                                        ? source.reranker_score.toFixed(4)
                                        : "Unavailable"}
                                    </strong>
                                  </div>

                                  {source.text?.trim() ? (
                                    <details className="evidence-excerpt">
                                      <summary>View retrieved evidence</summary>
                                      <p>{source.text}</p>
                                    </details>
                                  ) : (
                                    <p className="evidence-missing">
                                      Evidence text is unavailable for this source.
                                    </p>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        </details>
                      )}
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="composer-dock">
        {(uploadError || uploadSuccess) && (
          <div className={`feedback ${uploadError ? "error" : "success"}`} role="status">
            {uploadError ? <AlertCircle size={15} /> : <Check size={15} />}
            <span>{uploadError || uploadSuccess}</span>
            <button className="icon-button" aria-label="Dismiss message" onClick={onDismissFeedback}>
              <X size={14} />
            </button>
          </div>
        )}
        {researchScope === "document" && selectedDocument && (
          <div className="focused-document">
            <FileText size={14} />
            <span>
              Focused on <strong>{selectedDocument.filename}</strong> · {focusedDocumentStatusLabel}
            </span>
            <button onClick={onSwitchGlobal}>Switch to global</button>
          </div>
        )}
        <form className="composer" onSubmit={onSubmit}>
          <textarea
            value={question}
            onChange={(event) => onQuestionChange(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                onSubmitQuestion();
              }
            }}
            placeholder="Ask a research question…"
            rows={2}
            aria-label="Research question"
            disabled={asking || health !== "online"}
          />
          <div className="composer-tools">
            <div className="composer-options">
              <div className="scope-control" role="group" aria-label="Research scope">
                <button type="button" className={researchScope === "global" ? "scope-active" : ""} aria-pressed={researchScope === "global"} onClick={() => onChooseScope("global")}>
                  <Globe2 size={14} /> Global
                </button>
                <button
                  type="button"
                  className={researchScope === "document" ? "scope-active" : ""}
                  aria-pressed={researchScope === "document"}
                  onClick={() => onChooseScope("document")}
                  title={selectedDocument ? `Focus on ${selectedDocument.filename}` : "Select a document from the library first"}
                >
                  <FileText size={14} /> Focused
                </button>
              </div>
              <button
                type="button"
                className="attach-button"
                onClick={onUploadClick}
                disabled={uploading}
                aria-label="Upload a permanent PDF to the document library"
                title="Add PDF to document library"
              >
                {uploading ? <Loader2 className="spin" size={16} /> : <Upload size={16} />}
                <span>{uploading ? `Uploading ${uploadProgress}%` : "Add PDF"}</span>
              </button>
            </div>
            <button
              className={`send-button ${asking ? "stop-button" : ""}`}
              type={asking ? "button" : "submit"}
              aria-label={asking ? "Stop generation" : "Send research question"}
              disabled={!asking && (!question.trim() || health !== "online" || (researchScope === "document" && !selectedDocument))}
              onClick={asking ? onStopGeneration : undefined}
            >
              {asking ? <Square size={15} /> : <Send size={16} />}
            </button>
          </div>
        </form>
        <div
          className={`composer-note ${composerScopeError ? "scope-error" : ""}`}
        >
          {composerNote}
          <span>Enter to send · Shift+Enter for a new line</span>
        </div>
      </div>
    </section>
  );
}
