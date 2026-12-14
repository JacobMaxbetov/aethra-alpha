/* Aethra web client — media attachments (E2EE + blur preview).
 *
 * ES module imported by app.js (P1 stabilization → ESM migration).
 * This module never imports app.js: app.js injects the shared helpers and
 * state getters via configureMediaClient(), so the dependency graph stays
 * one-way (app.js → media-client.js → media-safety.js) and there is no
 * circular-import/TDZ hazard.
 *
 * Plaintext format for an MLS message with an attachment (JSON):
 *   { t: "image"|"video"|"file"|"text", text?: string,
 *     media?: { id, mime, name, size, w?, h?, key, iv, thumb? } }
 * `thumb` is a tiny JPEG data-URL inside MLS; the server never sees it.
 * The full file is AES-GCM ciphertext at /api/media/{id}.
 *
 * Media metadata is attacker-controlled (it is decrypted from a peer
 * message): validate it through media-safety.js before it reaches the DOM.
 */

// Host bindings provided by app.js (see configureMediaClient). Defaults keep
// the module safe if a function is called before configuration.
const host = {
    getToken: () => null,
    refreshAccessToken: async () => null,
    escHtml: (value) => String(value ?? ''),
    formatVoiceDuration: (_seconds) => '0:00',
    setLucideIcon: (_el, _name, _extraClass) => {},
    displayNameForUserId: (_userId) => '',
    getCurrentUserId: () => null,
    getSelectedChatId: () => null,
};

export function configureMediaClient(bindings) {
    Object.assign(host, bindings || {});
}

import {
    UPLOAD_MAX_ATTEMPTS,
    isRetryableUploadStatus,
    mediaAspectRatio,
    sanitizeThumbDataUrl,
    uploadRetryDelayMs,
    DOWNLOAD_MAX_ATTEMPTS,
    isRetryableDownloadStatus,
    downloadRetryDelayMs,
} from './media-safety.js';

    // ==================== MEDIA ATTACHMENTS (E2EE + blur preview) ====================
    //
    // Формат plaintext MLS-сообщения при вложении — JSON:
    //   { t: "image"|"video"|"file"|"text", text?: string,
    //     media?: { id, mime, name, size, w?, h?, key, iv, thumb? } }
    // thumb — крошечный JPEG (data-URL), внутри MLS, сервер его не видит.
    // Полный файл: AES-GCM ciphertext на /api/media/{id}.

    const MEDIA_MAX_BYTES = 20 * 1024 * 1024; // клиентский лимит до шифрования
    const MEDIA_MAX_CIPHERTEXT_BYTES = 25 * 1024 * 1024 + 64 * 1024; // серверный лимит + GCM tag
    const MEDIA_HYDRATE_MAX_ATTEMPTS = 3;
    let pendingAttachments = []; // { file, kind, thumbDataUrl, objectUrl, w, h }

    function parseMessageContent(plaintext) {
        if (plaintext == null) return { t: 'text', text: '' };
        if (typeof plaintext !== 'string') return { t: 'text', text: String(plaintext) };
        const s = plaintext.trim();
        if (s.startsWith('{') && s.includes('"t"')) {
            try {
                const o = JSON.parse(s);
                if (o && typeof o === 'object' && typeof o.t === 'string') return o;
            } catch (_) {}
        }
        return { t: 'text', text: plaintext };
    }

    function formatBytes(n) {
        if (n < 1024) return n + ' Б';
        if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' КБ';
        return (n / (1024 * 1024)).toFixed(1) + ' МБ';
    }

    function toB64Bytes(buf) {
        const bytes = buf instanceof ArrayBuffer ? new Uint8Array(buf) : buf;
        let binary = '';
        const chunk = 0x8000;
        for (let i = 0; i < bytes.length; i += chunk) {
            binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
        }
        return btoa(binary);
    }

    function fromB64Bytes(b64) {
        const binary = atob(b64);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        return bytes;
    }

    /** Крошечный LQIP: ~36px long side, JPEG q≈0.35. Timeout so video seek cannot hang forever. */
    async function makeBlurThumb(file) {
        const kind = file.type.startsWith('image/') ? 'image'
                   : file.type.startsWith('video/') ? 'video' : 'file';
        if (kind === 'file') return { kind, thumbDataUrl: null, w: null, h: null };

        return new Promise((resolve) => {
            const url = URL.createObjectURL(file);
            let done = false;
            const finish = (w, h, dataUrl) => {
                if (done) return;
                done = true;
                try { URL.revokeObjectURL(url); } catch (_) {}
                resolve({ kind, thumbDataUrl: dataUrl, w, h });
            };
            const timer = setTimeout(() => finish(null, null, null), 4000);

            if (kind === 'image') {
                const img = new Image();
                img.onload = () => {
                    try {
                        const max = 36;
                        const scale = Math.min(1, max / Math.max(img.width, img.height));
                        const w = Math.max(1, Math.round(img.width * scale));
                        const h = Math.max(1, Math.round(img.height * scale));
                        const c = document.createElement('canvas');
                        c.width = w; c.height = h;
                        c.getContext('2d').drawImage(img, 0, 0, w, h);
                        clearTimeout(timer);
                        finish(img.width, img.height, c.toDataURL('image/jpeg', 0.35));
                    } catch (_) {
                        clearTimeout(timer);
                        finish(null, null, null);
                    }
                };
                img.onerror = () => { clearTimeout(timer); finish(null, null, null); };
                img.src = url;
            } else {
                const video = document.createElement('video');
                video.preload = 'metadata';
                video.muted = true;
                video.playsInline = true;
                video.onloadeddata = () => {
                    try { video.currentTime = Math.min(0.1, (video.duration || 1) * 0.05); } catch (_) {}
                };
                video.onseeked = () => {
                    try {
                        const max = 36;
                        const vw = video.videoWidth || 320, vh = video.videoHeight || 180;
                        const scale = Math.min(1, max / Math.max(vw, vh));
                        const w = Math.max(1, Math.round(vw * scale));
                        const h = Math.max(1, Math.round(vh * scale));
                        const c = document.createElement('canvas');
                        c.width = w; c.height = h;
                        c.getContext('2d').drawImage(video, 0, 0, w, h);
                        clearTimeout(timer);
                        finish(vw, vh, c.toDataURL('image/jpeg', 0.35));
                    } catch (_) {
                        clearTimeout(timer);
                        finish(null, null, null);
                    }
                };
                video.onerror = () => { clearTimeout(timer); finish(null, null, null); };
                video.src = url;
            }
        });
    }

    /** Downscale large images before encrypt (max edge 2048) — smaller ciphertext, faster upload. */
    async function maybeCompressImageFile(file) {
        if (!file.type.startsWith('image/') || file.type === 'image/gif') return file;
        if (file.size < 400 * 1024) return file; // small enough
        try {
            const bitmap = await createImageBitmap(file);
            const maxEdge = 2048;
            const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height));
            if (scale >= 0.98) {
                bitmap.close();
                return file;
            }
            const w = Math.max(1, Math.round(bitmap.width * scale));
            const h = Math.max(1, Math.round(bitmap.height * scale));
            const c = document.createElement('canvas');
            c.width = w; c.height = h;
            c.getContext('2d').drawImage(bitmap, 0, 0, w, h);
            bitmap.close();
            const blob = await new Promise((res) => c.toBlob(res, 'image/jpeg', 0.85));
            if (!blob || blob.size >= file.size) return file;
            return new File([blob], (file.name || 'image').replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg' });
        } catch (_) {
            return file;
        }
    }

    async function encryptMediaBytes(arrayBuffer) {
        const key = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
        const iv = crypto.getRandomValues(new Uint8Array(12));
        const ct = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, arrayBuffer);
        const rawKey = await crypto.subtle.exportKey('raw', key);
        return {
            ciphertext: new Uint8Array(ct),
            keyB64: toB64Bytes(rawKey),
            ivB64: toB64Bytes(iv),
        };
    }

    async function decryptMediaBytes(ciphertextBuf, keyB64, ivB64) {
        const key = await crypto.subtle.importKey(
            'raw', fromB64Bytes(keyB64), { name: 'AES-GCM' }, false, ['decrypt']
        );
        const plain = await crypto.subtle.decrypt(
            { name: 'AES-GCM', iv: fromB64Bytes(ivB64) },
            key,
            ciphertextBuf
        );
        return plain;
    }

    function setUploadProgress(visible, label, ratio) {
        const wrap = document.getElementById('uploadProgressWrap');
        const lab = document.getElementById('uploadProgressLabel');
        const bar = document.getElementById('uploadProgressBar');
        if (!wrap) return;
        if (!visible) {
            wrap.classList.add('hidden');
            if (bar) bar.style.width = '0%';
            return;
        }
        wrap.classList.remove('hidden');
        if (lab && label) lab.textContent = label;
        if (bar && ratio != null) bar.style.width = Math.round(Math.max(0, Math.min(1, ratio)) * 100) + '%';
    }

    /** Одна попытка XHR-загрузки. Reject с err.status (0 = сеть/нет ответа).
     * @param {number} chatId
     * @param {Uint8Array} ciphertextBytes
     * @param {{ onProgress?: (ratio: number) => void }} [options]
     */
    function _uploadEncryptedMediaOnce(chatId, ciphertextBytes, { onProgress } = {}) {
        // XHR — чтобы был upload progress (fetch upload progress почти нигде нет)
        return new Promise((resolve, reject) => {
            const form = new FormData();
            form.append('chat_id', String(chatId));
            form.append('file', new Blob([ciphertextBytes], { type: 'application/octet-stream' }), 'blob.bin');
            const xhr = new XMLHttpRequest();
            xhr.open('POST', '/api/media/upload');
            xhr.setRequestHeader('Authorization', `Bearer ${host.getToken()}`);
            xhr.upload.onprogress = (ev) => {
                if (!ev.lengthComputable) return;
                const r = ev.loaded / ev.total;
                if (onProgress) onProgress(r);
                setUploadProgress(true, `Загрузка на сервер… ${Math.round(r * 100)}%`, r);
            };
            xhr.onload = () => {
                if (xhr.status >= 200 && xhr.status < 300) {
                    try { resolve(JSON.parse(xhr.responseText)); }
                    catch (e) { reject(e); }
                } else {
                    let detail = `Ошибка загрузки файла (${xhr.status})`;
                    try { detail = JSON.parse(xhr.responseText).detail || detail; } catch (_) {}
                    const err = Object.assign(new Error(detail), { status: xhr.status });
                    reject(err);
                }
            };
            xhr.onerror = () => {
                const err = Object.assign(new Error('Сеть: не удалось загрузить файл'), { status: 0 });
                reject(err);
            };
            xhr.send(form);
        });
    }

    /**
     * Загрузка ciphertext с bounded retry: только transient-статусы
     * (сеть/5xx/429/408), 401 → один refresh токена. Политика — в
     * media-safety.js (покрыта Node-тестами).
     * @param {number} chatId
     * @param {Uint8Array} ciphertextBytes
     * @param {{ onProgress?: (ratio: number) => void }} [options]
     */
    async function uploadEncryptedMedia(chatId, ciphertextBytes, { onProgress } = {}) {
        const maxAttempts = UPLOAD_MAX_ATTEMPTS;
        const isRetryable = isRetryableUploadStatus;
        const delayFor = uploadRetryDelayMs;
        let lastErr = null;
        for (let attempt = 1; attempt <= maxAttempts; attempt++) {
            try {
                return await _uploadEncryptedMediaOnce(chatId, ciphertextBytes, { onProgress });
            } catch (e) {
                lastErr = e;
                if (e && e.status === 401 && attempt < maxAttempts) {
                    const nt = await host.refreshAccessToken();
                    if (nt) continue;
                    throw e;
                }
                if (!e || !isRetryable(e.status) || attempt === maxAttempts) throw e;
                const wait = delayFor(attempt);
                console.warn(`media upload attempt ${attempt} failed (${e.status}), retry in ${wait}ms`);
                await new Promise((r) => setTimeout(r, wait));
                if (onProgress) onProgress(0);
            }
        }
        throw lastErr;
    }

    // Track blob: URLs on window so top-level renderMessages can revoke
    if (!window._aethraMediaUrls) window._aethraMediaUrls = new Set();
    function trackMediaUrl(url) {
        if (url && String(url).startsWith('blob:')) window._aethraMediaUrls.add(url);
        return url;
    }
    function revokeAllMediaUrls() {
        const s = window._aethraMediaUrls;
        if (!s) return;
        for (const u of s) {
            try { URL.revokeObjectURL(u); } catch (_) {}
        }
        s.clear();
    }
    window.revokeAllMediaUrls = revokeAllMediaUrls;
    // data-act targets in index.html / dynamically built media chips.
    window.onAttachFilesSelected = onAttachFilesSelected;
    window.removePendingAttachment = removePendingAttachment;

    // Decrypted-media cache (bounded LRU): full re-renders rebuild frames and
    // revoke blob URLs, but must not re-download/re-decrypt the same file.
    const MEDIA_PLAIN_CACHE_MAX_ENTRIES = 40;
    const MEDIA_PLAIN_CACHE_MAX_BYTES = 64 * 1024 * 1024;
    const _mediaPlainCache = new Map(); // key -> {plain: ArrayBuffer, bytes}
    let _mediaPlainCacheBytes = 0;

    function _mediaPlainCacheKey(meta) {
        // id уникален для файла; key/iv в ключе — защита от переиспользования id.
        return `${meta.id}:${String(meta.key || '').slice(0, 12)}:${String(meta.iv || '')}`;
    }
    function _mediaPlainCacheGet(meta) {
        const key = _mediaPlainCacheKey(meta);
        const hit = _mediaPlainCache.get(key);
        if (!hit) return null;
        _mediaPlainCache.delete(key); // LRU: touch
        _mediaPlainCache.set(key, hit);
        return hit.plain;
    }
    function _mediaPlainCacheSet(meta, plain) {
        const bytes = plain && plain.byteLength;
        if (!bytes || bytes > MEDIA_PLAIN_CACHE_MAX_BYTES) return;
        const key = _mediaPlainCacheKey(meta);
        const prev = _mediaPlainCache.get(key);
        if (prev) {
            _mediaPlainCacheBytes -= prev.bytes;
            _mediaPlainCache.delete(key);
        }
        _mediaPlainCache.set(key, { plain, bytes });
        _mediaPlainCacheBytes += bytes;
        while (
            _mediaPlainCache.size > MEDIA_PLAIN_CACHE_MAX_ENTRIES ||
            _mediaPlainCacheBytes > MEDIA_PLAIN_CACHE_MAX_BYTES
        ) {
            const [oldKey, old] = _mediaPlainCache.entries().next().value;
            _mediaPlainCache.delete(oldKey);
            _mediaPlainCacheBytes -= old.bytes;
        }
    }
    function clearMediaPlainCache() {
        _mediaPlainCache.clear();
        _mediaPlainCacheBytes = 0;
    }
    window.clearMediaPlainCache = clearMediaPlainCache;

    /**
     * Скачать и расшифровать медиа-файл с bounded retry (transient статусы +
     * один refresh на 401). Тело стримится, чтобы вызывающие могли сообщать о
     * прогрессе загрузки (важно на медленных offload-пирах, RPi через Tailscale).
     * @param {{ id, key, iv, mime, name, size? }} mediaMeta
     * @param {{ authRetried?: boolean, onProgress?: (ratio: number) => void }} [options]
     */
    async function fetchAndDecryptMedia(mediaMeta, { authRetried = false, onProgress } = {}) {
        const maxAttempts = DOWNLOAD_MAX_ATTEMPTS;
        let lastErr = null;
        for (let attempt = 1; attempt <= maxAttempts; attempt++) {
            try {
                const res = await fetch(`/api/media/${encodeURIComponent(mediaMeta.id)}`, {
                    credentials: 'include',
                    headers: { Authorization: `Bearer ${host.getToken()}` },
                });
                // 401 → one access-token refresh, then retry the whole request
                // (bounded by authRetried so a persistently-401 server cannot loop).
                if (res.status === 401 && !authRetried) {
                    const nt = await host.refreshAccessToken();
                    if (nt) return fetchAndDecryptMedia(mediaMeta, { authRetried: true, onProgress });
                }
                if (!res.ok) {
                    const err = new Error('Не удалось скачать файл (' + res.status + ')');
                    err.status = res.status;
                    throw err;
                }
                const declared = Number(res.headers.get('content-length'));
                if (Number.isFinite(declared) && declared > MEDIA_MAX_CIPHERTEXT_BYTES) {
                    throw new Error('Файл слишком большой');
                }
                // Stream the body so callers can report download progress —
                // helpful on slow offload peers (RPi over Tailscale on mobile).
                const reader = res.body.getReader();
                const chunks = [];
                let received = 0;
                while (true) {
                    const { done, value } = await reader.read();
                    if (done) break;
                    chunks.push(value);
                    received += value.length;
                    if (onProgress && Number.isFinite(declared) && declared > 0) {
                        onProgress(received / declared);
                    }
                }
                const buf = new Uint8Array(received);
                let offset = 0;
                for (const chunk of chunks) {
                    buf.set(chunk, offset);
                    offset += chunk.length;
                }
                if (buf.byteLength > MEDIA_MAX_CIPHERTEXT_BYTES) {
                    throw new Error('Файл слишком большой');
                }
                return decryptMediaBytes(buf, mediaMeta.key, mediaMeta.iv);
            } catch (e) {
                lastErr = e;
                const status = e && e.status != null ? e.status : 0; // fetch TypeError → 0 (network)
                if (status === 401) throw e; // refresh already attempted above
                if (isRetryableDownloadStatus(status) && attempt < maxAttempts) {
                    const wait = downloadRetryDelayMs(attempt);
                    console.warn(`media download attempt ${attempt} failed (${status}), retry in ${wait}ms`);
                    await new Promise((r) => setTimeout(r, wait));
                    continue;
                }
                throw e;
            }
        }
        throw lastErr;
    }

    function onAttachFilesSelected(ev) {
        const files = Array.from(ev.target.files || []);
        ev.target.value = '';
        if (!files.length) return;
        if (!host.getSelectedChatId()) {
            alert('Сначала откройте чат');
            return;
        }
        (async () => {
            for (const file of files) {
                if (file.size > MEDIA_MAX_BYTES) {
                    alert(`«${file.name}» слишком большой (макс. ${MEDIA_MAX_BYTES / (1024 * 1024)} МБ)`);
                    continue;
                }
                if (pendingAttachments.length >= 5) {
                    alert('За один раз — не больше 5 вложений');
                    break;
                }
                const meta = await makeBlurThumb(file);
                const objectUrl = URL.createObjectURL(file);
                pendingAttachments.push({
                    file,
                    kind: meta.kind,
                    thumbDataUrl: meta.thumbDataUrl,
                    objectUrl,
                    w: meta.w,
                    h: meta.h,
                });
            }
            renderAttachPreviewStrip();
        })().catch((e) => {
            console.error(e);
            alert('Не удалось подготовить файл');
        });
    }

    function removePendingAttachment(i) {
        const item = pendingAttachments[i];
        if (item?.objectUrl) URL.revokeObjectURL(item.objectUrl);
        pendingAttachments.splice(i, 1);
        renderAttachPreviewStrip();
    }

    function clearPendingAttachments() {
        for (const a of pendingAttachments) {
            if (a.objectUrl) URL.revokeObjectURL(a.objectUrl);
        }
        pendingAttachments = [];
        renderAttachPreviewStrip();
    }

    function renderAttachPreviewStrip() {
        const strip = document.getElementById('attachPreviewStrip');
        if (!strip) return;
        if (!pendingAttachments.length) {
            strip.classList.add('hidden');
            strip.textContent = '';
            return;
        }
        strip.classList.remove('hidden');
        strip.textContent = '';
        pendingAttachments.forEach((a, i) => {
            const chip = document.createElement('div');
            chip.className = 'attach-chip';
            if (a.kind === 'image') {
                const img = document.createElement('img');
                img.src = a.objectUrl;
                img.alt = '';
                chip.appendChild(img);
            } else if (a.kind === 'video') {
                const v = document.createElement('video');
                v.src = a.objectUrl;
                v.muted = true;
                chip.appendChild(v);
            } else {
                chip.className += ' flex items-center justify-center text-[10px] text-slate-300 p-1 text-center';
                chip.appendChild(document.createTextNode(a.file.name.slice(0, 18)));
            }
            const rm = document.createElement('span');
            rm.className = 'rm';
            rm.dataset.act = 'removePendingAttachment';
            rm.dataset.arg = String(i);
            rm.dataset.evt = 'click';
            rm.textContent = '×';
            chip.appendChild(rm);
            strip.appendChild(chip);
        });
    }

    function buildReplyQuoteHtml(content) {
        if (!content || !content.reply_to) return '';
        const r = content.reply_to;
        let who = 'Сообщение';
        if (Number(r.from) === Number(host.getCurrentUserId())) who = 'Вы';
        else if (r.from != null) {
          try { who = host.displayNameForUserId(r.from); } catch (_) { who = `id ${r.from}`; }
        }
        const prev = host.escHtml((r.preview || '').toString().slice(0, 80));
        return `<div class="reply-quote">
            <div class="reply-quote-author">${host.escHtml(who)}</div>
            <div class="reply-quote-text">${prev || '…'}</div>
        </div>`;
    }

    /** HTML тела сообщения после расшифровки (текст + media frame). */
    function buildMessageBodyHtml(content, msgId) {
        const parts = [];
        if (content && content.forwarded) {
            parts.push(`<div class="forwarded-label"><i data-lucide="forward" class="w-3 h-3"></i> Переслано</div>`);
        }
        const quote = buildReplyQuoteHtml(content);
        if (quote) parts.push(quote);
        if (content.media && content.media.id) {
            const m = content.media;
            const kind = content.t === 'voice' || (m.mime || '').startsWith('audio/') ? 'voice'
                       : content.t === 'image' || (m.mime || '').startsWith('image/') ? 'image'
                       : content.t === 'video' || (m.mime || '').startsWith('video/') ? 'video'
                       : 'file';
            if (kind === 'voice') {
                const dur = m.duration != null ? host.formatVoiceDuration(m.duration) : '0:00';
                const bars = Array.from({ length: 16 }, () => '<span></span>').join('');
                parts.push(`
                  <div class="voice-msg" data-media-id="${host.escHtml(m.id)}" data-msg-id="${msgId || ''}">
                    <button type="button" class="voice-play-btn" data-voice-play title="Play">
                      <i data-lucide="play" class="w-4 h-4"></i>
                    </button>
                    <div class="voice-wave">${bars}</div>
                    <span class="voice-dur" data-voice-dur>${dur}</span>
                    <audio data-media-full preload="metadata"></audio>
                    <div class="media-spinner media-spinner-inline" data-media-spinner>
                      <div class="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin"></div>
                    </div>
                  </div>`);
            } else if (kind === 'image' || kind === 'video') {
                const aspect = mediaAspectRatio(m);
                const thumbUrl = sanitizeThumbDataUrl(m.thumb);
                const thumb = thumbUrl
                    ? `<img class="media-thumb" src="${host.escHtml(thumbUrl)}" alt="">`
                    : '';
                const mediaTag = kind === 'image'
                    ? `<img class="media-full opacity-0 transition-opacity duration-300" data-media-full alt="">`
                    : `<video class="media-full opacity-0 transition-opacity duration-300" data-media-full controls playsinline></video>`;
                parts.push(`
                  <div class="media-frame" data-aspect="${aspect}" data-media-id="${host.escHtml(m.id)}" data-msg-id="${msgId || ''}">
                    ${thumb}
                    ${mediaTag}
                    <div class="media-spinner" data-media-spinner>
                      <div class="w-8 h-8 border-2 border-white/30 border-t-white rounded-full animate-spin"></div>
                    </div>
                  </div>`);
            } else {
                parts.push(`
                  <div class="media-file-card" data-media-id="${host.escHtml(m.id)}" data-msg-id="${msgId || ''}">
                    <i data-lucide="file" class="w-8 h-8 shrink-0"></i>
                    <div class="min-w-0 flex-1">
                      <p class="text-sm font-medium truncate">${host.escHtml(m.name || 'Файл')}</p>
                      <p class="text-xs opacity-70">${formatBytes(m.size || 0)}</p>
                    </div>
                    <button type="button" class="text-xs underline opacity-90" data-media-download>Скачать</button>
                  </div>`);
            }
        }
        if (content.text) {
            // Caption under media (Telegram-like) vs plain text message
            if (content.media && content.media.id) {
                parts.push(`<div class="media-caption">${host.escHtml(content.text)}</div>`);
            } else {
                parts.push(`<div class="message-text">${host.escHtml(content.text)}</div>`);
            }
        }
        return parts.join('');
    }

    /** Пустой/невалидный content не должен превращаться в пустой пузырь. */
    function hasRenderableBody(content) {
        if (!content) return false;
        if (content.text && String(content.text).length) return true;
        if (content.media && content.media.id) return true;
        if (content.reply_to) return true;
        if (content.forwarded) return true;
        return false;
    }

    /** После вставки HTML — подгрузить и расшифровать full media. */
    async function hydrateMediaIn(container, contentByMsgId) {
        // CSP-safe aspect ratio (no style= attribute)
        try {
          for (const frame of (container || document).querySelectorAll('.media-frame[data-aspect]')) {
            const a = frame.getAttribute('data-aspect');
            // Only "digits/digits" from mediaAspectRatio(); never feed
            // attacker text into the CSSOM.
            if (a && /^\d+\/\d+$/.test(a)) frame.style.aspectRatio = a.replace('/', ' / ');
          }
        } catch (_) {}

        if (!container) return;
        const frames = Array.from(container.querySelectorAll('[data-media-id]'));
        for (const frame of frames) {
            const mediaId = frame.getAttribute('data-media-id');
            const msgId = frame.getAttribute('data-msg-id');
            const content = contentByMsgId[msgId] || contentByMsgId[String(msgId)];
            if (!content?.media || content.media.id !== mediaId) continue;
            await hydrateMediaFrame(frame, content.media);
        }
        if (window.lucide) lucide.createIcons();
    }

    /** Spinner/retry area одного media-frame. */
    function _setMediaFeedback(frame, mode, mediaMeta) {
        const spinner = frame.querySelector('[data-media-spinner]');
        if (!spinner) return;
        spinner.textContent = '';
        if (mode === 'spinner') {
            const spin = document.createElement('div');
            spin.className = 'w-8 h-8 border-2 border-white/30 border-t-white rounded-full animate-spin';
            spinner.appendChild(spin);
            return;
        }
        const attempts = Number(frame.getAttribute('data-media-attempts') || 0);
        if (attempts >= MEDIA_HYDRATE_MAX_ATTEMPTS) {
            const span = document.createElement('span');
            span.className = 'text-xs text-red-300';
            span.textContent = 'Не удалось загрузить';
            spinner.appendChild(span);
            return;
        }
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'text-xs text-red-300 underline';
        btn.textContent = 'Повторить';
        spinner.appendChild(btn);
        btn.onclick = (ev) => {
            ev.stopPropagation();
            btn.disabled = true;
            hydrateMediaFrame(frame, mediaMeta);
        };
    }

    /**
     * Один media-frame. Состояние живёт на элементе (loading/done/error), так
     * что повторный hydrate не перекачивает уже показанные вложения и не
     * плодит objectURL; после MEDIA_HYDRATE_MAX_ATTEMPTS retry больше нет.
     */
    async function hydrateMediaFrame(frame, mediaMeta) {
        if (!frame || !frame.isConnected || !mediaMeta || !mediaMeta.id) return;
        const state = frame.getAttribute('data-media-state');
        if (state === 'loading' || state === 'done') return;
        const attempts = Number(frame.getAttribute('data-media-attempts') || 0);
        if (attempts >= MEDIA_HYDRATE_MAX_ATTEMPTS) {
            _setMediaFeedback(frame, 'error', mediaMeta);
            return;
        }
        frame.setAttribute('data-media-attempts', String(attempts + 1));
        frame.setAttribute('data-media-state', 'loading');
        _setMediaFeedback(frame, 'spinner');

        const fail = () => {
            if (!frame.isConnected) return;
            if (frame.getAttribute('data-media-state') === 'done') return;
            frame.setAttribute('data-media-state', 'error');
            _setMediaFeedback(frame, 'error', mediaMeta);
        };

        try {
            // Повторный полный рендер не должен снова качать/расшифровывать файл.
            let plain = _mediaPlainCacheGet(mediaMeta);
            if (!plain) {
                plain = await fetchAndDecryptMedia(mediaMeta, {
                    onProgress: (r) => {
                        if (!frame.isConnected) return;
                        const spinner = frame.querySelector('[data-media-spinner]');
                        if (spinner) {
                            spinner.textContent = '';
                            const pct = document.createElement('span');
                            pct.className = 'text-xs text-slate-300';
                            pct.textContent = `Загрузка из хранилища… ${Math.round(r * 100)}%`;
                            spinner.appendChild(pct);
                        }
                    },
                });
                _mediaPlainCacheSet(mediaMeta, plain);
            }
            if (!frame.isConnected) return;
            const blob = new Blob([plain], { type: mediaMeta.mime || 'application/octet-stream' });
            const url = trackMediaUrl(URL.createObjectURL(blob));
            const full = frame.querySelector('[data-media-full]');
            const thumb = frame.querySelector('.media-thumb');
            const spinner = frame.querySelector('[data-media-spinner]');
            const dl = frame.querySelector('[data-media-download]');
            if (dl) {
                dl.onclick = () => {
                    const a = document.createElement('a');
                    a.href = url;
                    a.download = mediaMeta.name || 'file';
                    a.click();
                };
            }
            if (!full) {
                frame.setAttribute('data-media-state', 'done');
                return;
            }
            full.src = url;
            const reveal = () => {
                full.classList.remove('opacity-0');
                if (thumb) thumb.classList.add('hidden-thumb');
                if (spinner) spinner.remove();
                frame.setAttribute('data-media-state', 'done');
            };
            full.onload = reveal;
            full.onerror = fail;
            if (full.tagName === 'VIDEO' || full.tagName === 'AUDIO') {
                full.onloadeddata = reveal;
                full.onloadedmetadata = () => {
                    reveal();
                    if (full.tagName === 'AUDIO' && Number.isFinite(full.duration)) {
                        const durEl = frame.querySelector('[data-voice-dur]');
                        if (durEl && !mediaMeta.duration) {
                            durEl.textContent = host.formatVoiceDuration(full.duration);
                        }
                    }
                };
            }
            if (full.tagName === 'IMG' && full.complete) reveal();
            // voice play/pause
            const playBtn = frame.querySelector('[data-voice-play]');
            if (playBtn && full.tagName === 'AUDIO') {
                playBtn.onclick = (ev) => {
                    ev.stopPropagation();
                    if (full.paused) {
                        document.querySelectorAll('audio[data-media-full]').forEach(a => {
                            if (a !== full) { try { a.pause(); } catch (_) {} }
                        });
                        full.play();
                        host.setLucideIcon(playBtn, 'pause', 'w-4 h-4');
                    } else {
                        full.pause();
                        host.setLucideIcon(playBtn, 'play', 'w-4 h-4');
                    }
                    if (window.lucide) lucide.createIcons();
                };
                full.onended = () => {
                    host.setLucideIcon(playBtn, 'play', 'w-4 h-4');
                };
                // spinner can go away once src set
                if (spinner) spinner.remove();
                frame.setAttribute('data-media-state', 'done');
            }
        } catch (e) {
            console.error('media hydrate failed', e);
            fail();
        }
    }


// Public API used by app.js (explicit ESM exports replace the old shared
// classic-script scope).
export {
    buildMessageBodyHtml,
    clearMediaPlainCache,
    clearPendingAttachments,
    encryptMediaBytes,
    fetchAndDecryptMedia,
    hasRenderableBody,
    hydrateMediaIn,
    maybeCompressImageFile,
    parseMessageContent,
    pendingAttachments,
    revokeAllMediaUrls,
    setUploadProgress,
    uploadEncryptedMedia,
};
