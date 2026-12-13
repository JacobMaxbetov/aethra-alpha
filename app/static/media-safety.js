/* Pure validation helpers for E2EE media metadata.
 *
 * Media metadata (mime, dimensions, thumbnail, ...) arrives inside the
 * decrypted message plaintext, so it is attacker-controlled: a malicious
 * sender can put an arbitrary URL into `thumb` or a CSS fragment into `w`/`h`.
 * These helpers are the single gate used by the web client before such values
 * reach the DOM. They are dependency-free on purpose so the same source can be
 * exercised by the Node regression tests (tests/js/media_safety.test.mjs).
 *
 * ES module, imported by media-client.js.
 */

// A 36px JPEG LQIP is ~1-3 KB. 64 KiB leaves room for thumbnails produced
// by other clients while preventing one message from carrying a
// multi-megabyte "thumbnail" (memory/CPU DoS on every render).
export const MAX_THUMB_DATA_URL_LENGTH = 64 * 1024;

// data:image/<subtype>[;param[=value]]*,
const THUMB_DATA_URL_RE = /^data:image\/([a-z0-9.+-]+)((?:;[a-z0-9=.+-]+)*),/i;
// Characters that must never appear in a URL we interpolate into an
// attribute: quotes/angle brackets would break out of src="...", control
// characters can hide a second value from a naive check.
const UNSAFE_URL_CHARS_RE = /[\u0000-\u001f\u007f"'<>\\`]/;

/**
 * Return the thumbnail data URL if it is a safe bitmap data:image/* URL of
 * bounded length, otherwise null. Never returns attacker text unchanged
 * when it fails validation.
 */
export function sanitizeThumbDataUrl(value, maxLength) {
    if (typeof value !== 'string') return null;
    const limit = (typeof maxLength === 'number' && maxLength > 0)
        ? maxLength
        : MAX_THUMB_DATA_URL_LENGTH;
    const s = value.trim();
    if (!s || s.length > limit) return null;
    const match = THUMB_DATA_URL_RE.exec(s);
    if (!match) return null;
    const subtype = match[1].toLowerCase();
    // SVG is a document format, not a thumbnail bitmap: it can carry
    // scripts and foreignObject. Canvas-generated previews are JPEG.
    if (subtype === 'svg' || subtype === 'svg+xml') return null;
    if (UNSAFE_URL_CHARS_RE.test(s)) return null;
    return s;
}

/** Positive, bounded, finite dimension or null. */
export function safeMediaDimension(value) {
    const n = typeof value === 'number' ? value : Number(value);
    if (!Number.isFinite(n) || n <= 0 || n > 100000) return null;
    return Math.round(n);
}

/** "w/h" for the CSS aspect-ratio hint, or "" when either side is invalid. */
export function mediaAspectRatio(meta) {
    if (!meta) return '';
    const w = safeMediaDimension(meta.w);
    const h = safeMediaDimension(meta.h);
    return (w && h) ? (w + '/' + h) : '';
}

// ---- Upload retry policy (pure, shared with app.js) ----
export const UPLOAD_MAX_ATTEMPTS = 3;

/**
 * Retry only transient failures: network/no response (0), timeout,
 * too-early, rate limit and 5xx. 4xx (auth, size, validation) is final.
 */
export function isRetryableUploadStatus(status) {
    return isRetryableStatus(status);
}

/** Exponential backoff for attempt N (1-based), capped. */
export function uploadRetryDelayMs(attempt, baseMs, maxMs) {
    return retryDelayMs(attempt, baseMs, maxMs);
}

// ---- Download retry policy (mirrors upload, used by fetchAndDecryptMedia) ----
export const DOWNLOAD_MAX_ATTEMPTS = 3;

/**
 * Retry only transient download failures: network/no response (0), timeout,
 * too-early, rate limit and 5xx. 4xx (auth, size, validation) is final.
 * 401 is handled separately (single access-token refresh) and is not retryable
 * here.
 */
export function isRetryableDownloadStatus(status) {
    return isRetryableStatus(status);
}

/** Exponential backoff for attempt N (1-based), capped. */
export function downloadRetryDelayMs(attempt, baseMs, maxMs) {
    return retryDelayMs(attempt, baseMs, maxMs);
}

/** Shared transient-status classifier: 0 (network), 408, 425, 429, 500–599. */
function isRetryableStatus(status) {
    if (status == null || status === '') return false;
    const n = Number(status);
    if (!Number.isFinite(n)) return false;
    if (n === 0) return true;
    if (n === 408 || n === 425 || n === 429) return true;
    return n >= 500 && n <= 599;
}

/** Shared exponential backoff, attempt N (1-based), capped. */
function retryDelayMs(attempt, baseMs, maxMs) {
    const a = Math.max(1, Math.floor(Number(attempt) || 1));
    const base = Number(baseMs) > 0 ? Number(baseMs) : 500;
    const cap = Number(maxMs) > 0 ? Number(maxMs) : 4000;
    return Math.min(base * Math.pow(2, a - 1), cap);
}
