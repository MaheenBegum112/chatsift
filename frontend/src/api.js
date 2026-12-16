// src/api.js
// Single API module for Chatsift backend communication (switches between mock and real HTTP calls).

const USE_MOCK = import.meta.env?.VITE_USE_MOCK !== "false";
const BASE_URL = import.meta.env?.VITE_API_URL || "http://localhost:8000";
let authToken = null;

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Track mock session progress in memory when VITE_USE_MOCK !== "false"
const mockProgress = new Map();

function createApiError(message, { status = null, isNetworkError = false } = {}) {
  const err = new Error(message);
  err.status = status;
  err.isNetworkError = isNetworkError;
  return err;
}

export function setAuthToken(token) {
  authToken = token || null;
}

async function requestJson(path, options = {}, fallbackPrefix = "Request failed") {
  let response;
  try {
    const headers = new Headers(options.headers || {});
    if (authToken) headers.set("Authorization", `Bearer ${authToken}`);
    response = await fetch(`${BASE_URL}${path}`, { ...options, headers });
  } catch {
    throw createApiError(
      `Cannot reach the Chatsift backend at ${BASE_URL}. Make sure the server is running and try again.`,
      { isNetworkError: true }
    );
  }

  if (!response.ok) {
    let errorMsg = `${fallbackPrefix} (${response.status})`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") {
        errorMsg = data.detail;
      } else if (typeof data?.message === "string") {
        errorMsg = data.message;
      }
    } catch {
      try {
        const text = await response.text();
        if (text) errorMsg = text;
      } catch {
        // Ignore secondary read failure
      }
    }

    if (response.status === 404 && path.startsWith("/status/") && !errorMsg.toLowerCase().includes("session")) {
      errorMsg = "Session not found or expired. Please upload your chat again.";
    } else if (response.status === 409 && path === "/ask" && !errorMsg.toLowerCase().includes("process")) {
      errorMsg = "Your chat is still being processed. Please wait until indexing finishes.";
    }

    throw createApiError(errorMsg, { status: response.status });
  }

  return await response.json();
}

export async function authenticate(mode, { name, email, password }) {
  if (USE_MOCK) {
    await delay(250);
    return {
      id: "mock-student",
      name: mode === "register" ? name.trim() : email.trim().split("@")[0] || "Student",
      email: email.trim(),
      access_token: "mock-token",
      token_type: "bearer",
    };
  }

  return await requestJson(
    mode === "register" ? "/auth/register" : "/auth/login",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, email, password }),
    },
    mode === "register" ? "Could not create account" : "Sign in failed"
  );
}

/**
 * Fetches the bundled fake sample WhatsApp chat from public/sample_data/fake_class_chat.txt
 * and wraps it in a browser File object.
 */
export async function fetchSampleChatFile() {
  let response;
  try {
    response = await fetch("/sample_data/fake_class_chat.txt");
  } catch {
    throw createApiError("Could not load the sample chat file.", { isNetworkError: true });
  }
  if (!response.ok) {
    throw createApiError(`Failed to load sample chat (${response.status}).`, {
      status: response.status,
    });
  }
  const text = await response.text();
  return new File([text], "fake_class_chat.txt", { type: "text/plain" });
}

/**
 * 1) uploadChat(file, consent)
 * Uploads a WhatsApp chat export (.txt) with user consent.
 * Returns { session_id, messages, chunks, status }.
 */
export async function uploadChat(file, consent) {
  if (USE_MOCK) {
    await delay(500);
    let lineCount = 150;
    if (file && typeof file.text === "function") {
      const content = await file.text();
      lineCount = content.split(/\r?\n/).filter((line) => line.trim().length > 0).length || 1;
    }
    const chunkCount = Math.max(1, Math.ceil(lineCount / 5));
    mockProgress.set("demo-123", { step: 0, total: chunkCount });
    return {
      session_id: "demo-123",
      messages: lineCount,
      chunks: chunkCount,
      status: "processing",
    };
  }

  const formData = new FormData();
  formData.append("file", file);
  formData.append("consent", consent ? "true" : "false");

  return await requestJson(
    "/upload",
    {
      method: "POST",
      body: formData,
    },
    "Upload failed"
  );
}

/**
 * 2) getStatus(sessionId)
 * Polls indexing progress: { status: "processing" | "ready" | "error", done, total, error? }.
 */
export async function getStatus(sessionId) {
  if (USE_MOCK) {
    await delay(400);
    const entry = mockProgress.get(sessionId) || { step: 1, total: 10 };
    entry.step += 1;
    if (entry.step >= 2) {
      return {
        status: "ready",
        done: entry.total,
        total: entry.total,
      };
    }
    return {
      status: "processing",
      done: Math.max(1, Math.floor(entry.total / 2)),
      total: entry.total,
    };
  }

  return await requestJson(
    `/status/${encodeURIComponent(sessionId)}`,
    { method: "GET" },
    "Failed to check upload status"
  );
}

/**
 * 3) askQuestion(sessionId, question)
 * Asks a natural language question against the indexed chat.
 * Returns { answer, found, sources: [ { sender, time, text } ] }.
 */
export async function askQuestion(sessionId, question) {
  if (USE_MOCK) {
    await delay(800);

    const q = (question || "").toLowerCase();

    if (q.includes("error")) {
      throw createApiError("Mock server error", { status: 502 });
    }

    if (q.includes("dbms") || q.includes("assignment")) {
      return {
        answer: "The DBMS assignment 2 deadline is Saturday 22 Nov, 6:00 pm on the LMS portal.",
        found: true,
        sources: [
          {
            sender: "Asha",
            time: "2026-11-19 13:42",
            text: "Final deadline for DBMS assignment 2 is now Saturday 22 Nov, 6:00 pm on the LMS portal.",
          },
          {
            sender: "Asha",
            time: "2026-11-19 13:45",
            text: "Yes! Saturday 22 Nov, 6:00 pm is the final hard deadline.",
          },
        ],
        debug: {
          chunks: [
            {
              start: "19 Nov 2026, 13:40",
              end: "13:47",
              distance: 0.312,
              anonymized_text: "Person 1: Final deadline for DBMS assignment 2 is now Saturday 22 Nov, 6:00 pm on the LMS portal.",
            },
          ],
          config: { gap_minutes: 30, max_messages: 20, k: 4, retrieval_mode: "vector" },
        },
      };
    }

    return {
      answer: "I couldn't find this in the chat.",
      found: false,
      sources: [],
    };
  }

  return await requestJson(
    "/ask",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        session_id: sessionId,
        question,
      }),
    },
    "Failed to get answer"
  );
}

export async function downloadAnswerPdf(sessionId, question, answer, sources = []) {
  if (USE_MOCK) {
    throw createApiError("PDF export is available with the real backend.", { status: 501 });
  }

  let response;
  try {
    response = await fetch(`${BASE_URL}/answer/pdf`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}),
      },
      body: JSON.stringify({ session_id: sessionId, question, answer, sources }),
    });
  } catch {
    throw createApiError(
      `Cannot reach the Chatsift backend at ${BASE_URL}.`,
      { isNetworkError: true }
    );
  }

  if (!response.ok) {
    let message = `Could not generate PDF (${response.status})`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") message = data.detail;
    } catch {
      // Keep the fallback message
    }
    throw createApiError(message, { status: response.status });
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "chatsift-answer.pdf";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export async function fetchOriginalPdf(sessionId, filename) {
  let response;
  try {
    response = await fetch(
      `${BASE_URL}/pdf/${encodeURIComponent(sessionId)}/${encodeURIComponent(filename)}`,
      { headers: authToken ? { Authorization: `Bearer ${authToken}` } : {} }
    );
  } catch {
    throw createApiError(`Cannot reach the Chatsift backend at ${BASE_URL}.`, { isNetworkError: true });
  }

  if (!response.ok) {
    let message = `Could not load PDF (${response.status})`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") message = data.detail;
    } catch {
      // Keep the fallback message
    }
    throw createApiError(message, { status: response.status });
  }

  return await response.blob();
}

export async function downloadOriginalPdf(sessionId, filename) {
  const blob = await fetchOriginalPdf(sessionId, filename);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * 4) deleteData(sessionId)
 * Removes chat session data from the server (idempotent).
 */
export async function deleteData(sessionId) {
  if (USE_MOCK) {
    await delay(400);
    mockProgress.delete(sessionId);
    return { deleted: true };
  }

  return await requestJson(
    `/data/${encodeURIComponent(sessionId)}`,
    {
      method: "DELETE",
    },
    "Failed to delete data"
  );
}

/**
 * 5) submitFeedback(sessionId, rating, comment)
 * Sends thumbs up/down feedback (rating: "up" | "down") without storing question/answer.
 */
export async function submitFeedback(sessionId, rating, comment = "") {
  if (USE_MOCK) {
    await delay(200);
    return { saved: true };
  }

  return await requestJson(
    "/feedback",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: sessionId,
        rating,
        comment: comment.trim() || undefined,
      }),
    },
    "Failed to submit feedback"
  );
}

/**
 * 6) generateNotes(sessionId, topic) & generateFlashcards(sessionId, topic)
 */
export async function generateNotes(sessionId, topic) {
  if (USE_MOCK) {
    await delay(600);
    if ((topic || "").toLowerCase().includes("dbms") || (topic || "").toLowerCase().includes("unit 3")) {
      return {
        found: true,
        topic,
        notes: [
          {
            point: "Unit 3 DBMS notes cover Normalization (1NF, 2NF, 3NF, BCNF) and lossless joins.",
            sources: [{ id: 15, sender: "Meera", time: "2026-11-10 11:35", text: "I uploaded Unit 3 DBMS notes (Normalization, 1NF, 2NF, 3NF, BCNF, and lossless joins) to the class Drive folder under DBMS/Unit3." }],
          },
        ],
      };
    }
    return { found: false, topic, notes: [], message: "I couldn't find enough on this topic in the chat." };
  }

  return await requestJson(
    "/notes",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, topic }),
    },
    "Failed to generate notes"
  );
}

export async function generateFlashcards(sessionId, topic) {
  if (USE_MOCK) {
    await delay(600);
    if ((topic || "").toLowerCase().includes("dbms") || (topic || "").toLowerCase().includes("unit 3")) {
      return {
        found: true,
        topic,
        cards: [
          {
            front: "What topics are in Unit 3 DBMS notes?",
            back: "Normalization (1NF, 2NF, 3NF, BCNF) and lossless joins.",
            sources: [{ id: 15, sender: "Meera", time: "2026-11-10 11:35", text: "I uploaded Unit 3 DBMS notes (Normalization, 1NF, 2NF, 3NF, BCNF, and lossless joins) to the class Drive folder under DBMS/Unit3." }],
          },
        ],
      };
    }
    return { found: false, topic, cards: [], message: "I couldn't find enough on this topic in the chat." };
  }

  return await requestJson(
    "/flashcards",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, topic }),
    },
    "Failed to generate flashcards"
  );
}

export { USE_MOCK, BASE_URL };
