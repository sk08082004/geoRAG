export type SseEvent = {
  type: string;
  data: string;
};

export type ResearchStreamMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: unknown[];
  streaming?: boolean;
};

export function createSseParser(): {
  feed(chunk: Uint8Array): SseEvent[];
  finish(): SseEvent[];
};

export function parseSseJson(event: SseEvent): unknown;

export function applyResearchStreamEvent<T extends ResearchStreamMessage>(
  message: T,
  event: string,
  data: unknown,
): T;

export function createRequestGuard(): {
  begin(): number;
  cancel(): void;
  isCurrent(requestId: number): boolean;
};
