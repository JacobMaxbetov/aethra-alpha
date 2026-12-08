/* Pure validation helpers for E2EE media metadata.
 *
 * Media metadata (mime, dimensions, thumbnail, ...) arrives inside the
 * decrypted message plaintext, so it is attacker-controlled: a malicious
 * sender can put an arbitrary URL into `thumb` or a CSS fragment into `w`/`h`.
 * These helpers are the single gate used by app.js before such values reach
 * the DOM. They are dependency-free on purpose so the same source can be
 * exercised by the Node regression tests (tests/js/media_safety.test.mjs).
 *
 * Loaded as a classic script before app.js.
 */
(function (root) {
    'use strict';

    // A 36px JPEG LQIP is ~1-3 KB. 64 KiB leaves room for thumbnails produced
    // by other clients while preventing one message from carrying a
    // multi-megabyte "thumbnail" (memory/CPU DoS on every render).
    var MAX_THUMB_DATA_URL_LENGTH = 64 * 1024;

    // data:image/<subtype>[;param[=value]]*,
    var THUMB_DATA_URL_RE = /^data:image\/([a-z0-9.+-]+)((?:;[a-z0-9=.+-]+)*),/i;
    // Characters that must never appear in a URL we interpolate into an
    // attribute: quotes/angle brackets would break out of src="...", control
    // characters can hide a second value from a naive check.
    var UNSAFE_URL_CHARS_RE = /[\u0000-\u001f\u007f"'<>\\`]/;

    /**
     * Return the thumbnail data URL if it is a safe bitmap data:image/* URL of
     * bounded length, otherwise null. Never returns attacker text unchanged
     * when it fails validation.
     */
    function sanitizeThumbDataUrl(value, maxLength) {
        if (typeof value !== 'string') return null;
        var limit = (typeof maxLength === 'number' && maxLength > 0)
            ? maxLength
            : MAX_THUMB_DATA_URL_LENGTH;
        var s = value.trim();
        if (!s || s.length > limit) return null;
        var match = THUMB_DATA_URL_RE.exec(s);
        if (!match) return null;
        var subtype = match[1].toLowerCase();
        // SVG is a document format, not a thumbnail bitmap: it can carry
        // scripts and foreignObject. Canvas-generated previews are JPEG.
        if (subtype === 'svg' || subtype === 'svg+xml') return null;
        if (UNSAFE_URL_CHARS_RE.test(s)) return null;
        return s;
    }

    /** Positive, bounded, finite dimension or null. */
    function safeMediaDimension(value) {
        var n = typeof value === 'number' ? value : Number(value);
        if (!Number.isFinite(n) || n <= 0 || n > 100000) return null;
        return Math.round(n);
    }

    /** "w/h" for the CSS aspect-ratio hint, or "" when either side is invalid. */
    function mediaAspectRatio(meta) {
        if (!meta) return '';
        var w = safeMediaDimension(meta.w);
        var h = safeMediaDimension(meta.h);
        return (w && h) ? (w + '/' + h) : '';
    }

    var api = {
        MAX_THUMB_DATA_URL_LENGTH: MAX_THUMB_DATA_URL_LENGTH,
        sanitizeThumbDataUrl: sanitizeThumbDataUrl,
        safeMediaDimension: safeMediaDimension,
        mediaAspectRatio: mediaAspectRatio,
    };
    root.AethraMediaSafety = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
