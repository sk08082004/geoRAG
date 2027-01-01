export function createSseParser() {
  const decoder = new TextDecoder();
  let buffer = "";
  let eventName = "";
  let dataLines = [];

  function dispatch() {
    if (!dataLines.length) {
      eventName = "";
      return null;
    }
    const event = {
      type: eventName || "message",
      data: dataLines.join("\n"),
    };
    eventName = "";
    dataLines = [];
    return event;
  }

  function processLines(final = false) {
    const events = [];
    function findNewline() {
      const lfIndex = buffer.indexOf("\n");
      const crIndex = buffer.indexOf("\r");
      if (crIndex >= 0 && crIndex === buffer.length - 1 && !final) {
        if (lfIndex < 0) return -1;
      }
      if (lfIndex < 0) return crIndex;
      if (crIndex < 0) return lfIndex;
      return Math.min(lfIndex, crIndex);
    }

    let newlineIndex = findNewline();

    while (newlineIndex >= 0) {
      const delimiterLength =
        buffer[newlineIndex] === "\r"
          && buffer[newlineIndex + 1] === "\n"
          ? 2
          : 1;
      let line = buffer.slice(0, newlineIndex);
      buffer = buffer.slice(newlineIndex + delimiterLength);

      if (!line) {
        const event = dispatch();
        if (event) events.push(event);
      } else if (!line.startsWith(":")) {
        const colonIndex = line.indexOf(":");
        const field = colonIndex < 0 ? line : line.slice(0, colonIndex);
        let value = colonIndex < 0 ? "" : line.slice(colonIndex + 1);
        if (value.startsWith(" ")) value = value.slice(1);

        if (field === "event") eventName = value;
        if (field === "data") dataLines.push(value);
      }

      newlineIndex = findNewline();
    }

    if (final && buffer) {
      let line = buffer;
      buffer = "";
      if (line.endsWith("\r")) line = line.slice(0, -1);
      if (line && !line.startsWith(":")) {
        const colonIndex = line.indexOf(":");
        const field = colonIndex < 0 ? line : line.slice(0, colonIndex);
        let value = colonIndex < 0 ? "" : line.slice(colonIndex + 1);
        if (value.startsWith(" ")) value = value.slice(1);
        if (field === "event") eventName = value;
        if (field === "data") dataLines.push(value);
      }
    }

    return events;
  }

  return {
    feed(chunk) {
      buffer += decoder.decode(chunk, { stream: true });
      return processLines();
    },
    finish() {
      buffer += decoder.decode();
      return processLines(true);
    },
  };
}

export function parseSseJson(event) {
  try {
    return JSON.parse(event.data);
  } catch {
    throw new Error("The research stream returned malformed event data.");
  }
}

export function applyResearchStreamEvent(message, event, data) {
  if (event === "sources") {
    if (!Array.isArray(data?.sources)) {
      throw new Error("The sources event contained invalid source metadata.");
    }
    return { ...message, sources: data.sources };
  }

  if (event === "answer_delta") {
    if (typeof data?.delta !== "string") {
      throw new Error("The answer_delta event contained invalid text.");
    }
    return {
      ...message,
      content: message.content + data.delta,
    };
  }

  if (event === "answer_replace") {
    if (typeof data?.answer !== "string") {
      throw new Error("The answer_replace event contained invalid text.");
    }
    return {
      ...message,
      content: data.answer,
    };
  }

  if (event === "done") {
    if (
      typeof data?.answer !== "string"
      || !Array.isArray(data?.sources)
    ) {
      throw new Error("The done event contained invalid final data.");
    }
    return {
      ...message,
      content: data.answer,
      sources: data.sources,
      streaming: false,
    };
  }

  if (event === "error") {
    const detail =
      typeof data?.detail === "string"
        ? data.detail
        : "The research service reported an error.";
    return {
      ...message,
      content: `I couldn't complete your request: ${detail}`,
      streaming: false,
    };
  }

  return message;
}

export function createRequestGuard() {
  let currentRequest = 0;
  return {
    begin() {
      currentRequest += 1;
      return currentRequest;
    },
    cancel() {
      currentRequest += 1;
    },
    isCurrent(requestId) {
      return currentRequest === requestId;
    },
  };
}
