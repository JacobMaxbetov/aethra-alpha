/**
 * ESM graph smoke for the web client, runnable without a browser.
 *
 * Loads the real module graph (app.js → media-client.js → media-safety.js)
 * under Node with permissive DOM stubs. This catches:
 *   - missing exports / broken import wiring at link time,
 *   - top-level ReferenceError/TypeError during module evaluation,
 *   - accidental re-introduction of the app.js ↔ media-client.js cycle
 *     (media-client.js must not import app.js).
 *
 * It is not a replacement for the browser E2E (tests/e2e/smoke.js): DOM
 * behavior, event wiring and rendering still need a real browser.
 *
 * Usage: node scripts/check-esm-graph.mjs
 */
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// Resolve import URLs BEFORE the DOM stubs replace global constructors.
const appUrl = new URL('../app/static/app.js', import.meta.url).href;
const mediaClientUrl = new URL('../app/static/media-client.js', import.meta.url).href;
const mediaSafetyUrl = new URL('../app/static/media-safety.js', import.meta.url).href;
const staticDir = fileURLToPath(new URL('../app/static/', import.meta.url));

const mediaClientSource = readFileSync(fileURLToPath(new URL('../app/static/media-client.js', import.meta.url)), 'utf8');
if (/from\s+['"]\.\/app\.js['"]/.test(mediaClientSource)) {
    console.error('ESM graph check FAILED: media-client.js must not import app.js (circular dependency)');
    process.exit(1);
}

// data-act delegation resolves targets on window. Dynamically built buttons
// (dataset.act = '...', mkBtn('...')) are invisible to a markup-only check, so
// collect every act name from source and verify each one is reachable.
function checkDataActWiring() {
    const appSource = readFileSync(staticDir + 'app.js', 'utf8');
    const htmlSource = readFileSync(staticDir + 'index.html', 'utf8');
    const sources = [appSource, htmlSource, mediaClientSource];

    const acts = new Set();
    for (const src of sources) {
        for (const m of src.matchAll(/data-act="([A-Za-z0-9_]+)"/g)) acts.add(m[1]);
        for (const m of src.matchAll(/dataset\.act\s*=\s*['"]([A-Za-z0-9_]+)['"]/g)) acts.add(m[1]);
        for (const m of src.matchAll(/setAttribute\(\s*['"]data-act['"]\s*,\s*['"]([A-Za-z0-9_]+)['"]/g)) acts.add(m[1]);
        for (const m of src.matchAll(/mkBtn\(\s*['"]([A-Za-z0-9_]+)['"]/g)) acts.add(m[1]);
    }

    const wired = new Set();
    const assignBlock = appSource.match(/Object\.assign\(window,\s*\{([\s\S]*?)\}\);/);
    if (assignBlock) {
        for (const part of assignBlock[1].split(',')) {
            const name = part.trim();
            if (/^[A-Za-z0-9_]+$/.test(name)) wired.add(name);
        }
    }
    // Special-cased acts in the delegation switch (act === '...').
    for (const m of appSource.matchAll(/act === '([A-Za-z0-9_]+)'/g)) wired.add(m[1]);
    // Targets exposed directly on window by media-client.js.
    for (const m of mediaClientSource.matchAll(/window\.([A-Za-z0-9_]+)\s*=/g)) wired.add(m[1]);

    const missing = [...acts].filter((act) => !wired.has(act)).sort();
    if (missing.length) {
        throw new Error(`data-act targets not reachable from window: ${missing.join(', ')}`);
    }
}


function makeProxy() {
    const fn = function () { return makeProxy(); };
    return new Proxy(fn, {
        get(_target, prop) {
            if (prop === 'then') return undefined;
            if (prop === Symbol.toPrimitive) return () => 0;
            if (prop === Symbol.iterator) return function* () {};
            if (prop === 'length') return 0;
            if (prop === 'toString') return () => '';
            return makeProxy();
        },
        apply() { return makeProxy(); },
        construct() { return makeProxy(); },
        set() { return true; },
        has() { return true; },
        ownKeys() { return []; },
        getOwnPropertyDescriptor() { return { configurable: true, enumerable: true }; },
    });
}

const proxy = makeProxy();
for (const name of [
    'window', 'document', 'localStorage', 'sessionStorage', 'indexedDB', 'navigator',
    'location', 'history', 'matchMedia', 'crypto', 'fetch', 'WebSocket', 'Worker',
    'Notification', 'PushManager', 'serviceWorker', 'speechSynthesis', 'AudioContext',
    'webkitAudioContext', 'FileReader', 'FormData', 'Blob', 'URL', 'IntersectionObserver',
    'ResizeObserver', 'MutationObserver', 'requestAnimationFrame', 'cancelAnimationFrame',
    'getComputedStyle', 'HTMLElement', 'Element', 'Node', 'CustomEvent', 'Event',
]) {
    try { globalThis[name] = proxy; } catch { /* read-only in this Node version */ }
}
// In a browser window is the global object; bare vendor globals (lucide) live there.
try { globalThis.window = globalThis; } catch {}
globalThis.lucide = proxy;
globalThis.aethraMLS = proxy;
for (const name of ['addEventListener', 'removeEventListener', 'dispatchEvent']) {
    if (typeof globalThis[name] !== 'function') globalThis[name] = () => {};
}

const warnings = [];
const originalWarn = console.warn;
const originalError = console.error;
console.warn = (...args) => warnings.push(args.map(String).join(' '));
console.error = (...args) => warnings.push(args.map(String).join(' '));

let failed = false;
try {
    const app = await import(appUrl);
    const mediaClient = await import(mediaClientUrl);
    const mediaSafety = await import(mediaSafetyUrl);

    if (Object.keys(app).some((name) => ['currentUserId', 'selectedChatId', 'getToken', 'escHtml'].includes(name))) {
        throw new Error(`app.js re-exports shared helpers again (cycle bridge): ${Object.keys(app)}`);
    }
    for (const name of ['configureMediaClient', 'buildMessageBodyHtml', 'hasRenderableBody', 'parseMessageContent', 'uploadEncryptedMedia']) {
        if (typeof mediaClient[name] !== 'function') throw new Error(`media-client.js missing export: ${name}`);
    }
    for (const name of ['sanitizeThumbDataUrl', 'safeMediaDimension', 'mediaAspectRatio', 'isRetryableUploadStatus', 'uploadRetryDelayMs']) {
        if (typeof mediaSafety[name] !== 'function') throw new Error(`media-safety.js missing export: ${name}`);
    }
    checkDataActWiring();
} catch (err) {
    failed = true;
    console.error = originalError;
    console.error('ESM graph check FAILED:', err);
} finally {
    console.warn = originalWarn;
    console.error = originalError;
}

for (const warning of warnings.filter((w) => !w.startsWith('bip39 preload:'))) {
    console.warn('[module warning]', warning);
}

if (failed) process.exit(1);
console.log('ESM graph check: OK (module graph linked and evaluated)');
process.exit(0);
