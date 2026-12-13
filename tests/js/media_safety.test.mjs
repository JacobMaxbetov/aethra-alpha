// Regression tests for app/static/media-safety.js (Node built-in test runner).
// Run: node --test tests/js/*.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';

import * as api from '../../app/static/media-safety.js';

const { sanitizeThumbDataUrl, safeMediaDimension, mediaAspectRatio } = api;
test('accepts bitmap data:image URLs', () => {
    assert.equal(
        sanitizeThumbDataUrl('data:image/jpeg;base64,/9j/4AAQSkZJRg=='),
        'data:image/jpeg;base64,/9j/4AAQSkZJRg=='
    );
    assert.equal(
        sanitizeThumbDataUrl('  data:image/png;base64,iVBORw0KGgo=  '),
        'data:image/png;base64,iVBORw0KGgo='
    );
    assert.equal(
        sanitizeThumbDataUrl('data:image/webp;charset=utf-8;base64,UklGRg=='),
        'data:image/webp;charset=utf-8;base64,UklGRg=='
    );
});

test('rejects non-data and non-image URLs', () => {
    for (const bad of [
        'https://tracker.example/pixel.png',
        'http://127.0.0.1:8000/static/x.jpg',
        'javascript:alert(1)',
        'blob:https://example/123',
        '/static/avatars/me.png',
        'data:text/html;base64,PHNjcmlwdD4=',
        'data:application/octet-stream;base64,AA==',
        'data:image',
        'data:image/;base64,AA==',
    ]) {
        assert.equal(sanitizeThumbDataUrl(bad), null, bad);
    }
});

test('rejects SVG thumbnails (active document content)', () => {
    for (const bad of [
        'data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=',
        'data:image/svg;base64,PHN2Zz48L3N2Zz4=',
        'data:image/SVG+XML;base64,PHN2Zz48L3N2Zz4=',
    ]) {
        assert.equal(sanitizeThumbDataUrl(bad), null, bad);
    }
});

test('rejects non-strings and empty values', () => {
    for (const bad of [null, undefined, 42, {}, [], '', '   ']) {
        assert.equal(sanitizeThumbDataUrl(bad), null, String(bad));
    }
});

test('caps the data URL length', () => {
    const tiny = 'data:image/jpeg;base64,' + 'A'.repeat(16);
    assert.equal(sanitizeThumbDataUrl(tiny, 16), null);
    assert.equal(sanitizeThumbDataUrl(tiny, 1024), tiny);
    const huge = 'data:image/jpeg;base64,' + 'A'.repeat(api.MAX_THUMB_DATA_URL_LENGTH);
    assert.equal(sanitizeThumbDataUrl(huge), null);
});

test('rejects attribute-breaking and control characters', () => {
    for (const bad of [
        'data:image/jpeg;base64,AA" onerror="alert(1)',
        "data:image/jpeg;base64,AA' onerror='alert(1)",
        'data:image/jpeg;base64,AA<script>',
        'data:image/jpeg;base64,AA\nBB',
        'data:image/jpeg;base64,AA\\BB',
        'data:image/jpeg;base64,AA`BB',
        'data:image/jpeg;base64,AA\u0000BB',
    ]) {
        assert.equal(sanitizeThumbDataUrl(bad), null, JSON.stringify(bad));
    }
});

test('safeMediaDimension only accepts positive bounded numbers', () => {
    assert.equal(safeMediaDimension(16), 16);
    assert.equal(safeMediaDimension('1080'), 1080);
    assert.equal(safeMediaDimension(16.4), 16);
    for (const bad of [0, -1, NaN, Infinity, -Infinity, 100001, null, undefined, '', 'abc', {}]) {
        assert.equal(safeMediaDimension(bad), null, String(bad));
    }
});

test('mediaAspectRatio is empty unless both sides are valid', () => {
    assert.equal(mediaAspectRatio({ w: 1920, h: 1080 }), '1920/1080');
    assert.equal(mediaAspectRatio({ w: '16', h: '9' }), '16/9');
    assert.equal(mediaAspectRatio({ w: 16, h: 0 }), '');
    assert.equal(mediaAspectRatio({ w: '1; background:red', h: 9 }), '');
    assert.equal(mediaAspectRatio(null), '');
    assert.equal(mediaAspectRatio({}), '');
});

test('upload retry policy: only transient statuses', () => {
    const { isRetryableUploadStatus } = api;
    for (const s of [0, 408, 425, 429, 500, 502, 503, 599]) {
        assert.equal(isRetryableUploadStatus(s), true, String(s));
    }
    for (const s of [200, 400, 401, 403, 404, 409, 413, 422, null, undefined, 'abc']) {
        assert.equal(isRetryableUploadStatus(s), false, String(s));
    }
});

test('upload backoff is exponential and capped', () => {
    const { uploadRetryDelayMs } = api;
    assert.equal(uploadRetryDelayMs(1), 500);
    assert.equal(uploadRetryDelayMs(2), 1000);
    assert.equal(uploadRetryDelayMs(3), 2000);
    assert.equal(uploadRetryDelayMs(10), 4000);
    assert.equal(uploadRetryDelayMs(2, 100, 250), 200);
    assert.equal(uploadRetryDelayMs(5, 100, 250), 250);
});

test('download retry policy: only transient statuses', () => {
    const { isRetryableDownloadStatus } = api;
    for (const s of [0, 408, 425, 429, 500, 502, 503, 599]) {
        assert.equal(isRetryableDownloadStatus(s), true, String(s));
    }
    for (const s of [200, 400, 401, 403, 404, 409, 413, 422, null, undefined, 'abc']) {
        assert.equal(isRetryableDownloadStatus(s), false, String(s));
    }
});

test('download backoff is exponential and capped', () => {
    const { downloadRetryDelayMs } = api;
    assert.equal(downloadRetryDelayMs(1), 500);
    assert.equal(downloadRetryDelayMs(2), 1000);
    assert.equal(downloadRetryDelayMs(3), 2000);
    assert.equal(downloadRetryDelayMs(10), 4000);
    assert.equal(downloadRetryDelayMs(2, 100, 250), 200);
    assert.equal(downloadRetryDelayMs(5, 100, 250), 250);
});

test('download retry shares policy with upload', () => {
    const { isRetryableUploadStatus, isRetryableDownloadStatus } = api;
    for (const s of [-1, 0, 100, 200, 401, 404, 408, 429, 500, 503, 999, null, undefined]) {
        assert.equal(
            isRetryableUploadStatus(s),
            isRetryableDownloadStatus(s),
            String(s)
        );
    }
});
