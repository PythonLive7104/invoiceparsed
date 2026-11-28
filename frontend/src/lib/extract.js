import { api } from "@/lib/api";

/**
 * Upload a document and come back with the finished extraction.
 *
 * Since F4 the server hands the work to a background worker. It still answers
 * **200 with the result** for anything that finishes quickly — which is almost
 * everything — so the common path is unchanged. A document that takes longer
 * than the server's wait budget gets **202** and a poll URL instead, and this
 * is what follows it.
 *
 * Without this the slow case would be an empty success: axios treats 202 as a
 * resolved promise, the caller would read `data.invoice` as undefined, and a
 * sixty-page statement would render a blank result card.
 *
 * Failures are thrown, not returned, so the `catch` blocks that already
 * handle a 502 keep working for a document that fails on a worker instead of
 * in the request.
 */

// Long enough for a big statement on a busy worker, bounded so a browser tab
// cannot poll for ever. The row is in History either way, so giving up here
// loses nothing but the inline result.
const MAX_WAIT_MS = 10 * 60 * 1000;
const POLL_MS = 1500;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** An error shaped like an axios one, so existing handlers read it the same. */
function extractionError(message, payload) {
  const error = new Error(message);
  error.response = { data: { error: message, ...payload } };
  return error;
}

export async function uploadAndAwait(formData, options = {}) {
  const { onUploadProgress, onQueued } = options;
  const response = await api.post("/api/extract", formData, {
    onUploadProgress,
    // 202 is a success, not an exception.
    validateStatus: (status) => status >= 200 && status < 300,
  });

  if (response.status !== 202) return response.data;

  // Queued and still running. Tell the caller so it can say so rather than
  // showing a spinner with no explanation.
  const { id, usage } = response.data;
  onQueued?.(response.data);

  const deadline = Date.now() + MAX_WAIT_MS;
  while (Date.now() < deadline) {
    await sleep(POLL_MS);
    let row;
    try {
      ({ data: row } = await api.get(`/api/extractions/${id}`));
    } catch {
      // A blip reading the row is not a failed extraction. Keep polling; the
      // deadline is the backstop.
      continue;
    }
    if (row.status === "completed") return { ...row, usage: row.usage ?? usage };
    if (row.status === "failed") {
      throw extractionError(
        row.errorMessage || "Extraction failed.",
        { id, usage: row.usage ?? usage },
      );
    }
  }

  throw extractionError(
    "This is taking longer than expected. It is still processing — check "
    + "History in a few minutes.",
    { id, usage, stillProcessing: true },
  );
}
