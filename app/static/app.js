
/* ===== CSP-safe event delegation (no inline handlers) ===== */
(function installGenixDelegation() {
  function dispatchAct(el, evt) {
    const act = el.getAttribute('data-act');
    if (!act) return;
    if (el.getAttribute('data-key')) {
      const need = el.getAttribute('data-key');
      if (evt.type === 'keypress' || evt.type === 'keydown') {
        if (evt.key !== need) return;
        evt.preventDefault();
      }
    }
    if (el.getAttribute('data-stop') === '1') {
      try { evt.stopPropagation(); } catch (_) {}
    }
    const arg = el.getAttribute('data-arg');
    const arg2 = el.getAttribute('data-arg2');
    const pass = el.getAttribute('data-pass');

    const fn = (typeof window[act] === 'function') ? window[act]
             : (typeof globalThis[act] === 'function' ? globalThis[act] : null);

    if (act === 'toggleClassOn') {
      el.classList.toggle('on');
      return;
    }
    if (act === 'openAttachPicker') {
      const inp = document.getElementById('attachFileInput');
      if (inp) inp.click();
      return;
    }
    if (act === 'closeSettingsOpenQrScan') {
      if (typeof closeSettings === 'function') closeSettings();
      if (typeof openQrScanModal === 'function') openQrScanModal();
      return;
    }
    if (act === 'ncEnter') {
      if (typeof _ncMode !== 'undefined' && _ncMode === 'group') {
        if (typeof addResolvedToGroup === 'function') addResolvedToGroup();
      } else if (typeof createNewChat === 'function') {
        createNewChat();
      }
      return;
    }
    if (act === 'stopVoiceRecord') {
      if (typeof stopVoiceRecord === 'function') stopVoiceRecord(arg === 'true');
      return;
    }
    if (act === 'toggleBlockUser') {
      if (typeof toggleBlockUser === 'function') {
        toggleBlockUser(arg != null ? Number(arg) : null, arg2 === 'true');
      }
      return;
    }
    if (act === 'setGroupMemberRole') {
      if (typeof setGroupMemberRole === 'function' || typeof window.setGroupMemberRole === 'function') {
        const fn = window.setGroupMemberRole || setGroupMemberRole;
        fn(arg != null ? Number(arg) : null, arg2 || 'member');
      }
      return;
    }
    if (act === 'reactOnMessage') {
      if (typeof reactEmoji === 'function') {
        reactEmoji(arg2 || '', arg != null ? Number(arg) : null);
      }
      return;
    }
    if (!fn) {
      console.warn('data-act missing function:', act);
      return;
    }
    if (pass === 'event') {
      fn(evt);
    } else if (pass === 'this') {
      fn(el);
    } else if (pass === 'value') {
      fn(el.value);
    } else if (arg != null && arg !== '') {
      // numeric args for ids
      const n = Number(arg);
      fn(Number.isFinite(n) && String(n) === String(arg) ? n : arg);
    } else {
      fn();
    }
  }

  function onEvent(evt) {
    // data-stop alone (no act)
    if (evt.type === 'click') {
      const stopper = evt.target.closest('[data-stop="1"]');
      if (stopper && !stopper.getAttribute('data-act')) {
        evt.stopPropagation();
      }
    }
    const el = evt.target.closest('[data-act]');
    if (!el) return;
    const want = el.getAttribute('data-evt') || 'click';
    // map event types
    const typeMap = {
      click: 'click', change: 'change', input: 'input',
      keypress: 'keypress', keydown: 'keydown',
    };
    if (want !== evt.type) return;
    dispatchAct(el, evt);
  }

  ['click', 'change', 'input', 'keypress', 'keydown'].forEach((type) => {
    document.addEventListener(type, onEvent, true);
  });
})();

/* Aethra client — extracted from index.html for CSP without unsafe-inline */
    let token = null;
    let currentUserId = null;
    // ==================== API BASE URL ====================
    // Все запросы используют относительный путь — работает на любом хосте/порту.
    const API = '/api';


    let socket = null;
    let wsReconnectDelay = 1000; // ms, удваивается при каждом неудачном переподключении
    let chats = [];
    let selectedChatId = null;

    function backToSidebar() {
        // Mobile: вернуть список чатов, скрыть область переписки
        const area = document.getElementById('chatArea');
        const side = document.getElementById('sidebar');
        if (area) area.classList.add('hidden');
        if (side) side.classList.remove('hidden');
        showChatEmptyState();
    }

    function showChatEmptyState() {
        const empty = document.getElementById('chatEmptyState');
        const active = document.getElementById('chatActivePanel');
        if (empty) empty.classList.remove('hidden');
        if (active) active.classList.add('hidden');
        selectedChatId = null;
        selectedMlsGroupId = null;
        const mc = document.getElementById('messagesContainer');
        if (mc) mc.textContent = '';
        if (window.lucide) try { lucide.createIcons(); } catch (_) {}
    }

    function showChatActivePanel() {
        const empty = document.getElementById('chatEmptyState');
        const active = document.getElementById('chatActivePanel');
        if (empty) empty.classList.add('hidden');
        if (active) {
            active.classList.remove('hidden');
            active.classList.add('flex');
        }
        if (window.lucide) try { lucide.createIcons(); } catch (_) {}
    }

    let selectedMlsGroupId = null;

    let messagesCache = {};
    let unreadByChat = {};   // chatId -> count
    let chatPreview = {};    // chatId -> { text, at } last message preview
 

    let messagesMap = {};
    let currentContextMessage = null;
    let replyMessage = null;
    let editingMessageId = null; // server id while editing
    const LOCAL_HIDDEN_KEY = 'aethra_hidden_msgs'; // delete-for-me

    

    // ==================== REAL MLS ====================
    let aethraMLS = null;

    let _accountKeyReady = false; // true после успешного ensureAccountKey()+publishKeyPackage()

    function showCryptoBoot(title, hint) {
      const el = document.getElementById('cryptoBootOverlay');
      const t = document.getElementById('cryptoBootTitle');
      const h = document.getElementById('cryptoBootHint');
      if (t && title) t.textContent = title;
      if (h && hint) h.textContent = hint;
      if (el) el.classList.remove('hidden');
    }
    function hideCryptoBoot() {
      const el = document.getElementById('cryptoBootOverlay');
      if (el) el.classList.add('hidden');
    }
    function requireCryptoReady(actionLabel) {
      if (_accountKeyReady && aethraMLS?.initialized) return true;
      alert(
        (actionLabel || 'Это действие') +
        ' недоступно, пока не настроен recovery-ключ.\n' +
        'Дождитесь окончания настройки или перезайдите в аккаунт.'
      );
      // Повторная попытка инициализации — на случай, если прошлый init упал.
      if (!_accountKeyReady) {
        showCryptoBoot('Настройка шифрования…', 'Повторяем подготовку ключей…');
        initMLS().finally(() => {
          if (_accountKeyReady) hideCryptoBoot();
        });
      }
      return false;
    }

    async function initMLS() {
        // Проверяем именно .initialized, а не просто наличие объекта.
        // Если предыдущий вызов упал, aethraMLS может быть ненулевым (объект существует),
        // но initialized = false — нужно дать ему ещё одну попытку.
        // _accountKeyReady проверяем отдельно: WASM мог успешно инициализироваться,
        // а recovery-ключ — нет (см. второй try/catch ниже), и тогда нужно повторить
        // именно эту часть при следующем вызове initMLS(), не трогая WASM повторно.
        if (aethraMLS?.initialized && _accountKeyReady) return;

        console.log("⏳ Инициализация GenixMLS...");
        // Параллельно с WASM — bip39 для recovery (если ещё не предзагружен).
        if (typeof _loadBip39 === 'function') { _loadBip39().catch(() => {}); }

        // mls-client.js загружается как <script type="module">, а autoLogin() вызывается
        // из window.onload — модуль гарантированно уже выполнен к этому моменту, поэтому
        // window.aethraMLS уже существует (без хрупкого опроса по таймауту).
        aethraMLS = window.aethraMLS;

        if (!aethraMLS) {
            console.error("❌ Не удалось загрузить GenixMLS");
            return;
        }

        if (!aethraMLS.initialized) {
            try {
                await ensureAccountKey();
                const persistOpts = await _mlsPersistOpts();
                await aethraMLS.init(String(currentUserId), persistOpts);
                console.log("✅ GenixMLS успешно инициализирован (OpenMLS-WASM, Identity создана)");
            } catch (err) {
                console.error("❌ GenixMLS.init() упал:", err);
                // Сбрасываем в null, чтобы следующий вызов initMLS() (или selectChat)
                // не наткнулся на гварду выше и смог сделать новую попытку инициализации.
                return;
            }
        }

        try {
            // Убеждаемся, что account-level recovery-ключ есть локально (первый
            // запуск → setup с показом фразы; новое устройство → запрос фразы).
            // Делать это нужно ДО publishKeyPackage(), т.к. он публикует ECDH
            // публичный ключ, который берётся из этого же account-key.
            await ensureAccountKey();
            // Публикуем свой KeyPackage, чтобы другие пользователи могли добавить нас в MLS-группу.
            // Без этого шага никто не сможет вызвать propose_and_commit_add() с нашим ключом.
            await publishKeyPackage();
            _accountKeyReady = true;
        } catch (err) {
            console.error("❌ Не удалось настроить recovery-ключ истории:", err);
            _accountKeyReady = false;
            // Раньше здесь был soft-fail («чат работает без истории») — из-за этого
            // пользователь успевал создать чаты без account-key, и они оказывались
            // сломанными навсегда. Теперь пробрасываем ошибку наверх: completeLogin/
            // autoLogin держат UI заблокированным, пока recovery не завершён.
            throw err;
        }
    }

    // ==================== DECRYPT ====================
    // Реальная расшифровка идёт локально через OpenMLS-WASM — сервер ciphertext не трогает.
    // mlsCache хранит локальный кэш plaintext-ов в рамках текущей вкладки/сессии:
    //  - свои собственные отправленные сообщения (мы их никогда не "расшифровываем" повторно,
    //    OpenMLS process_message() предназначен для ВХОДЯЩИХ от других участников);
    //  - уже расшифрованные чужие сообщения (чтобы повторная отрисовка не дёргала process_message
    //    дважды на одно и то же application-сообщение, что привело бы к ошибке несовпадения эпохи).
    const mlsPlaintextCache = {}; // messageId -> текст

    // ==================== СТАБИЛЬНЫЙ КЛЮЧ ИСТОРИИ (ECDH + AES-GCM) ====================
    //
    // Проблема export_key(): ключ зависит от эпохи MLS-группы. При каждом
    // re-join основатель создаёт новый commit → эпоха меняется → ключ меняется →
    // история прошлых сообщений недоступна.
    //
    // Решение: один стабильный AES-256 ключ на всю жизнь группы.
    // - Основатель генерирует его при foundGroup() и шифрует под ECDH-публичный ключ
    //   каждого участника (ECDH-HKDF + AES-GCM "конверт").
    // - Зашифрованные конверты хранятся на сервере в таблице history_key_envelopes.
    // - Сервер видит только зашифрованный конверт — открытый AES-ключ истории он не знает.
    // - ECDH-keypair, которым заворачиваются эти конверты — account-level секрет
    //   (см. docs/aethra-recovery-design.md), а не per-device: он переживает смену
    //   устройства через recovery-фразу (BIP39, 12 слов). Локально кэшируется в
    //   IndexedDB; на новом устройстве восстанавливается фразой из зашифрованного
    //   бэкапа на сервере (см. RecoveryRequiredError / recoverOnNewDevice ниже).

    const _historyKeyCache  = {}
    const IDB_HISTORY_PREFIX = 'history-key:';

    async function _idbGetHistoryKeyBytes(mlsGroupId) {
        try {
            const row = await idbGetKeypair(IDB_HISTORY_PREFIX + mlsGroupId);
            if (row && row.raw) return fromB64(row.raw);
        } catch (_) {}
        return null;
    }
    async function _idbPutHistoryKeyBytes(mlsGroupId, rawBytes) {
        try {
            await idbPutKeypair(IDB_HISTORY_PREFIX + mlsGroupId, { raw: toB64(rawBytes) });
        } catch (e) {
            console.warn('не удалось сохранить history-key в IDB:', e);
        }
    }
    async function _cryptoKeyFromRaw(rawBytes) {
        return crypto.subtle.importKey('raw', rawBytes, { name: 'AES-GCM' }, true, ['encrypt', 'decrypt']);
    }
; // mlsGroupId -> CryptoKey (AES-GCM)

    function toB64(buf) {
        let u8;
        if (buf instanceof ArrayBuffer) u8 = new Uint8Array(buf);
        else if (buf instanceof Uint8Array) u8 = buf;
        else u8 = new Uint8Array(buf.buffer, buf.byteOffset || 0, buf.byteLength != null ? buf.byteLength : buf.length);
        let s = '';
        const chunk = 0x8000;
        for (let i = 0; i < u8.length; i += chunk) {
            s += String.fromCharCode.apply(null, u8.subarray(i, i + chunk));
        }
        return btoa(s);
    }
    function fromB64(b64) {
        if (!b64) return new Uint8Array(0);
        const bin = atob(String(b64).replace(/-/g, '+').replace(/_/g, '/'));
        const u8 = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
        return u8;
    }

    /**
     * HKDF-SHA-256 → AES-GCM-256 from raw ECDH bits.
     * Domain-separated via `info`. Salt is 32 zero bytes (static, public).
     * Trade-off vs raw deriveKey(ECDH→AES): explicit KDF + info string so
     * the same ECDH secret cannot be reused as a history key, persist key,
     * and QR payload key. Envelope v2 is prefixed with 0x02; decrypt falls
     * back to v1 (raw deriveKey) so existing history stays readable.
     */
    async function hkdfAesGcmFromBits(bits, info, usages) {
        const base = await crypto.subtle.importKey('raw', bits, 'HKDF', false, ['deriveKey']);
        return crypto.subtle.deriveKey(
            {
                name: 'HKDF',
                hash: 'SHA-256',
                salt: new Uint8Array(32),
                info: new TextEncoder().encode(info),
            },
            base,
            { name: 'AES-GCM', length: 256 },
            false,
            usages
        );
    }

    async function ecdhHkdfAesKey(privateKey, publicKey, info, usages) {
        // ECDH → raw bits → HKDF-SHA-256 → AES-GCM. Requires deriveBits on privateKey.
        // (Callers should import account keys with ['deriveKey','deriveBits'] after
        // stripping JWK key_ops — see getOrCreateEcdhKeyPair.)
        const bits = await crypto.subtle.deriveBits(
            { name: 'ECDH', public: publicKey },
            privateKey,
            256
        );
        return hkdfAesGcmFromBits(bits, info, usages);
    }

    /** Кидается, когда локального account-key нет — нужен либо setup (первый
     *  запуск), либо recovery-фраза (новое устройство). См. ensureAccountKey(). */
    class RecoveryRequiredError extends Error {
        constructor() { super('Account recovery key not found locally'); this.name = 'RecoveryRequiredError'; }
    }

    // ---------- IndexedDB: account key + outbox (очередь исходящих) ----------
    const IDB_NAME  = 'aethra';
    const IDB_STORE = 'keys';
    const IDB_OUTBOX = 'outbox';
    const IDB_KEY   = 'account_recovery_key';
    const IDB_VERSION = 2;

    function _idbOpen() {
        return new Promise((resolve, reject) => {
            const req = indexedDB.open(IDB_NAME, IDB_VERSION);
            req.onupgradeneeded = (ev) => {
                const db = req.result;
                if (!db.objectStoreNames.contains(IDB_STORE)) {
                    db.createObjectStore(IDB_STORE);
                }
                if (!db.objectStoreNames.contains(IDB_OUTBOX)) {
                    // keyPath = client_msg_id (uuid), index by chat_id
                    const store = db.createObjectStore(IDB_OUTBOX, { keyPath: 'client_msg_id' });
                    store.createIndex('chat_id', 'chat_id', { unique: false });
                    store.createIndex('created_at', 'created_at', { unique: false });
                }
            };
            req.onsuccess = () => resolve(req.result);
            req.onerror   = () => reject(req.error);
        });
    }

    async function idbGetKeypair(key) {
        const db = await _idbOpen();
        return new Promise((resolve, reject) => {
            const tx  = db.transaction(IDB_STORE, 'readonly');
            const req = tx.objectStore(IDB_STORE).get(key);
            req.onsuccess = () => resolve(req.result || null);
            req.onerror   = () => reject(req.error);
        });
    }

    async function idbPutKeypair(key, value) {
        const db = await _idbOpen();
        return new Promise((resolve, reject) => {
            const tx  = db.transaction(IDB_STORE, 'readwrite');
            tx.objectStore(IDB_STORE).put(value, key);
            tx.oncomplete = () => resolve();
            tx.onerror    = () => reject(tx.error);
        });
    }

    // ---- Outbox (offline / retry queue) ----
    async function outboxPut(item) {
        const db = await _idbOpen();
        return new Promise((resolve, reject) => {
            const tx = db.transaction(IDB_OUTBOX, 'readwrite');
            tx.objectStore(IDB_OUTBOX).put(item);
            tx.oncomplete = () => resolve();
            tx.onerror = () => reject(tx.error);
        });
    }

    async function outboxDelete(clientMsgId) {
        const db = await _idbOpen();
        return new Promise((resolve, reject) => {
            const tx = db.transaction(IDB_OUTBOX, 'readwrite');
            tx.objectStore(IDB_OUTBOX).delete(clientMsgId);
            tx.oncomplete = () => resolve();
            tx.onerror = () => reject(tx.error);
        });
    }

    async function outboxList() {
        const db = await _idbOpen();
        return new Promise((resolve, reject) => {
            const tx = db.transaction(IDB_OUTBOX, 'readonly');
            const req = tx.objectStore(IDB_OUTBOX).getAll();
            req.onsuccess = () => {
                const rows = req.result || [];
                rows.sort((a, b) => (a.created_at || 0) - (b.created_at || 0));
                resolve(rows);
            };
            req.onerror = () => reject(req.error);
        });
    }

    async function outboxCount() {
        const rows = await outboxList();
        const uid = currentUserId != null ? Number(currentUserId) : null;
        if (uid == null) return 0;
        return rows.filter(it => Number(it.user_id) === uid).length;
    }

    /** Удалить из outbox чужие (после смены аккаунта на том же origin). */
    async function outboxPurgeOtherUsers() {
        const uid = currentUserId != null ? Number(currentUserId) : null;
        if (uid == null) return;
        const rows = await outboxList();
        for (const it of rows) {
            if (it.user_id != null && Number(it.user_id) !== uid) {
                try { await outboxDelete(it.client_msg_id); } catch (_) {}
            }
        }
    }

    let _flushOutboxRunning = false;
    let _networkOnline = typeof navigator !== 'undefined' ? navigator.onLine : true;

    // ---- Outbox auto-retry (Sprint D): timer + exponential backoff ----
    // Event-driven flush (online / WS reconnect / login) остаётся; таймер
    // добивает случаи, когда сеть «есть», но сервер/WS ещё не готовы.
    const OUTBOX_BACKOFF_MIN_MS = 3000;   // 3s
    const OUTBOX_BACKOFF_MAX_MS = 120000; // 2 min
    let _outboxRetryTimer = null;
    let _outboxBackoffMs = 0;             // 0 = ещё не бампили; следующий delay = MIN
    let _outboxNextRetryAt = 0;           // epoch ms, для бейджа

    function _clearOutboxRetryTimer() {
        if (_outboxRetryTimer != null) {
            clearTimeout(_outboxRetryTimer);
            _outboxRetryTimer = null;
        }
    }

    function _resetOutboxBackoff() {
        _outboxBackoffMs = 0;
        _outboxNextRetryAt = 0;
        _clearOutboxRetryTimer();
    }

    function _bumpOutboxBackoff() {
        if (_outboxBackoffMs <= 0) {
            _outboxBackoffMs = OUTBOX_BACKOFF_MIN_MS;
        } else {
            _outboxBackoffMs = Math.min(_outboxBackoffMs * 2, OUTBOX_BACKOFF_MAX_MS);
        }
    }

    /**
     * Поставить отложенный flush. Не ставит второй таймер, если уже ждём.
     * force=true — перезапланировать с текущим backoff (после неудачи).
     */
    function _scheduleOutboxRetry({ force = false } = {}) {
        if (!token) return;
        if (typeof navigator !== 'undefined' && !navigator.onLine) {
            // online-listener сам вызовет flush
            return;
        }
        if (_outboxRetryTimer != null && !force) return;
        _clearOutboxRetryTimer();
        const delay = _outboxBackoffMs > 0 ? _outboxBackoffMs : OUTBOX_BACKOFF_MIN_MS;
        _outboxNextRetryAt = Date.now() + delay;
        _outboxRetryTimer = setTimeout(() => {
            _outboxRetryTimer = null;
            _outboxNextRetryAt = 0;
            flushOutbox().catch(() => {});
        }, delay);
        // обновить бейдж с «через Ns»
        updateOutboxBadge().catch(() => {});
    }

    /** Установить lucide-иконку в элемент без innerHTML. */
    function setLucideIcon(iconEl, name, extraClass) {
        if (!iconEl) return;
        iconEl.textContent = '';
        const i = document.createElement('i');
        i.dataset.lucide = name;
        i.className = extraClass || '';
        iconEl.appendChild(i);
        if (window.lucide) lucide.createIcons();
    }

    /** Создать элемент статуса сообщения через DOM (без innerHTML). */
    function buildStatusEl(status, chatId) {
        const cid = chatId != null ? chatId : selectedChatId;
        const ch = (typeof chats !== 'undefined' ? chats : []).find(c => Number(c.id) === Number(cid));
        if (ch && ch.chat_type === 'channel') return null;
        const s = (status || 'sent').toLowerCase();
        let cls, title, text;
        if (s === 'pending' || s === 'queued' || s === 'sending') { cls = 'msg-status msg-status-pending'; title = 'Ожидает отправки'; text = '◷'; }
        else if (s === 'failed') { cls = 'msg-status msg-status-failed'; title = 'Ошибка отправки — нажмите, чтобы повторить'; text = '!'; }
        else if (s === 'read') { cls = 'msg-status msg-status-read'; title = 'Прочитано'; text = '✓✓'; }
        else if (s === 'delivered') { cls = 'msg-status msg-status-delivered'; title = 'Доставлено'; text = '✓✓'; }
        else { cls = 'msg-status msg-status-sent'; title = 'Отправлено'; text = '✓'; }
        const el = document.createElement('span');
        el.className = cls;
        el.title = title;
        el.textContent = text;
        return el;
    }

    function updateMessageStatusUi(messageId, status) {
        if (messageId == null) return;
        const el = document.querySelector(`[data-message-id="${messageId}"] .msg-status`);
        if (!el) return;
        const cid = (typeof chats !== 'undefined' ? chats : []).find(c => Number(c.id) === Number(selectedChatId));
        if (cid && cid.chat_type === 'channel') { el.remove(); return; }
        const s = (status || 'sent').toLowerCase();
        let cls, title, text;
        if (s === 'pending' || s === 'queued' || s === 'sending') { cls = 'msg-status msg-status-pending'; title = 'Ожидает отправки'; text = '◷'; }
        else if (s === 'failed') { cls = 'msg-status msg-status-failed'; title = 'Ошибка отправки — нажмите, чтобы повторить'; text = '!'; }
        else if (s === 'read') { cls = 'msg-status msg-status-read'; title = 'Прочитано'; text = '✓✓'; }
        else if (s === 'delivered') { cls = 'msg-status msg-status-delivered'; title = 'Доставлено'; text = '✓✓'; }
        else { cls = 'msg-status msg-status-sent'; title = 'Отправлено'; text = '✓'; }
        el.className = cls;
        el.title = title;
        el.textContent = text;
    }

    function setNetworkBanner(online) {
        let bar = document.getElementById('networkBanner');
        if (!bar) {
            bar = document.createElement('div');
            bar.id = 'networkBanner';
            bar.className = 'hidden fixed top-0 left-0 right-0 z-[90] text-center text-sm py-2 px-3 font-medium';
            document.body.appendChild(bar);
        }
        if (online) {
            bar.classList.add('hidden');
            bar.textContent = '';
        } else {
            bar.classList.remove('hidden');
            bar.className = 'fixed top-0 left-0 right-0 z-[90] text-center text-sm py-2 px-3 font-medium bg-amber-600/95 text-white';
            bar.textContent = 'Нет сети — сообщения уйдут, когда появится соединение';
        }
        // Outbox badge near input
        updateOutboxBadge();
    }

    async function updateOutboxBadge() {
        let badge = document.getElementById('outboxBadge');
        if (!badge) {
            const inputRow = document.querySelector('#messageInput')?.parentElement;
            if (inputRow) {
                badge = document.createElement('button');
                badge.id = 'outboxBadge';
                badge.type = 'button';
                badge.className = 'hidden absolute -top-7 right-3 text-xs px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/40';
                badge.title = 'Повторить отправку очереди';
                badge.onclick = () => {
                    // Ручной retry: сбрасываем backoff и пробуем сразу
                    _resetOutboxBackoff();
                    flushOutbox();
                };
                inputRow.style.position = 'relative';
                inputRow.appendChild(badge);
            }
        }
        if (!badge) return;
        try {
            const n = await outboxCount();
            if (n > 0) {
                badge.classList.remove('hidden');
                let label = n === 1 ? '1 в очереди' : `${n} в очереди`;
                if (_outboxNextRetryAt > Date.now() && !_flushOutboxRunning) {
                    const sec = Math.max(1, Math.ceil((_outboxNextRetryAt - Date.now()) / 1000));
                    label += ` · через ${sec}с`;
                } else if (_flushOutboxRunning) {
                    label += ' · отправка…';
                }
                badge.textContent = label;
            } else {
                badge.classList.add('hidden');
            }
        } catch (_) {}
    }

    async function flushOutbox() {
        if (_flushOutboxRunning || !token) return;
        if (typeof navigator !== 'undefined' && !navigator.onLine) {
            setNetworkBanner(false);
            // Таймер не помогает offline — ждём event online
            _clearOutboxRetryTimer();
            _outboxNextRetryAt = 0;
            await updateOutboxBadge();
            return;
        }
        _flushOutboxRunning = true;
        // Идёт активная попытка — не копим параллельный таймер
        _clearOutboxRetryTimer();
        _outboxNextRetryAt = 0;
        let hadFailure = false;
        let remaining = 0;
        try {
            const uid = currentUserId != null ? Number(currentUserId) : null;
            if (uid == null) return;
            const items = (await outboxList()).filter(it => Number(it.user_id) === uid);
            for (const item of items) {
                try {
                    updateMessageStatusUi(item.client_msg_id, 'sending');
                    const sent = await _deliverToServer(item);
                    const serverId = sent && typeof sent === 'object' ? sent.id : sent;
                    await outboxDelete(item.client_msg_id);
                    // Обновляем DOM: client id → server id
                    _applySentMetaToUi(item.client_msg_id, serverId, sent);
                    if (item.chat_id && messagesCache[item.chat_id]) {
                        const cached = messagesCache[item.chat_id].find(
                            m => m.client_msg_id === item.client_msg_id || m.id === item.client_msg_id
                        );
                        if (cached) {
                            cached.id = serverId;
                            cached.message_id = serverId;
                            cached.status = 'sent';
                            if (sent && sent.expires_at) cached.expires_at = sent.expires_at;
                            if (serverId != null) mlsPlaintextCache[serverId] = item.plainText;
                        }
                    }
                    updateMessageStatusUi(serverId != null ? serverId : item.client_msg_id, 'sent');
                } catch (e) {
                    console.warn('Outbox flush failed for', item.client_msg_id, e);
                    updateMessageStatusUi(item.client_msg_id, 'failed');
                    hadFailure = true;
                    // оставляем в очереди, попробуем позже (backoff)
                }
            }
            remaining = (await outboxList()).filter(it => Number(it.user_id) === uid).length;
        } finally {
            _flushOutboxRunning = false;
            if (remaining === 0) {
                // Очередь пуста — сбрасываем backoff
                _resetOutboxBackoff();
            } else {
                // Есть неотправлённые: бамп backoff и таймер
                if (hadFailure) _bumpOutboxBackoff();
                else if (_outboxBackoffMs <= 0) _outboxBackoffMs = OUTBOX_BACKOFF_MIN_MS;
                _scheduleOutboxRetry({ force: true });
            }
            await updateOutboxBadge();
        }
    }

    function _installNetworkListeners() {
        window.addEventListener('online', () => {
            _networkOnline = true;
            setNetworkBanner(true);
            // Сеть вернулась — сброс backoff и немедленный flush
            _resetOutboxBackoff();
            flushOutbox();
        });
        window.addEventListener('offline', () => {
            _networkOnline = false;
            setNetworkBanner(false);
            _clearOutboxRetryTimer();
            _outboxNextRetryAt = 0;
            updateOutboxBadge().catch(() => {});
        });
        setNetworkBanner(typeof navigator !== 'undefined' ? navigator.onLine : true);
    }
    // install once DOM ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', () => {
            _installNetworkListeners();
            showChatEmptyState();
        });
    } else {
        _installNetworkListeners();
        showChatEmptyState();
    }

    let _accountKeyCache = null; // { publicKey, privateKey } CryptoKey — в памяти текущей вкладки

    /**
     * Получить account-level ECDH keypair из кэша (память → IndexedDB).
     * Если его нигде нет локально — бросает RecoveryRequiredError. Раньше
     * (per-device схема) в этом случае просто генерировался новый keypair;
     * теперь так делать нельзя — новый keypair не сможет развернуть уже
     * существующие на сервере history_key_envelope. Решение принимает
     * ensureAccountKey() (setup для первого устройства / recovery для нового).
     */
    async function getOrCreateEcdhKeyPair() {
        if (_accountKeyCache) return _accountKeyCache;

        const stored = await idbGetKeypair(IDB_KEY).catch(() => null);
        if (stored) {
            try {
                // Strip key_ops — old keys had only deriveKey; same P-256 material
                // supports deriveBits once key_ops is cleared on import.
                const pubJwk = { ...(stored.pub || {}) };
                const privJwk = { ...(stored.priv || {}) };
                delete pubJwk.key_ops; delete pubJwk.ext;
                delete privJwk.key_ops; delete privJwk.ext;

                const publicKey = await crypto.subtle.importKey(
                    'jwk', pubJwk, { name: 'ECDH', namedCurve: 'P-256' }, true, []
                );
                let privateKey;
                try {
                    privateKey = await crypto.subtle.importKey(
                        'jwk', privJwk, { name: 'ECDH', namedCurve: 'P-256' }, true,
                        ['deriveKey', 'deriveBits']
                    );
                } catch (_) {
                    privateKey = await crypto.subtle.importKey(
                        'jwk', privJwk, { name: 'ECDH', namedCurve: 'P-256' }, true,
                        ['deriveKey']
                    );
                }
                _accountKeyCache = { publicKey, privateKey };
                try {
                    const pub = await crypto.subtle.exportKey('jwk', publicKey);
                    const priv = await crypto.subtle.exportKey('jwk', privateKey);
                    delete pub.key_ops; delete priv.key_ops;
                    await idbPutKeypair(IDB_KEY, { pub, priv });
                } catch (_) {}
                return _accountKeyCache;
            } catch (_) { /* повреждены — упадём в RecoveryRequiredError ниже */ }
        }
        throw new RecoveryRequiredError();
    }

    /** Вернуть base64(JWK публичного ECDH ключа) для публикации. */
    async function getEcdhPublicKeyB64() {
        const kp  = await getOrCreateEcdhKeyPair();
        const jwk = await crypto.subtle.exportKey('jwk', kp.publicKey);
        return btoa(JSON.stringify(jwk));
    }

    async function _cacheAccountKeypair(kp) {
        _accountKeyCache = kp;
        const pub  = await crypto.subtle.exportKey('jwk', kp.publicKey);
        const priv = await crypto.subtle.exportKey('jwk', kp.privateKey);
        delete pub.key_ops; delete priv.key_ops;
        await idbPutKeypair(IDB_KEY, { pub, priv });
    }

    // ---------- BIP39 recovery-фраза ----------
    // Библиотека @scure/bip39 (Paul Miller, MIT, аудит Cure53): маленькая,
    // без зависимостей, зашитый английский wordlist на 2048 слов. Грузим
    // динамическим import() — основной <script> в этом файле не type="module".
    let _bip39 = null, _bip39Wordlist = null;
    let _bip39LoadPromise = null;
    async function _loadBip39() {
        if (_bip39) return;
        if (_bip39LoadPromise) return _bip39LoadPromise;
        const BIP39_VERSION = '2.2.0';
        _bip39LoadPromise = (async () => {
            // Self-hosted bundles (security audit): no esm.sh supply chain on recovery phrases.
            const [mod, wl] = await Promise.all([
                import('/static/vendor/bip39.js'),
                import('/static/vendor/bip39-english.js'),
            ]);
            _bip39 = mod;
            _bip39Wordlist = wl.wordlist;
        })();
        try {
            await _bip39LoadPromise;
        } catch (e) {
            _bip39LoadPromise = null;
            throw e;
        }
    }
    // Предзагрузка при открытии страницы логина — bip39 уже в кэше к моменту
    // регистрации/входа, и recovery-фраза появляется без ожидания CDN.
    _loadBip39().catch((e) => console.warn('bip39 preload:', e));

    /** Ключ обёртки (AES-GCM) из recovery-фразы + соли, см. §7 дизайн-документа. */
    async function deriveWrapKey(seed, salt, kdfParams = { algo: 'PBKDF2-SHA256', iterations: 600000 }) {
        const baseKey = await crypto.subtle.importKey('raw', seed, 'PBKDF2', false, ['deriveKey']);
        return crypto.subtle.deriveKey(
            { name: 'PBKDF2', salt, iterations: kdfParams.iterations, hash: 'SHA-256' },
            baseKey,
            { name: 'AES-GCM', length: 256 },
            false,
            ['encrypt', 'decrypt']
        );
    }

    const CURRENT_KDF_ITERATIONS = 600000;

    /**
     * Первый запуск на первом устройстве: генерируем recovery-фразу + НАСТОЯЩИЙ
     * account-level ECDH keypair (не деривация из фразы — фраза только шифрует
     * бэкап), публикуем зашифрованную копию на сервер, показываем фразу один раз.
     * См. §6.1 дизайн-документа.
     */
    async function setupRecovery() {
        showCryptoBoot('Генерируем recovery-фразу…', 'Ещё мгновение — сейчас покажем 12 слов для записи.');
        await _loadBip39();
        const mnemonic = _bip39.generateMnemonic(_bip39Wordlist); // 128 бит энтропии, 12 слов

        // PBKDF2 (600k) + запись на сервер идут ПАРАЛЛЕЛЬНО с показом фразы:
        // пользователь уже читает/записывает слова, пока крутится KDF.
        // Раньше модалка открывалась только после ~5–15с PBKDF2 — отсюда «фраза
        // появляется очень долго».
        const persistPromise = (async () => {
            const seed = await _bip39.mnemonicToSeed(mnemonic);
            const kdfSalt = crypto.getRandomValues(new Uint8Array(16));
            const wrapKey = await deriveWrapKey(seed, kdfSalt, { iterations: CURRENT_KDF_ITERATIONS });

            const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']);

            const rawPriv = await crypto.subtle.exportKey('pkcs8', kp.privateKey);
            const nonce   = crypto.getRandomValues(new Uint8Array(12));
            const wrapped = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, wrapKey, rawPriv);

            const res = await fetch('/api/recovery/setup', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({
                    public_key_jwk: await crypto.subtle.exportKey('jwk', kp.publicKey),
                    wrapped_private_key: toB64(wrapped),
                    wrap_nonce: toB64(nonce),
                    kdf_salt: toB64(kdfSalt),
                    kdf_params: { algo: 'PBKDF2-SHA256', iterations: CURRENT_KDF_ITERATIONS, version: 1 },
                }),
            });
            if (!res.ok && res.status !== 409) {
                throw new Error(`Не удалось сохранить recovery-бэкап на сервере: ${res.status}`);
            }
            await _cacheAccountKeypair(kp);
        })();

        // Показать слова сразу после генерации mnemonic (без ожидания KDF).
        await showRecoveryPhraseModal(mnemonic);
        // Если пользователь нажал «Продолжить» раньше, чем закончился KDF —
        // дожидаемся, иначе account-key ещё не готов.
        await persistPromise;
    }

    /**
     * Новое устройство / очищенное хранилище: разворачиваем приватник по
     * введённой фразе. AES-GCM сам провалидирует правильность фразы —
     * неверная фраза даёт неверный wrapKey → decrypt бросает исключение,
     * а не тихо возвращает мусор. См. §6.3 дизайн-документа.
     */
    async function recoverOnNewDevice(mnemonicInput) {
        await _loadBip39();
        const mnemonic = mnemonicInput.trim().toLowerCase().replace(/\s+/g, ' ');

        const res = await fetch('/api/recovery/backup', {
            headers: { Authorization: `Bearer ${token}` },
        });
        if (res.status === 429) throw new Error('Слишком много попыток восстановления. Попробуйте позже.');
        if (!res.ok) throw new Error('Бэкап не найден на сервере');
        const backup = await res.json();

        const seed = await _bip39.mnemonicToSeed(mnemonic);
        const wrapKey = await deriveWrapKey(seed, fromB64(backup.kdf_salt), backup.kdf_params);

        let rawPriv;
        try {
            rawPriv = await crypto.subtle.decrypt(
                { name: 'AES-GCM', iv: fromB64(backup.wrap_nonce) },
                wrapKey,
                fromB64(backup.wrapped_private_key)
            );
        } catch (e) {
            throw new Error('Неверная recovery-фраза');
        }

        // extractable: true — этот приватник сразу пойдёт в _cacheAccountKeypair(),
        // которая делает exportKey('jwk', ...), чтобы закэшировать его в IndexedDB.
        // С false здесь exportKey бросает "operation is not supported by the
        // underlying object" (ключ не extractable).
        const privateKey = await crypto.subtle.importKey(
            'pkcs8', rawPriv, { name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']
        );
        const publicKey = await crypto.subtle.importKey(
            'jwk', backup.public_key_jwk, { name: 'ECDH', namedCurve: 'P-256' }, true, []
        );

        await _cacheAccountKeypair({ privateKey, publicKey });

        // Задел на будущее (§6.4): если когда-нибудь понадобится поднять
        // iterations, здесь можно сравнить backup.kdf_params.version с текущей
        // рекомендуемой версией и молча вызвать /api/recovery/rotate.
    }

    /**
     * "У меня нет фразы" на новом устройстве: осознанно жертвуем всей старой
     * историей (она навсегда останется недоступной — см. §9, это ожидаемое
     * поведение, не баг) и начинаем с чистого account-key. Использует тот же
     * /api/recovery/rotate эндпоинт, что и обычная ротация KDF-параметров.
     */
    async function resetRecoveryDiscardingHistory() {
        const password = prompt('Введите пароль аккаунта для сброса recovery-фразы:');
        if (!password) throw new Error('Нужен пароль');

        const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']);

        await _loadBip39();
        const mnemonic = _bip39.generateMnemonic(_bip39Wordlist);
        const seed = await _bip39.mnemonicToSeed(mnemonic);
        const kdfSalt = crypto.getRandomValues(new Uint8Array(16));
        const wrapKey = await deriveWrapKey(seed, kdfSalt, { iterations: CURRENT_KDF_ITERATIONS });

        const rawPriv = await crypto.subtle.exportKey('pkcs8', kp.privateKey);
        const nonce   = crypto.getRandomValues(new Uint8Array(12));
        const wrapped = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, wrapKey, rawPriv);

        const res = await fetch('/api/recovery/rotate', {
            method: 'POST',
            credentials: 'include',
            headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
            body: JSON.stringify({
                public_key_jwk: await crypto.subtle.exportKey('jwk', kp.publicKey),
                wrapped_private_key: toB64(wrapped),
                wrap_nonce: toB64(nonce),
                kdf_salt: toB64(kdfSalt),
                kdf_params: { algo: 'PBKDF2-SHA256', iterations: CURRENT_KDF_ITERATIONS, version: 1 },
                password,
            }),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || `Не удалось сбросить recovery: ${res.status}`);
        }

        await _cacheAccountKeypair(kp);
        await showRecoveryPhraseModal(mnemonic);
    }

    /**
     * Гарантирует, что account-level ключ есть локально: если нет — решает,
     * нужен ли setup (первый запуск, на сервере ещё нет бэкапа) или recovery
     * (новое устройство, бэкап на сервере уже есть) и показывает нужный UI.
     * Вызывается из initMLS() перед publishKeyPackage().
     */
    async function ensureAccountKey() {
        try {
            await getOrCreateEcdhKeyPair();
        } catch (e) {
            if (!(e instanceof RecoveryRequiredError)) throw e;

            const res = await fetch('/api/recovery/backup', {
                headers: { Authorization: `Bearer ${token}` },
            });
            if (res.status === 404) {
                await setupRecovery();
            } else if (res.ok || res.status === 429) {
                await promptRecoveryPhrase();
            } else {
                throw e;
            }
        }
    }


    /**
     * opts для GenixMLS.init: AES-GCM wrap/unwrap provider storage в IndexedDB.
     *
     * Account ECDH private: extractable:false, usages=['deriveKey'] —
     * exportKey("jwk", privateKey) throws DOMException after F5.
     * wrap key = ECDH.deriveKey(accountPrivate, fixedPeerPublic) → AES-GCM-256.
     * Never throws: on error returns wrap/unwrap null (history-first).
     * Blob: 12-byte IV || ciphertext.
     */
    async function _mlsPersistOpts() {
        const empty = {
            userId: currentUserId != null ? String(currentUserId) : null,
            wrap: null,
            unwrap: null,
        };
        try {
            const MLS_PERSIST_PEER_JWK = {
                kty: "EC",
                crv: "P-256",
                x: "_SDNrRiKhMAAqGGQtay4eXXhWxKRUtXwRu2Xxp4nV9Y",
                y: "oFtTeN8iQVlAZt_Y4cuAey_301jB1UUkPLBEBR-a26Y",
            };
            const kp = await getOrCreateEcdhKeyPair();
            const peerPub = await crypto.subtle.importKey(
                "jwk",
                MLS_PERSIST_PEER_JWK,
                { name: "ECDH", namedCurve: "P-256" },
                false,
                []
            );
            const aesKey = await ecdhHkdfAesKey(
                kp.privateKey, peerPub, 'aethra-mls-persist-v2', ['encrypt', 'decrypt']
            );

            async function wrap(plain) {
                const bytes = plain instanceof Uint8Array ? plain : new Uint8Array(plain);
                const iv = crypto.getRandomValues(new Uint8Array(12));
                const ct = new Uint8Array(
                    await crypto.subtle.encrypt({ name: "AES-GCM", iv }, aesKey, bytes)
                );
                const out = new Uint8Array(12 + ct.length);
                out.set(iv, 0);
                out.set(ct, 12);
                return out;
            }

            async function unwrap(blob) {
                const u8 = blob instanceof Uint8Array ? blob : new Uint8Array(blob);
                if (u8.length < 13) throw new Error("MLS persist blob too short");
                const iv = u8.slice(0, 12);
                const ct = u8.slice(12);
                return new Uint8Array(
                    await crypto.subtle.decrypt({ name: "AES-GCM", iv }, aesKey, ct)
                );
            }

            console.log("[mls-persist] opts v4 ready (ECDH-HKDF)");
            return {
                userId: currentUserId != null ? String(currentUserId) : null,
                wrap,
                unwrap,
            };
        } catch (e) {
            console.warn("[mls-persist] opts unavailable, history-first only:", e);
            return empty;
        }
    }

    window.addEventListener('pagehide', () => {
        try {
            if (window.aethraMLS && typeof window.aethraMLS.flushPersist === 'function') {
                window.aethraMLS.flushPersist();
            }
        } catch (_) {}
    });
    window.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') {
            try {
                if (window.aethraMLS && typeof window.aethraMLS.schedulePersist === 'function') {
                    window.aethraMLS.schedulePersist({ flush: true });
                }
            } catch (_) {}
        }
    });

    // ---------- UI: recovery-фраза ----------

    /** Показать фразу один раз (после setup или reset) и дождаться подтверждения. */
    function showRecoveryPhraseModal(mnemonic) {
        return new Promise((resolve) => {
            const words = mnemonic.split(' ');
            const wordsBox = document.getElementById('recoveryPhraseWords');
            wordsBox.textContent = '';
            words.forEach((w, i) => {
                const chip = document.createElement('div');
                chip.className = 'bg-[#1e2937] rounded-xl px-3 py-2 text-sm';
                const num = document.createElement('span');
                num.className = 'text-gray-500 mr-1';
                num.textContent = `${i + 1}.`;
                chip.appendChild(num);
                chip.appendChild(document.createTextNode(w));
                wordsBox.appendChild(chip);
            });
            const checkbox = document.getElementById('recoveryPhraseSavedCheckbox');
            const confirmBtn = document.getElementById('recoveryPhraseConfirmBtn');
            checkbox.checked = false;
            confirmBtn.disabled = true;
            checkbox.onchange = () => { confirmBtn.disabled = !checkbox.checked; };
            confirmBtn.onclick = () => {
                document.getElementById('recoveryPhraseModal').classList.add('hidden');
                resolve();
            };
            // Слова важнее спиннера boot — прячем оверлей, показываем фразу.
            if (typeof hideCryptoBoot === 'function') hideCryptoBoot();
            document.getElementById('recoveryPhraseModal').classList.remove('hidden');
        });
    }

    /** Запросить фразу на новом устройстве; повторяет попытку до успеха или reset. */
    function promptRecoveryPhrase() {
        return new Promise((resolve, reject) => {
            const modal   = document.getElementById('recoveryInputModal');
            const input   = document.getElementById('recoveryInputPhrase');
            const errBox  = document.getElementById('recoveryInputError');
            const submit  = document.getElementById('recoveryInputSubmitBtn');
            const resetLink = document.getElementById('recoveryInputResetLink');
            input.value = '';
            errBox.classList.add('hidden');
            modal.classList.remove('hidden');

            submit.onclick = async () => {
                submit.disabled = true;
                errBox.classList.add('hidden');
                try {
                    await recoverOnNewDevice(input.value);
                    modal.classList.add('hidden');
                    resolve();
                } catch (e) {
                    errBox.textContent = e.message || 'Не удалось восстановить историю';
                    errBox.classList.remove('hidden');
                } finally {
                    submit.disabled = false;
                }
            };

            resetLink.onclick = async () => {
                const ok = confirm(
                    'Вся история переписки на всех устройствах станет недоступна навсегда. ' +
                    'Продолжить только если вы точно потеряли recovery-фразу. Продолжить?'
                );
                if (!ok) return;
                // Прячем инпут-модалку ДО reset: resetRecoveryDiscardingHistory()
                // в конце сама показывает recoveryPhraseModal с новыми словами,
                // а т.к. она раньше в DOM (тот же z-index), новые слова оказывались
                // отрисованы позади всё ещё видимой recoveryInputModal.
                modal.classList.add('hidden');
                try {
                    await resetRecoveryDiscardingHistory();
                    resolve();
                } catch (e) {
                    modal.classList.remove('hidden');
                    errBox.textContent = e.message || 'Не удалось сбросить recovery';
                    errBox.classList.remove('hidden');
                }
            };
        });
    }

    /**
     * Зашифровать AES-ключ истории под чужой ECDH публичный ключ.
     * Возвращает base64(ephemeral_pub_raw [65 bytes] || nonce [12] || ciphertext).
     */
    async function encryptKeyForRecipient(aesKeyOrRaw, recipientEcdhPubB64) {
        let rawAes;
        if (aesKeyOrRaw instanceof Uint8Array) {
            rawAes = aesKeyOrRaw;
        } else if (aesKeyOrRaw instanceof ArrayBuffer) {
            rawAes = new Uint8Array(aesKeyOrRaw);
        } else {
            try {
                rawAes = new Uint8Array(await crypto.subtle.exportKey('raw', aesKeyOrRaw));
            } catch (e) {
                throw new Error('history AES-ключ non-extractable — нужен raw или extractable key');
            }
        }

        let recipientPubJwk = typeof recipientEcdhPubB64 === 'string'
            ? JSON.parse(atob(recipientEcdhPubB64))
            : recipientEcdhPubB64;
        if (typeof recipientPubJwk === 'string') recipientPubJwk = JSON.parse(recipientPubJwk);

        const recipientPub = await crypto.subtle.importKey(
            'jwk', recipientPubJwk, { name: 'ECDH', namedCurve: 'P-256' }, false, []
        );
        const ephemeral = await crypto.subtle.generateKey(
            { name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']
        );
        const sharedKey = await ecdhHkdfAesKey(
            ephemeral.privateKey, recipientPub, 'aethra-history-envelope-v2', ['encrypt']
        );
        const nonce   = crypto.getRandomValues(new Uint8Array(12));
        const cipher  = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, sharedKey, rawAes);
        const ephPub  = new Uint8Array(await crypto.subtle.exportKey('raw', ephemeral.publicKey));
        // v2: 0x02 || ephPub(65) || nonce(12) || cipher
        const result  = new Uint8Array(1 + 65 + 12 + cipher.byteLength);
        result[0] = 0x02;
        result.set(ephPub, 1);
        result.set(nonce, 66);
        result.set(new Uint8Array(cipher), 78);
        return toB64(result);
    }

    /**
     * Расшифровать конверт своим ECDH приватным ключом.
     * Возвращает CryptoKey (AES-GCM) или null при ошибке.
     */
    async function decryptEnvelope(encryptedKeyB64) {
        try {
            const kp  = await getOrCreateEcdhKeyPair();
            const buf = fromB64(encryptedKeyB64);
            let version = 1;
            let offset = 0;
            if (buf.length > 78 && buf[0] === 0x02) {
                version = 2;
                offset = 1;
            }
            const ephPubRaw = buf.slice(offset, offset + 65);
            const nonce     = buf.slice(offset + 65, offset + 77);
            const cipher    = buf.slice(offset + 77);
            const ephPub    = await crypto.subtle.importKey('raw', ephPubRaw, { name: 'ECDH', namedCurve: 'P-256' }, false, []);
            let sharedKey;
            if (version === 2) {
                sharedKey = await ecdhHkdfAesKey(
                    kp.privateKey, ephPub, 'aethra-history-envelope-v2', ['decrypt']
                );
            } else {
                sharedKey = await crypto.subtle.deriveKey(
                    { name: 'ECDH', public: ephPub },
                    kp.privateKey,
                    { name: 'AES-GCM', length: 256 }, false, ['decrypt']
                );
            }
            const rawAes = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: nonce }, sharedKey, cipher);
            return await crypto.subtle.importKey('raw', rawAes, { name: 'AES-GCM' }, true, ['encrypt', 'decrypt']);
        } catch (e) {
            console.warn('Не удалось расшифровать конверт ключа истории:', e);
            return null;
        }
    }

    /**
     * Получить AES-ключ истории для группы.
     * Порядок: кэш → сервер (конверт). При 404 делает до 3 попыток с паузой —
     * нужно при race condition (конверт ещё не успел записаться основателем).
     */
    const _historyKeyInflight = {};

    async function getHistoryKey(mlsGroupId, { retries = 6, retryDelayMs = 500 } = {}) {
        if (!mlsGroupId) return null;
        if (_historyKeyCache[mlsGroupId]) return _historyKeyCache[mlsGroupId];
        // Channel shared key — not MLS history_keys API
        if (String(mlsGroupId).startsWith('channel:')) {
            const chatId = String(mlsGroupId).slice('channel:'.length);
            let key = await loadChannelKeyFromStorage(chatId);
            if (!key) key = await fetchChannelKeyEnvelope(chatId);
            return key;
        }
        // Single-flight: параллельные send/sync не должны export'ить разные ключи
        if (_historyKeyInflight[mlsGroupId]) {
            return _historyKeyInflight[mlsGroupId];
        }
        _historyKeyInflight[mlsGroupId] = (async () => {
            try {
                if (_historyKeyCache[mlsGroupId]) return _historyKeyCache[mlsGroupId];

                // 1) IDB — стабильный ключ этой вкладки/устройства
                const cachedRaw = await _idbGetHistoryKeyBytes(mlsGroupId);
                if (cachedRaw) {
                    const key = await _cryptoKeyFromRaw(cachedRaw);
                    _historyKeyCache[mlsGroupId] = key;
                    return key;
                }

                // 2) Конверт с сервера
                for (let attempt = 0; attempt < retries; attempt++) {
                    try {
                        const res = await fetch(`/api/history_keys/${mlsGroupId}`, {
                            headers: { 'Authorization': `Bearer ${token}` }
                        });
                        if (res.ok) {
                            const { encrypted_key } = await res.json();
                            const key = await decryptEnvelope(encrypted_key);
                            if (key) {
                                _historyKeyCache[mlsGroupId] = key;
                                try {
                                    const raw = new Uint8Array(await crypto.subtle.exportKey('raw', key));
                                    await _idbPutHistoryKeyBytes(mlsGroupId, raw);
                                } catch (_) {}
                                return key;
                            }
                        }
                        if (res.status === 404 && attempt < retries - 1) {
                            await new Promise(r => setTimeout(r, retryDelayMs * (attempt + 1)));
                            continue;
                        }
                    } catch (e) {
                        if (attempt < retries - 1) {
                            await new Promise(r => setTimeout(r, retryDelayMs * (attempt + 1)));
                            continue;
                        }
                    }
                    break;
                }

                // 3) export из MLS только если IDB пуст (один раз)
                if (aethraMLS?.hasGroup(mlsGroupId)) {
                    try {
                        const key = await aethraMLS.exportHistoryKey(mlsGroupId);
                        _historyKeyCache[mlsGroupId] = key;
                        try {
                            const raw = new Uint8Array(await crypto.subtle.exportKey('raw', key));
                            await _idbPutHistoryKeyBytes(mlsGroupId, raw);
                        } catch (_) {}
                        return key;
                    } catch (e) {
                        console.warn('exportHistoryKey failed:', e);
                    }
                }
                return null;
            } finally {
                delete _historyKeyInflight[mlsGroupId];
            }
        })();
        return _historyKeyInflight[mlsGroupId];
    }


    async function initHistoryKey(mlsGroupId, participantEcdhKeys) {
        // 1. Берём ключ из кэша или с сервера (свой конверт основатель тоже получает)
        let aesKey = _historyKeyCache[mlsGroupId];
        if (!aesKey) {
            aesKey = await getHistoryKey(mlsGroupId, { retries: 1 }); // без долгого retry
        }
        // 2. Только если ключа нигде нет — генерируем новый (и сразу в IDB,
        //    чтобы после reload основатель расшифровал ту же history).
        if (!aesKey) {
            aesKey = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
            _historyKeyCache[mlsGroupId] = aesKey;
            try {
                const raw = new Uint8Array(await crypto.subtle.exportKey('raw', aesKey));
                await _idbPutHistoryKeyBytes(mlsGroupId, raw);
            } catch (_) {}
        }

        // Всегда работаем с raw-байтами — exportKey(CryptoKey) может падать
        // если ключ когда-то был импортирован как non-extractable.
        let rawAes;
        try {
            rawAes = new Uint8Array(await crypto.subtle.exportKey('raw', aesKey));
        } catch (e) {
            aesKey = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
            _historyKeyCache[mlsGroupId] = aesKey;
            rawAes = new Uint8Array(await crypto.subtle.exportKey('raw', aesKey));
            try { await _idbPutHistoryKeyBytes(mlsGroupId, rawAes); } catch (_) {}
            console.warn('history key был non-extractable — сгенерирован новый');
        }
        try { await _idbPutHistoryKeyBytes(mlsGroupId, rawAes); } catch (_) {}

        const envelopes = [];
        for (const [userId, ecdhPubB64] of Object.entries(participantEcdhKeys)) {
            try {
                const encrypted_key = await encryptKeyForRecipient(rawAes, ecdhPubB64);
                envelopes.push({ mls_group_id: mlsGroupId, user_id: Number(userId), encrypted_key });
            } catch (e) {
                console.warn(`Не удалось зашифровать ключ истории для user ${userId}:`, e);
            }
        }

        if (envelopes.length > 0) {
            const r = await fetch('/api/history_keys/', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
                body: JSON.stringify({ envelopes })
            });
            if (!r.ok) console.error('initHistoryKey: не удалось сохранить конверты на сервере:', r.status);
        }
    }

    async function encryptForHistory(mlsGroupId, plaintext) {
        const key = await getHistoryKey(mlsGroupId, { retries: 5, retryDelayMs: 200 });
        if (!key) return null;
        const nonce = crypto.getRandomValues(new Uint8Array(12));
        const encoded = new TextEncoder().encode(plaintext);
        const cipherBuf = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, key, encoded);
        return {
            history_payload: toB64(new Uint8Array(cipherBuf)),
            history_nonce:   toB64(nonce)
        };
    }

    async function decryptFromHistory(mlsGroupId, history_payload, history_nonce) {
        if (!history_payload || !history_nonce) return null;
        const key = await getHistoryKey(mlsGroupId, { retries: 4, retryDelayMs: 200 });
        if (!key) return null;
        try {
            const iv = fromB64(history_nonce);
            const ct = fromB64(history_payload);
            if (iv.length !== 12) {
                console.warn('history_nonce length', iv.length);
            }
            const plainBuf = await crypto.subtle.decrypt(
                { name: 'AES-GCM', iv },
                key,
                ct
            );
            return new TextDecoder().decode(plainBuf);
        } catch (e) {
            console.warn('decryptFromHistory fail', e.message || e);
            return null;
        }
    }

    /** Сервер отдаёт UTC без Z — иначе toLocaleTime показывает «чужой» час. */
    function parseServerDate(value) {
        if (value == null || value === '') return new Date();
        if (value instanceof Date) return value;
        if (typeof value === 'number') return new Date(value);
        const s = String(value).trim();
        if (/^\d+$/.test(s)) return new Date(Number(s));
        // already has timezone
        if (/[zZ]$/.test(s) || /[+-]\d{2}:?\d{2}$/.test(s)) return new Date(s);
        // "2026-07-28T09:56:39.274602" → treat as UTC
        if (/^\d{4}-\d{2}-\d{2}T/.test(s)) return new Date(s + 'Z');
        return new Date(s);
    }

    function formatMsgClock(value) {
        try {
            return parseServerDate(value).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
        } catch (_) {
            return '';
        }
    }

    /** Остаток TTL для исчезающего сообщения: 45с / 5м / 2ч / 3д. */
    function formatExpiryRemaining(expiresAt) {
        const t = Date.parse(expiresAt);
        if (!Number.isFinite(t)) return '';
        const left = Math.max(0, Math.round((t - Date.now()) / 1000));
        if (left <= 0) return '0с';
        if (left < 60) return left + 'с';
        if (left < 3600) return Math.round(left / 60) + 'м';
        if (left < 86400) return Math.round(left / 3600) + 'ч';
        return Math.round(left / 86400) + 'д';
    }

    /** DOM-элемент ⏱ для времени сообщения (не HTML — без XSS-поверхности). */
    function buildExpiryEl(expiresAt) {
        if (!expiresAt) return null;
        const span = document.createElement('span');
        span.className = 'text-[10px] text-amber-400/90 ml-1';
        span.dataset.expiresAt = String(expiresAt);
        span.title = 'Исчезнет: ' + new Date(expiresAt).toLocaleString();
        span.textContent = '⏱ ' + formatExpiryRemaining(expiresAt);
        return span;
    }

    function refreshExpiryBadges() {
        document.querySelectorAll('[data-expires-at]').forEach((el) => {
            const left = formatExpiryRemaining(el.dataset.expiresAt);
            el.textContent = '⏱ ' + left;
        });
    }

    async function decryptMlsMessage(msg, mlsGroupId) {
        const messageId = msg.id || msg.message_id;
        const isMine = Number(msg.from_user_id ?? msg.from_user) === Number(currentUserId);
        const payload = msg.payload || msg.encrypted_payload;
        const messageType = msg.message_type || "application";

        // Channel messages: crypto id is channel:{chatId}
        if ((!mlsGroupId || String(mlsGroupId).startsWith('channel:')) && msg.chat_id != null) {
          const ch = (typeof chats !== 'undefined' ? chats : []).find(c => Number(c.id) === Number(msg.chat_id));
          if (ch && ch.chat_type === 'channel') {
            mlsGroupId = channelCryptoKeyId(msg.chat_id);
            if (!_historyKeyCache[mlsGroupId]) {
              try { await ensureChannelCrypto(ch); } catch (_) {}
            }
          }
        }

        if (messageId != null && mlsPlaintextCache[messageId] !== undefined) {
            return mlsPlaintextCache[messageId];
        }

        // ── HISTORY FIRST ────────────────────────────────────────────────
        // После reload Identity/эпоха MLS другие → processMessage падает с
        // "Message epoch differs". history_payload как раз для этого: стабильный
        // AES-ключ группы (envelope / IDB), не зависящий от текущей эпохи.
        if (msg.history_payload && msg.history_nonce && mlsGroupId) {
            let fromHistory = await decryptFromHistory(mlsGroupId, msg.history_payload, msg.history_nonce);
            if (fromHistory === null) {
                try {
                    await getHistoryKey(mlsGroupId, { retries: 3, retryDelayMs: 200 });
                    fromHistory = await decryptFromHistory(mlsGroupId, msg.history_payload, msg.history_nonce);
                } catch (_) {}
            }
            if (fromHistory !== null) {
                if (messageId != null) mlsPlaintextCache[messageId] = fromHistory;
                return fromHistory;
            }
        }

        // Своё без history — покажем пометку, НЕ кэшируем (следующий sync может принести history)
        if (isMine) {
            return "[ваше сообщение — история недоступна]";
        }

        // Live MLS только если history нет/не сработала и группа жива
        if (!aethraMLS || !aethraMLS.hasGroup(mlsGroupId)) {
            if (mlsGroupId && String(mlsGroupId).startsWith('channel:')) {
              return "[ожидание ключа канала… Откройте канал с аккаунта админа, чтобы раздать ключ]";
            }
            return "[ожидание ключа истории…]";
        }

        try {
            const text = await aethraMLS.processMessage(mlsGroupId, payload, messageType);
            if (messageId != null && text && !String(text).startsWith('[')) {
                mlsPlaintextCache[messageId] = text;
            }
            return text;
        } catch (e) {
            const msgStr = String(e && e.message || e);
            if (!/epoch/i.test(msgStr)) {
                console.warn("Не удалось расшифровать MLS-сообщение:", e);
            }
            // не кэшируем ошибку — poll/retry может расшифровать через history
            return "[не удалось расшифровать]";
        }
    }

    async function publishKeyPackage() {
        if (!token || !currentUserId || !aethraMLS) return;

        try {
            const keyPackageB64 = aethraMLS.generateKeyPackage();
            const ecdhPubB64    = await getEcdhPublicKeyB64();

            // Один запрос: MLS KeyPackage + ECDH публичный ключ вместе.
            // Раньше было два запроса (первый без ecdh_public_key), из-за чего
            // get_key_packages мог вернуть запись без ECDH-ключа основателю.
            const res = await fetch('/api/key_packages/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${token}`
                },
                body: JSON.stringify({ key_package: keyPackageB64, ecdh_public_key: ecdhPubB64 })
            });
            if (res.ok) console.log("✅ KeyPackage опубликован");
        } catch (e) {
            console.error("Ошибка KeyPackage:", e);
        }
    }

    // ==================== AUTH ====================
    // Access token: in-memory only (XSS cannot read it from storage).
    // Session survival across reloads: httpOnly refresh cookie → /api/auth/refresh.
    function saveToken(newToken) {
      token = newToken || null;
      // Migrate away from any legacy tokens in storage
      try {
        localStorage.removeItem('aethra_token');
        localStorage.removeItem('aethra_refresh');
        sessionStorage.removeItem('aethra_token');
        sessionStorage.removeItem('aethra_refresh');
      } catch (_) {}
    }

    function getToken() { return token; }
    function clearToken() {
      token = null;
      try {
        localStorage.removeItem('aethra_token');
        localStorage.removeItem('aethra_refresh');
        sessionStorage.removeItem('aethra_token');
        sessionStorage.removeItem('aethra_refresh');
      } catch (_) {}
    }

    let _refreshInFlight = null;
    async function refreshAccessToken() {
      if (_refreshInFlight) return _refreshInFlight;
      _refreshInFlight = (async () => {
        try {
          const res = await fetch('/api/auth/refresh', {
            method: 'POST',
            credentials: 'include',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
          });
          if (!res.ok) {
            clearToken();
            return null;
          }
          const data = await res.json();
          saveToken(data.access_token);
          return data.access_token;
        } catch (_) {
          return null;
        } finally {
          _refreshInFlight = null;
        }
      })();
      return _refreshInFlight;
    }

    /** fetch с Bearer; при 401 один раз пробует refresh (cookie) и повторяет запрос. */
    async function apiFetch(url, options = {}) {
      const opts = { ...options, credentials: options.credentials || 'include' };
      opts.headers = { ...(options.headers || {}) };
      const tkn = getToken();
      if (tkn) opts.headers['Authorization'] = `Bearer ${tkn}`;
      let res = await fetch(url, opts);
      if (res.status === 401) {
        const nt = await refreshAccessToken();
        if (nt) {
          opts.headers['Authorization'] = `Bearer ${nt}`;
          res = await fetch(url, opts);
        }
      }
      return res;
    }


    function buildAuthLattice() {
      const linesG = document.getElementById('latticeLines');
      const nodesG = document.getElementById('latticeNodes');
      if (!linesG || !nodesG || linesG.childNodes.length) return;
      const pts = [];
      const cols = 7, rows = 7, spanX = 560, spanY = 560, offX = 20, offY = 20;
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const jitter = Math.sin(r * 13 + c * 7) * 14;
          pts.push({
            x: offX + c * (spanX / (cols - 1)) + jitter,
            y: offY + r * (spanY / (rows - 1)) + jitter
          });
        }
      }
      pts.forEach((p, i) => {
        const r = Math.floor(i / cols), c = i % cols;
        [[0,1],[1,0],[1,1]].forEach(([dr, dc]) => {
          if (c + dc >= cols || r + dr >= rows) return;
          if (Math.random() > 0.45) return;
          const q = pts[(r + dr) * cols + (c + dc)];
          if (!q) return;
          const el = document.createElementNS('http://www.w3.org/2000/svg', 'line');
          el.setAttribute('x1', p.x); el.setAttribute('y1', p.y);
          el.setAttribute('x2', q.x); el.setAttribute('y2', q.y);
          el.setAttribute('class', 'lattice-line');
          el.style.animationDelay = (Math.random() * 8) + 's';
          linesG.appendChild(el);
        });
      });
      pts.forEach((p, i) => {
        const el = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        el.setAttribute('cx', p.x); el.setAttribute('cy', p.y);
        el.setAttribute('r', 2 + (i % 3));
        el.setAttribute('class', 'lattice-node');
        el.style.animationDelay = (Math.random() * 3) + 's';
        nodesG.appendChild(el);
      });
    }

    async function autoLogin() {
      let savedToken = getToken();
      if (!savedToken) {
        savedToken = await refreshAccessToken();
      }
      if (!savedToken) {
        document.getElementById('loginModal').classList.remove('hidden');
        return;
      }

      token = savedToken;
      try {
        const payload = JSON.parse(atob(token.split('.')[1]));
        // access expired? try refresh once
        if (payload.exp && payload.exp * 1000 < Date.now() - 5000) {
          const nt = await refreshAccessToken();
          if (!nt) throw new Error('expired');
          token = nt;
          const p2 = JSON.parse(atob(token.split('.')[1]));
          currentUserId = parseInt(p2.sub);
        } else {
          currentUserId = parseInt(payload.sub);
        }
      } catch (e) {
        clearToken();
        document.getElementById('loginModal').classList.remove('hidden');
        return;
      }

      document.getElementById('loginModal').classList.add('hidden');
      console.log("✅ Мой user ID:", currentUserId);

      showCryptoBoot(
        'Настройка шифрования…',
        'Сейчас появится recovery-фраза (или запрос фразы на новом устройстве). Без этого шага чаты создавать нельзя.'
      );
      try {
        await initMLS();
        if (!_accountKeyReady) {
          throw new Error('Recovery-ключ не настроен');
        }
      } catch (e) {
        console.error('autoLogin: crypto boot failed', e);
        showCryptoBoot(
          'Не удалось настроить шифрование',
          (e && e.message) ? e.message : 'Перезайдите в аккаунт или обновите страницу.'
        );
        return;
      }
      hideCryptoBoot();
      connectWebSocket();
      setTimeout(async () => {
        try { await outboxPurgeOtherUsers(); } catch (_) {}
        _resetOutboxBackoff();
        await flushOutbox();
        try { await subscribeWebPush(); } catch (_) {}
      }, 500);
      await loadMyChats();
      await loadUserProfile();
      setupTypingListener();
      try { await tryJoinInviteFromUrl(); } catch (_) {}
    }

    /**
     * Общий хвост после получения access_token — что паролем (login()), что по
     * QR-коду (finishQrLogin()). Раньше был продублирован между login() и
     * autoLogin(); теперь один источник истины.
     */
    async function completeLogin(accessToken) {
      saveToken(accessToken);
      currentUserId = parseInt(atob(accessToken.split('.')[1]).match(/"sub":"(\d+)"/)?.[1] || 0);

      document.getElementById('loginModal').classList.add('hidden');
      // Сразу блокируем UI: recovery-фразу нужно показать ДО любых чатов.
      // Иначе пользователь успевает создать чат без account-key → «сломанная» история.
      showCryptoBoot(
        'Настройка шифрования…',
        'Без этого шага чаты создавать нельзя.'
      );
      try {
        await initMLS();
        if (!_accountKeyReady) {
          throw new Error('Recovery-ключ не настроен');
        }
      } catch (e) {
        console.error('completeLogin: crypto boot failed', e);
        showCryptoBoot(
          'Не удалось настроить шифрование',
          (e && e.message) ? e.message : 'Перезайдите в аккаунт или обновите страницу.'
        );
        // Не грузим чаты — UI остаётся заблокированным.
        return;
      }
      hideCryptoBoot();
      connectWebSocket();
      await loadMyChats();
      await loadUserProfile();
      setupTypingListener();
      try { await tryJoinInviteFromUrl(); } catch (_) {}
    }

    let authMode = 'login'; // 'login' | 'register'

    function setAuthTab(tab) {
      authMode = tab;
      const isLogin = tab === 'login';
      const loginBtn = document.getElementById('tabLoginBtn');
      const regBtn = document.getElementById('tabRegisterBtn');
      if (loginBtn) {
        loginBtn.className = 'flex-1 py-2.5 rounded-xl text-sm font-semibold transition-all' + (isLogin ? ' auth-tab-active' : ' text-slate-400');
      }
      if (regBtn) {
        regBtn.className = 'flex-1 py-2.5 rounded-xl text-sm font-semibold transition-all' + (!isLogin ? ' auth-tab-active' : ' text-slate-400');
      }
      const title = document.getElementById('authTitle');
      const sub = document.getElementById('authSubtitle');
      const submit = document.getElementById('authSubmitBtn');
      const extra = document.getElementById('registerExtra');
      if (title) title.textContent = isLogin ? 'С возвращением' : 'Создать аккаунт';
      if (sub) sub.textContent = isLogin
        ? 'Войдите в свой аккаунт, чтобы продолжить переписку.'
        : 'Придумайте username — по нему вас будут находить друзья.';
      if (submit) submit.textContent = isLogin ? 'Войти' : 'Создать аккаунт';
      if (extra) extra.classList.toggle('hidden', isLogin);
      const pwd = document.getElementById('password');
      if (pwd) pwd.autocomplete = isLogin ? 'current-password' : 'new-password';
    }

    async function authSubmit() {
      if (authMode === 'register') return register();
      return login();
    }

    async function login() {
      const username = document.getElementById('username').value.trim().replace(/^@+/, '');
      const password = document.getElementById('password').value;

      if (!username || !password) return alert('Введите username и пароль');

      const res = await fetch('/api/auth/login', {
        method: 'POST',
        credentials: 'include',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({username, password})
      });

      if (res.ok) {
        const data = await res.json();
        await completeLogin(data.access_token);
      } else {
        const err = await res.json().catch(() => ({}));
        alert(err.detail || 'Неверный логин или пароль');
      }
    }

    async function register() {
      const username = document.getElementById('username').value.trim().replace(/^@+/);
      const password = document.getElementById('password').value;
      const confirm = (document.getElementById('passwordConfirm')?.value || '');

      if (!/^[a-zA-Z0-9_]{3,32}$/.test(username)) {
        return alert('Username: 3–32 символа, латиница, цифры, _');
      }
      if (password.length < 8) return alert('Пароль должен быть не короче 8 символов');
      if (password !== confirm) return alert('Пароли не совпадают');

      const res = await fetch('/api/auth/register', {
        method: 'POST',
        credentials: 'include',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({username, password})
      });

      if (res.ok) {
        const data = await res.json();
        // Сразу входим — access в ответе, refresh в httpOnly cookie
        await completeLogin(data.access_token);
      } else {
        const err = await res.json().catch(() => ({}));
        alert(typeof err.detail === 'string' ? err.detail : 'Ошибка регистрации');
      }
    }

    async function logout() {
      stopPeerPresencePoll(); stopWsHeartbeat();
      try {
          if (window.aethraMLS && typeof window.aethraMLS.flushPersist === 'function') {
              window.aethraMLS.flushPersist();
          }
      } catch (_) {}
      const tkn = getToken();
      try {
        // Must send credentials so Set-Cookie clears aethra_refresh; Bearer
        // revokes access jti when still valid. Server also accepts cookie-only.
        await fetch('/api/auth/logout', {
          method: 'POST',
          credentials: 'include',
          headers: tkn ? { 'Authorization': `Bearer ${tkn}` } : {},
        });
      } catch (_) {}

      clearToken();
      currentUserId = null;
      chats = [];
      selectedChatId = null;
      try { clearMediaPlainCache(); revokeAllMediaUrls(); } catch (_) {}
      if (socket) {
        try { socket.onclose = null; socket.close(); } catch (_) {}
        socket = null;
      }
      try {
        const list = document.getElementById('chatsList');
        if (list) list.textContent = '';
      } catch (_) {}
      showChatEmptyState();
      try { closeSettings(); } catch (_) {}
      document.getElementById('loginModal').classList.remove('hidden');
    }
    window.logout = logout;

    // ==================== WEBSOCKET ====================
    function ensureWebSocket() {
        if (!token) return;
        if (!socket || socket.readyState === WebSocket.CLOSED || socket.readyState === WebSocket.CLOSING) {
            connectWebSocket();
        }
    }

    function connectWebSocket() {
      if (!token) return;
      const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
      // Security fix: токен раньше уходил в query-параметр URL (?token=...), что
      // попадает в access-логи сервера/прокси и т.п. Теперь соединение открывается
      // без токена в URL, а токен отправляется первым сообщением уже после connect —
      // сервер (app/routers/websocket.py) ждёт именно такое auth-сообщение.
      socket = new WebSocket(`${wsProto}//${location.host}/api/ws`);
      socket.onopen = () => {
          startWsHeartbeat();
        console.log("✅ WebSocket подключён");
          wsReconnectDelay = 1000;
          socket.send(JSON.stringify({ type: 'auth', token }));
          // После reconnect — outbox + подписка на все чаты
          setTimeout(() => {
              _resetOutboxBackoff();
              flushOutbox();
              joinAllChats();
          }, 300);
      };
      socket.onclose = (e) => {
          console.warn(`⚠️ WebSocket закрыт (code=${e.code}). Переподключение через ${wsReconnectDelay / 1000}s...`);
          setTimeout(() => { if (token) connectWebSocket(); }, wsReconnectDelay);
          wsReconnectDelay = Math.min(wsReconnectDelay * 2, 30000); // exponential backoff до 30s
      };
      socket.onerror = (e) => console.error("❌ WebSocket ошибка:", e);
      socket.onmessage = async (e) => {
          const data = JSON.parse(e.data);
          console.log("📨 WebSocket получил:", data);
      
          // === РЕАЛ-ТАЙМ ПРОЧИТАНО ===
          if (data.type === "message_edited") {
              if (data.chat_id !== undefined && Number(data.chat_id) !== Number(selectedChatId)) {
                  // обновим кэш тихо
                  if (messagesCache[data.chat_id]) {
                      const m = messagesCache[data.chat_id].find(x => String(x.id || x.message_id) === String(data.message_id));
                      if (m) {
                          m.encrypted_payload = data.payload;
                          m.payload = data.payload;
                          m.history_payload = data.history_payload;
                          m.history_nonce = data.history_nonce;
                          m.edited_at = data.edited_at;
                      }
                  }
                  return;
              }
              await _applyMessageEdit(data);
              return;
          }
          if (data.type === "message_deleted") {
              if (data.chat_id !== undefined && messagesCache[data.chat_id]) {
                  const m = messagesCache[data.chat_id].find(x => String(x.id || x.message_id) === String(data.message_id));
                  if (m) m.is_deleted = 1;
              }
              if (data.chat_id === undefined || Number(data.chat_id) === Number(selectedChatId)) {
                  _markMessageDeletedInUi(data.message_id);
              }
              return;
          }

          if (data.type === "message_reaction") {
              if (data.chat_id != null && Number(data.chat_id) === Number(selectedChatId)) {
                  // Сервер рассылает сводку, посчитанную с точки зрения reacted user'а:
                  // флаг `me` в ней чужой для остальных. Пересчитываем локально по user_ids.
                  const list = (data.reactions || []).map((r) => ({
                      ...r,
                      me: Array.isArray(r.user_ids)
                          ? r.user_ids.map(Number).includes(Number(currentUserId))
                          : !!r.me,
                  }));
                  _reactionsByMsg[String(data.message_id)] = list;
                  renderReactionsForMessage(data.message_id);
              }
              return;
          }

          if (data.type === "message_pinned") {
              if (data.chat_id != null && messagesCache[data.chat_id]) {
                  const m = messagesCache[data.chat_id].find(
                      (x) => String(x.id || x.message_id) === String(data.message_id)
                  );
                  if (m) m.pinned_at = data.pinned ? data.pinned_at : null;
              }
              if (Number(data.chat_id) === Number(selectedChatId)) {
                  applyPinUi(data.message_id, !!data.pinned);
                  refreshPinsBar();
              }
              return;
          }

          if (data.type === "messages_expired") {
              const ids = data.message_ids || [];
              if (data.chat_id != null && messagesCache[data.chat_id]) {
                  for (const id of ids) {
                      const m = messagesCache[data.chat_id].find(
                          (x) => String(x.id || x.message_id) === String(id)
                      );
                      if (m) {
                          m.is_deleted = 1;
                          m.pinned_at = null;
                      }
                  }
              }
              if (Number(data.chat_id) === Number(selectedChatId)) {
                  for (const id of ids) _markMessageDeletedInUi(id);
                  refreshPinsBar();
              }
              return;
          }

          if (data.type === "message_read") {
              console.log(`📖 Получен read receipt для сообщения ${data.message_id}`);
              updateReadReceipt(data.message_id);
              return;
          }

          if (data.type === "typing") {
              if (Number(data.chat_id) === Number(selectedChatId) && Number(data.user_id) !== Number(currentUserId)) {
                  if (data.is_typing) {
                      showTypingIndicator(data.from_user);   // Можно позже сделать реальное имя
                  } else {
                      hideTypingIndicator();
                  }
              }
              return;
          }

          // === ПЕРЕОТПРАВКА УСТАРЕВШЕГО WELCOME ===
          // См. joinMlsGroupViaWelcome: если у собеседника пропал приватный ключ от старого
          // KeyPackage (например, он перезагружал страницу уже после приглашения), он просит
          // основателя прислать новый Welcome под его текущий, актуальный KeyPackage.
          if (data.type === "mls_signal") {
              if (data.signal === "request_welcome" && data.mls_group_id) {
                  console.log(`🔁 Пользователь ${data.from_user_id} запросил новое приглашение в группу ${data.mls_group_id}`);
                  (async () => {
                      try {
                          if (!aethraMLS) return;
                          if (!aethraMLS.hasGroup(data.mls_group_id)) {
                              // После F5 у основателя нет live-группы — поднимаем только по запросу
                              console.log('🌱 Re-found по request_welcome');
                              aethraMLS.foundGroup(data.mls_group_id);
                              await getHistoryKey(data.mls_group_id, { retries: 2, retryDelayMs: 200 });
                          }
                          if (!aethraMLS.hasGroup(data.mls_group_id)) {
                              console.warn('Не удалось поднять MLS для welcome');
                              return;
                          }
                          const ok = await addParticipantToMlsGroup(data.mls_group_id, data.chat_id, data.from_user_id);
                          if (ok && socket && socket.readyState === WebSocket.OPEN) {
                              socket.send(JSON.stringify({
                                  type: 'mls_signal',
                                  signal: 'welcome_ready',
                                  target_user_id: data.from_user_id,
                                  chat_id: data.chat_id,
                                  mls_group_id: data.mls_group_id,
                              }));
                          }
                      } catch (e) {
                          console.warn('request_welcome handle failed:', e);
                      }
                  })();
              } else if (data.signal === "welcome_ready" && data.mls_group_id) {
                  console.log("📬 Получено новое приглашение, пробуем вступить в группу снова...");
                  if (selectChat._waitingWelcome && data.chat_id != null) {
                      delete selectChat._waitingWelcome[String(data.chat_id)];
                  }
                  if (selectedChatId === data.chat_id) {
                      // Пауза: Welcome/envelope могли ещё не закоммититься
                      setTimeout(() => selectChat(data.chat_id), 350);
                  } else if (aethraMLS && !aethraMLS.hasGroup(data.mls_group_id)) {
                      joinMlsGroupViaWelcome(data.mls_group_id).then((jr) => {
                          if (jr === 'joined') showMlsWaitingBanner(false);
                      });
                  }
              }
              return;
          }
        
          // === MLS-сообщение (любой чат — не только открытый) ===
          if (data.type === "chat_created" && data.chat) {
              const c = data.chat;
              const id = Number(c.id);
              if (!chats.some((x) => Number(x.id) === id)) {
                  chats.unshift({
                      id,
                      mls_group_id: c.mls_group_id,
                      creator_id: c.creator_id,
                      name: c.name || (`Чат #${id}`),
                      chat_type: c.chat_type || 'private',
                      participants: c.participants || [],
                      peer_id: c.peer_id != null ? Number(c.peer_id) : null,
                      created_at: c.created_at,
                  });
                  renderChatList();
                  if (socket && socket.readyState === WebSocket.OPEN) {
                      try { socket.send(JSON.stringify({ type: 'join_chat', chat_id: id })); } catch (_) {}
                  }
                  console.log('🆕 Чат live:', id, c.name);
              }
              return;
          }

          // Исключили / вышли — убрать чат у клиента
          if (data.type === "removed_from_chat" && data.chat_id != null) {
              const cid = Number(data.chat_id);
              const gone = chats.find((c) => Number(c.id) === cid);
              if (gone && gone.mls_group_id && window.aethraMLS && typeof window.aethraMLS.dropGroup === 'function') {
                  try { window.aethraMLS.dropGroup(gone.mls_group_id); } catch (_) {}
              }
              chats = chats.filter((c) => Number(c.id) !== cid);
              delete messagesCache[cid];
              delete chatPreview[cid];
              delete unreadByChat[cid];
              if (Number(selectedChatId) === cid) {
                  selectedChatId = null;
                  selectedMlsGroupId = null;
                  const empty = document.getElementById('chatEmptyState');
                  const panel = document.getElementById('chatActivePanel');
                  if (empty) empty.classList.remove('hidden');
                  if (panel) panel.classList.add('hidden');
                  stopPeerPresencePoll();
              }
              if (data.reason === 'kicked') {
                  try { alert('Вас исключили из группы'); } catch (_) {}
              }
              renderChatList();
              return;
          }

          if (data.type === "chat_members_updated" && data.chat_id != null) {
              const cid = Number(data.chat_id);
              const c = chats.find((x) => Number(x.id) === cid);
              if (c && Array.isArray(data.participants)) {
                  c.participants = data.participants.map(Number);
                  if (Number(selectedChatId) === cid && c.chat_type === 'group') {
                      setGroupStatusHeader(c);
                  }
                  renderChatList();
              }
              // Роспись изменилась: убрать вышедших/кикнутых из карты leaf'ов,
              // иначе следующее добавление выберет занятый слот (leaf переиспользуется).
              // Welcome рассылает ТОЛЬКО инициатор (inviteToCurrentGroup), а не каждый
              // admin: параллельные Add-commit'ы расходили бы эпохи MLS-группы.
              if (c && c.mls_group_id) {
                  for (const uid of [data.kicked_user_id, data.left_user_id]) {
                      if (uid != null) aethraMLS?.forgetLeaf?.(c.mls_group_id, Number(uid));
                  }
              }
              // Refresh open group-info modal so roster stays consistent
              if (window._aethraGroupInfoChatId != null && Number(window._aethraGroupInfoChatId) === cid) {
                  try { openGroupInfoModal(cid); } catch (_) {}
              }
              return;
          }

          
          if (data.type === "channel_key_rotated" && data.chat_id != null) {
              const cid = Number(data.chat_id);
              const kid = (typeof channelCryptoKeyId === 'function') ? channelCryptoKeyId(cid) : ('channel:' + cid);
              try { delete _historyKeyCache[kid]; } catch (_) {}
              try { _channelEnvelope404.delete(String(cid)); } catch (_) {}
              // drop local stored key so we re-fetch server key
              try {
                if (typeof saveChannelKeyToStorage === 'function') {
                  // overwrite by re-fetch
                }
                const ch = (chats || []).find(c => Number(c.id) === cid);
                if (ch) {
                  // force clear storage: import empty then fetch
                  const storeKey = 'aethra_channel_key_' + cid;
                  try { localStorage.removeItem(storeKey); } catch (_) {}
                  try {
                    const idbReq = indexedDB.deleteDatabase && null;
                  } catch (_) {}
                  ensureChannelCrypto(ch).then((k) => {
                    if (k) console.log('🔑 channel key re-fetched after rotate', cid, 'v' + (data.key_version || '?'));
                  }).catch(() => {});
                }
              } catch (e) { console.warn('channel_key_rotated', e); }
              return;
          }

          if (data.type === "channel_subscriber_joined" && data.chat_id != null) {
              const cid = Number(data.chat_id);
              const ch = chats.find((x) => Number(x.id) === cid);
              if (ch) {
                if (data.subscriber_count != null) ch.subscriber_count = data.subscriber_count;
                const isAdm = ch.my_role === 'admin' || (ch.creator_id != null && Number(ch.creator_id) === Number(currentUserId));
                if (isAdm) {
                  try { _channelDistributed.delete(String(cid)); } catch (_) {}
                  ensureChannelCrypto(ch).then(() => console.log('🔑 re-distributed after subscriber join', cid)).catch(() => {});
                }
                renderChatList();
              }
              return;
          }

          if (data.type === "channel_updated" && data.chat_id != null) {
              const cid = Number(data.chat_id);
              const ch = chats.find((x) => Number(x.id) === cid);
              if (ch) {
                if (data.name != null) ch.name = data.name;
                if (data.description != null) ch.description = data.description;
                renderChatList();
                if (Number(selectedChatId) === cid) {
                  const nm = document.getElementById('chatName');
                  if (nm && ch.name) nm.textContent = ch.name;
                }
              }
              return;
          }

          if (data.type === "mls_message") {
              const mt = data.message_type || "application";
              if (mt === "commit" || mt === "proposal") {
                  if (Number(data.from_user || data.from_user_id) !== Number(currentUserId)) {
                      const msgId = data.message_id;
                      if (msgId == null || mlsPlaintextCache[msgId] === undefined) {
                          try {
                              if (data.mls_group_id && aethraMLS?.hasGroup(data.mls_group_id)) {
                                  await aethraMLS.processMessage(data.mls_group_id, data.payload, mt);
                                  if (msgId != null) mlsPlaintextCache[msgId] = null;
                                  console.log("🔐 Применён входящий commit");
                              }
                          } catch (e) {
                              console.warn("Не удалось применить входящий commit:", e);
                          }
                      }
                  }
              } else {
                  console.log("🆕 Realtime msg chat=", data.chat_id, "from=", data.from_user_id || data.from_user);
                  await onRealtimeMessage(data);
              }
              return;
          }
      };
    }
    // ==================== CHATS & MESSAGES ====================
    async function loadMyChats() {
      if (!token) return;
      const res = await fetch('/api/chats/my', {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (res.ok) {
        chats = await res.json();
        renderChatList();
        try { await resumeHistoryKeysAfterReload(); } catch (_) {}

        joinAllChats();
        startGlobalMessageSync();
        // Превью/unread для ВСЕХ чатов (не только тех, куда пришёл WS в этой сессии)
        loadChatPreviews().catch((e) => console.warn('loadChatPreviews:', e));
      }
    }

    /** Подписка WS на ВСЕ чаты — иначе сообщения приходят только для открытого. */
    function joinAllChats() {
        if (!socket || socket.readyState !== WebSocket.OPEN || !chats?.length) return;
        for (const c of chats) {
            try {
                socket.send(JSON.stringify({ type: 'join_chat', chat_id: c.id }));
            } catch (_) {}
        }
        console.log(`📡 WS join_chat × ${chats.length}`);
    }

    function touchChatOrder(chatId, atIso) {
        const idx = chats.findIndex(c => Number(c.id) === Number(chatId));
        if (idx < 0) return;
        const [c] = chats.splice(idx, 1);
        c._last_activity = atIso || new Date().toISOString();
        chats.unshift(c);
    }

    function setChatPreview(chatId, text, atIso, { reorder = true } = {}) {
        chatPreview[chatId] = {
            text: (text || 'Сообщение').toString().slice(0, 80),
            at: atIso || new Date().toISOString(),
        };
        if (reorder) touchChatOrder(chatId, atIso);
    }

    function formatPreviewFromPlain(plain, isMine) {
        if (plain == null || plain === '') return isMine ? 'Вы: Сообщение' : 'Сообщение';
        const s = String(plain);
        if (s.startsWith('[')) return isMine ? 'Вы: Сообщение' : 'Сообщение';
        try {
            const c = parseMessageContent(s);
            let t = c.text || '';
            if (!t) {
                if (c.t === 'voice') t = 'Голосовое сообщение';
                else if (c.t === 'image') t = 'Фото';
                else if (c.t === 'video') t = 'Видео';
                else if (c.t === 'file') t = c.media?.name || 'Файл';
                else t = 'Сообщение';
            }
            t = t.toString().slice(0, 80);
            return isMine ? `Вы: ${t}` : t;
        } catch (_) {
            return isMine ? `Вы: ${s.slice(0, 80)}` : s.slice(0, 80);
        }
    }

    /**
     * Для каждого чата: GET последних сообщений → расшифровать last → превью.
     * Параллельно (пул), UI обновляется по мере готовности.
     */
    let _previewLoadGen = 0;
    async function loadChatPreviews() {
        if (!token || !chats?.length) return;
        const gen = ++_previewLoadGen;
        const list = [...chats];
        const concurrency = 4;

        async function handleOne(chat) {
            if (gen !== _previewLoadGen) return;
            const chatId = chat.id;
            try {
                const res = await fetch(`/api/messages/chat/${chatId}?limit=40`, {
                    headers: { 'Authorization': `Bearer ${token}` },
                });
                if (!res.ok) return;
                const msgs = await res.json();
                if (!Array.isArray(msgs) || !msgs.length) return;

                // Кэш на открытие чата (selectChat всё равно перезапросит history)
                if (!messagesCache[chatId] || messagesCache[chatId].length === 0) {
                    messagesCache[chatId] = msgs;
                }

                const appMsgs = msgs.filter((m) => {
                    if (m.is_deleted) return false;
                    const mt = m.message_type || 'application';
                    return mt === 'application' || mt === 'text';
                });
                if (!appMsgs.length) return;

                const last = appMsgs[appMsgs.length - 1];
                const mlsG = chat.mls_group_id;
                if (mlsG) {
                    try {
                        await getHistoryKey(mlsG, { retries: 3, retryDelayMs: 250 });
                    } catch (_) {}
                }

                let plain = '';
                try {
                    plain = await decryptMlsMessage(last, mlsG);
                } catch (_) {
                    plain = '';
                }
                const isMine = Number(last.from_user_id || last.from_user) === Number(currentUserId);
                const preview = formatPreviewFromPlain(plain, isMine);
                setChatPreview(chatId, preview, last.created_at || last.timestamp, { reorder: false });

                // Unread: чужие, status !== read (не затираем больший realtime-счётчик)
                if (Number(selectedChatId) !== Number(chatId)) {
                    let unread = 0;
                    for (const m of appMsgs) {
                        if (Number(m.from_user_id || m.from_user) === Number(currentUserId)) continue;
                        if ((m.status || '') !== 'read') unread++;
                    }
                    const cur = unreadByChat[chatId] || 0;
                    if (unread > cur) unreadByChat[chatId] = unread;
                } else {
                    unreadByChat[chatId] = 0;
                }

                if (gen === _previewLoadGen) renderChatList();
            } catch (e) {
                console.warn('preview chat', chatId, e);
            }
        }

        let i = 0;
        async function worker() {
            while (i < list.length && gen === _previewLoadGen) {
                const chat = list[i++];
                await handleOne(chat);
            }
        }
        await Promise.all(Array.from({ length: Math.min(concurrency, list.length) }, () => worker()));

        if (gen !== _previewLoadGen) return;
        // Сортировка по времени последнего сообщения
        chats.sort((a, b) => {
            const ta = chatPreview[a.id]?.at || a._last_activity || a.created_at || '';
            const tb = chatPreview[b.id]?.at || b._last_activity || b.created_at || '';
            return String(tb).localeCompare(String(ta));
        });
        renderChatList();
        console.log('✅ Превью чатов обновлены');
    }

    async function onRealtimeMessage(data) {
        const chatId = data.chat_id != null ? Number(data.chat_id) : null;
        if (chatId == null) return;

        const isMine = Number(data.from_user || data.from_user_id) === Number(currentUserId);
        const mid = data.message_id || data.id;

        // Всегда кладём в кэш чата (не только selected)
        if (!messagesCache[chatId]) messagesCache[chatId] = [];
        if (mid != null) {
            const exists = messagesCache[chatId].some(m => String(m.id || m.message_id) === String(mid));
            if (!exists) messagesCache[chatId].push(data);
        } else {
            messagesCache[chatId].push(data);
        }

        const mt = data.message_type || 'application';
        if (mt === 'application' || mt === 'text') {
            let plain = data.plainText_local || '';
            try {
                if (!plain) {
                    const mlsG = data.mls_group_id || (chats.find(c => Number(c.id) === chatId) || {}).mls_group_id;
                    if (mlsG) plain = await decryptMlsMessage(data, mlsG);
                }
            } catch (_) { plain = ''; }
            setChatPreview(chatId, formatPreviewFromPlain(plain, isMine), data.timestamp || data.created_at);
        }

        if (!isMine && Number(selectedChatId) !== chatId) {
            unreadByChat[chatId] = (unreadByChat[chatId] || 0) + 1;
        }

        if (Number(selectedChatId) === chatId && (mt === 'application' || mt === 'text')) {
            // Свои optimistic уже в DOM; чужие — live
            if (!isMine) {
                await renderNewMessage(data);
            } else {
                // Свои: не дублируем optimistic (client_msg_id / message id)
                const mid = data.message_id || data.id;
                const cmid = data.client_msg_id ? String(data.client_msg_id) : null;
                const container = document.getElementById('messagesContainer');
                if (!container) return;
                const already =
                  (mid != null && container.querySelector(`[data-message-id="${mid}"]`)) ||
                  (cmid && container.querySelector(`[data-client-msg-id="${cmid}"]`));
                if (already) {
                  if (cmid && mid != null) {
                    const el = container.querySelector(`[data-client-msg-id="${cmid}"]`);
                    if (el) el.setAttribute('data-message-id', String(mid));
                  }
                } else {
                  await renderNewMessage(data);
                }
            }
        }

        renderChatList();
    }

    let _chatListQuery = '';

    function onChatListSearch(value) {
        _chatListQuery = String(value || '').trim().toLowerCase();
        renderChatList();
    }

    function _chatMatchesSearch(chat, query) {
        if (!query) return true;
        const name = String(chat.name || '').toLowerCase();
        if (name.includes(query)) return true;
        const typeLabel = chat.chat_type === 'group'
            ? 'группа group'
            : chat.chat_type === 'channel'
                ? 'канал channel'
                : 'личный чат private';
        return typeLabel.includes(query);
    }

    function renderChatList() {
        const container = document.getElementById('chatList');
        if (!container) return;
        const visibleChats = _chatListQuery
            ? chats.filter((c) => _chatMatchesSearch(c, _chatListQuery))
            : chats;
        if (visibleChats.length === 0) {
            container.textContent = '';
            const empty = document.createElement('p');
            empty.className = 'text-center text-gray-500 mt-10 px-4';
            empty.textContent = chats.length === 0 ? 'Чатов пока нет' : 'Ничего не найдено';
            container.appendChild(empty);
            return;
        }

        const fragment = document.createDocumentFragment();
        for (const chat of visibleChats) {
            const unread = unreadByChat[chat.id] || 0;
            const prev = chatPreview[chat.id];
            const isGroup = chat.chat_type === 'group';
            const avCls = isGroup
              ? 'from-violet-500 to-fuchsia-600 rounded-2xl'
              : 'from-blue-500 to-indigo-600 rounded-full';

            const item = document.createElement('div');
            item.dataset.act = 'selectChat';
            item.dataset.arg = String(chat.id);
            item.dataset.evt = 'click';
            item.className = `chat-item p-3 mx-2 rounded-2xl cursor-pointer flex gap-3 items-center ${selectedChatId === chat.id ? 'bg-[#1e2937]' : 'hover:bg-[#1e2937]'}`;

            // Аватар (инициал — экранируется)
            const av = document.createElement('div');
            av.className = `w-11 h-11 bg-gradient-to-br ${avCls} flex items-center justify-center font-semibold text-lg flex-shrink-0 relative`;
            av.textContent = chat.name ? chat.name[0].toUpperCase() : (isGroup ? 'G' : '#');
            item.appendChild(av);

            // Колонка информации
            const info = document.createElement('div');
            info.className = 'flex-1 min-w-0';

            // Шапка: имя + бейдж непрочитанных
            const header = document.createElement('div');
            header.className = 'flex items-center justify-between gap-2';
            const nameP = document.createElement('p');
            nameP.className = 'font-medium truncate';
            const nameText = chat.name ? chat.name : `Чат #${chat.id}`;
            nameP.textContent = nameText;
            if (chat.name && isGroup) {
                nameP.appendChild(document.createTextNode(' '));
                const grp = document.createElement('span');
                grp.className = 'text-[10px] text-violet-300/80 font-normal';
                grp.textContent = 'группа';
                nameP.appendChild(grp);
            }
            header.appendChild(nameP);

            if (unread > 0) {
                const badge = document.createElement('span');
                badge.className = 'ml-2 shrink-0 min-w-[1.25rem] h-5 px-1.5 rounded-full bg-blue-500 text-[11px] font-semibold flex items-center justify-center';
                badge.textContent = unread > 99 ? '99+' : String(unread);
                header.appendChild(badge);
            }
            info.appendChild(header);

            // Подзаголовок: превью последнего сообщения или пометка E2EE/legacy
            if (prev) {
                const sub = document.createElement('p');
                sub.className = 'text-xs text-slate-400 truncate';
                sub.textContent = prev.text;
                info.appendChild(sub);
            } else {
                const sub = document.createElement('span');
                sub.className = isGroup ? 'text-xs text-emerald-400' : 'text-xs text-amber-400';
                sub.textContent = isGroup ? '🔒 E2EE' : '⚠️ legacy';
                info.appendChild(sub);
            }

            // Подсказка количества участников группы
            if (isGroup) {
                const hint = document.createElement('p');
                hint.className = 'text-[11px] text-slate-500';
                hint.textContent = `${(chat.participants || []).length} уч.`;
                info.appendChild(hint);
            }

            item.appendChild(info);
            fragment.appendChild(item);
        }
        container.textContent = '';
        container.appendChild(fragment);
    }

    // ==================== MLS PROVISIONING ====================
    /**
     * Обновить локальную карту leaf'ов из серверного реестра.
     * Нужно после F5 / на втором устройстве / другому admin'у, иначе Remove
     * может целиться в неверный leaf (OpenMLS переиспользует освободившиеся).
     * Возвращает true, если реестр успешно прочитан.
     */
    async function syncMlsLeafMap(mlsGroupId) {
        if (!mlsGroupId || !getToken() || !aethraMLS?.applyLeafMap) return false;
        try {
            const res = await fetch(`/api/mls/group/${encodeURIComponent(mlsGroupId)}/leaves`, {
                credentials: 'include',
                headers: { Authorization: `Bearer ${getToken()}` },
            });
            if (!res.ok) {
                console.warn('leaf registry недоступен:', res.status);
                return false;
            }
            const data = await res.json();
            aethraMLS.applyLeafMap(mlsGroupId, data.leaves || []);
            return true;
        } catch (e) {
            console.warn('leaf registry error:', e);
            return false;
        }
    }

    // Основатель добавляет одного участника: берёт его KeyPackage с сервера, считает
    // commit+welcome локально через WASM, рассылает Welcome адресату и Commit — остальным.
    async function addParticipantToMlsGroup(mlsGroupId, chatId, targetUserId) {
        try {
            const kpRes = await fetch(`/api/key_packages/?user_ids=${targetUserId}`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            if (!kpRes.ok) {
                console.warn(`Не удалось получить KeyPackage пользователя ${targetUserId}`);
                return false;
            }
            const packages = await kpRes.json();
            if (!packages.length) {
                console.warn(`У пользователя ${targetUserId} нет опубликованного KeyPackage — он(а) ещё не открывал(а) приложение. Пропускаем, добавим позже.`);
                return false;
            }
            const keyPackageB64 = packages[0].key_package;

            // ECDH для history-envelope:
            // 1) с самого KeyPackage (ecdh_public_key публикуется при каждом логине)
            // 2) fallback — account recovery public key
            // Раньше брали ТОЛЬКО recovery: после F5, если backup в БД нет
            // (или участник ещё не прошёл setup), конверт не создавался → 404.
            let targetEcdhPub = null;
            if (packages[0].ecdh_public_key) {
                targetEcdhPub = packages[0].ecdh_public_key; // уже base64(JWK)
            }
            if (!targetEcdhPub) {
                try {
                    const ecdhRes = await fetch(`/api/users/${targetUserId}/recovery_public_key`, {
                        headers: { 'Authorization': `Bearer ${token}` }
                    });
                    if (ecdhRes.ok) {
                        targetEcdhPub = btoa(JSON.stringify((await ecdhRes.json()).public_key_jwk));
                    }
                } catch (e) {
                    console.warn(`Не удалось получить recovery-ключ пользователя ${targetUserId}:`, e);
                }
            }

            // Реестр leaf'ов с сервера → точный свободный слот (OpenMLS
            // переиспользует освободившиеся leaf после Remove).
            await syncMlsLeafMap(mlsGroupId);
            const { commit, welcome, ratchetTree, leafIndex } = aethraMLS.addMember(mlsGroupId, keyPackageB64, targetUserId);

            // ── ПОРЯДОК СТРОГО ВАЖЕН ──────────────────────────────────────────────
            // 1. Сначала кладём конверт с ключом истории на сервер.
            //    Только после этого отправляем Welcome/Commit, иначе участник
            //    получит welcome_ready раньше, чем конверт появится на сервере → 404.
            if (targetEcdhPub) {
                const myEcdhPub = await getEcdhPublicKeyB64();
                await initHistoryKey(mlsGroupId, {
                    [targetUserId]: targetEcdhPub,
                    [currentUserId]: myEcdhPub
                });
                console.log(`🔑 Конверт ключа истории отправлен участнику ${targetUserId}`);
            } else {
                console.warn(`⚠️ ECDH-ключ участника ${targetUserId} не найден — конверт истории не создан`);
            }

            // 2. Welcome + RatchetTree — лично для нового участника.
            //    target_leaf_index попадает в серверный реестр leaf'ов: любой
            //    admin/устройство сможет позже выполнить MLS Remove.
            const welcomeRes = await fetch('/api/mls/welcome', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
                body: JSON.stringify({
                    mls_group_id: mlsGroupId,
                    target_user_id: targetUserId,
                    welcome_message: welcome,
                    ratchet_tree: ratchetTree,
                    target_leaf_index: leafIndex != null ? leafIndex : undefined
                })
            });
            if (!welcomeRes.ok) {
                console.warn('MLS Welcome не сохранён:', welcomeRes.status);
            }

            // 3. Commit — всем остальным, кто уже состоит в группе (живьём через WS)
            await fetch('/api/messages/mls/relay', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
                body: JSON.stringify({
                    mls_group_id: mlsGroupId,
                    chat_id: chatId,
                    payload: commit,
                    message_type: "commit"
                })
            });
            // ─────────────────────────────────────────────────────────────────────

            // Mark KP used only after successful Welcome (prevents DoS burn on GET)
            try {
                const kpid = packages[0].key_package_id;
                if (kpid != null) {
                    await fetch('/api/key_packages/consume', {
                        method: 'POST',
                        credentials: 'include',
                        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                        body: JSON.stringify({ key_package_id: kpid, owner_user_id: targetUserId }),
                    });
                }
            } catch (ce) {
                console.warn('KP consume failed (non-fatal):', ce);
            }
            console.log(`✅ Участник ${targetUserId} добавлен в MLS-группу ${mlsGroupId}`);
            return true;
        } catch (e) {
            console.error(`Ошибка добавления участника ${targetUserId} в MLS-группу:`, e);
            return false;
        }
    }

    // Не-основатель пытается вступить в группу: ищет Welcome, адресованный ему лично.
    // Возвращает: 'joined' — успех, 'no_welcome_yet' — основатель ещё не прислал
    // Welcome вовсе, 'stale_welcome' — Welcome пришёл, но локально нет подходящего
    // приватного ключа (например, мы перезагружали страницу уже после приглашения).
    async function joinMlsGroupViaWelcome(mlsGroupId) {
        try {
            const res = await fetch(`/api/mls/group/${mlsGroupId}/welcome`, {
                headers: { 'Authorization': `Bearer ${token}` }
            });
            if (!res.ok) return 'no_welcome_yet';

            const welcomes = await res.json();
            if (!welcomes.length) return 'no_welcome_yet';

            // Пробуем от свежего к старому: после reload KP другой, подходит только
            // Welcome, выписанный под текущий KeyPackage. force=true — сбрасываем
            // локальный Group, если остался от прошлой неудачной попытки.
            let lastErr = null;
            for (const w of welcomes) {
                try {
                    aethraMLS.joinGroup(mlsGroupId, w.welcome_message, w.ratchet_tree, { force: true });
                    // Подтянуть карту leaf'ов: свой leaf и остальные участники.
                    await syncMlsLeafMap(mlsGroupId);
                    return 'joined';
                } catch (e) {
                    lastErr = e;
                    aethraMLS.dropGroup?.(mlsGroupId);
                }
            }
            console.warn("Ошибка вступления в MLS-группу по Welcome:", lastErr);
            return 'stale_welcome';
        } catch (e) {
            console.warn("Ошибка вступления в MLS-группу по Welcome:", e);
            return 'stale_welcome';
        }
    }


    let _mlsBannerTimer = null;
    function showMlsWaitingBanner(show, text) {
        let el = document.getElementById('mlsWaitingBanner');
        if (!el) {
            const container = document.getElementById('messagesContainer');
            if (!container || !container.parentElement) return;
            el = document.createElement('div');
            el.id = 'mlsWaitingBanner';
            el.className = 'hidden mx-4 mb-2 px-4 py-2.5 rounded-xl text-sm bg-amber-500/15 border border-amber-500/30 text-amber-100';
            container.parentElement.insertBefore(el, container);
        }
        if (_mlsBannerTimer) { clearTimeout(_mlsBannerTimer); _mlsBannerTimer = null; }
        if (!show) {
            el.classList.add('hidden');
            el.textContent = '';
            return;
        }
        el.textContent = text || 'Ожидание…';
        el.classList.remove('hidden');
        // Не висеть вечно: через 15с прячем, если так и не вступили в live MLS
        _mlsBannerTimer = setTimeout(() => {
            if (el) el.classList.add('hidden');
        }, 15000);
    }


    /** После F5: прогреть history-keys из IndexedDB/сервера по всем чатам (без live MLS). */
    async function resumeHistoryKeysAfterReload() {
        if (!token || !Array.isArray(chats) || !chats.length) return;
        const ids = [...new Set(chats.map(c => c.mls_group_id).filter(Boolean))];
        console.log('🔑 resume history keys for', ids.length, 'groups');
        for (const gid of ids) {
            try {
                await getHistoryKey(gid, { retries: 2, retryDelayMs: 150 });
            } catch (e) {
                console.warn('history resume fail', gid, e.message || e);
            }
        }
    }

    async function selectChat(chatId) {
      ensureWebSocket();
      chatId = Number(chatId);
      if (selectChat._inflight === chatId) {
          console.log('selectChat: уже выполняется для', chatId);
          return;
      }
      selectChat._inflight = chatId;
      const _clearInflight = () => { if (selectChat._inflight === chatId) selectChat._inflight = null; };
      try {

      // Не leave_chat: иначе WS не доставляет сообщения по другим диалогам.
      // Подписка на все чаты — joinAllChats() после loadMyChats / reconnect.

      selectedChatId = chatId;
      unreadByChat[chatId] = 0;
      showMlsWaitingBanner(false); // сброс от предыдущего чата
      const chat = chats.find(c => c.id === chatId);

      if (chat) {
          selectedMlsGroupId = chat.mls_group_id || null;
          if (chat.chat_type === 'channel') {
            try {
              const ck = await ensureChannelCrypto(chat);
              if (ck) console.log('🔑 channel crypto ready', chatId);
              else console.warn('🔑 channel crypto not ready', chatId);
            } catch (e) { console.warn('ensureChannelCrypto', e); }
          }
          
          // === JOIN CHAT для real-time ===
          if (socket && socket.readyState === WebSocket.OPEN) {
              socket.send(JSON.stringify({
                  type: "join_chat",
                  chat_id: chatId
              }));
          }
      }
    
      if (chat && chat.mls_group_id) {
            selectedMlsGroupId = chat.mls_group_id;
            console.log("Selected MLS Group:", selectedMlsGroupId);

            // Если initMLS() ранее упал (например, WASM ещё не подложен), даём ему
            // ещё один шанс прямо здесь, перед попыткой работы с группой.
            // initMLS() безопасно вызывать повторно: при уже инициализированном MLS
            // он выходит сразу через гварду `if (aethraMLS?.initialized) return`.
            if (!aethraMLS?.initialized) {
                try { await initMLS(); } catch (_) { /* деградируем тихо */ }
            }

            if (aethraMLS && aethraMLS.hasGroup(selectedMlsGroupId)) {
                // Live MLS уже есть в этой сессии.
                showMlsWaitingBanner(false);
            } else if (aethraMLS) {
                try {
                    if (Number(chat.creator_id) === Number(currentUserId)) {
                        // Основатель после F5: НЕ делаем foundGroup+re-Welcome на каждый selectChat —
                        // это ломало эпоху у peer (stale welcome) и делало live «то работает, то нет».
                        // History-key из IDB достаточно для send/receive. Live MLS
                        // поднимаем только при первом bootstrap или по request_welcome от peer.
                        const hk = await getHistoryKey(selectedMlsGroupId, { retries: 3, retryDelayMs: 250 });
                        if (hk) {
                            console.log('ℹ️ Основатель: history-only (без re-found). Live — по запросу peer.');
                            showMlsWaitingBanner(false);
                        } else {
                            console.log('🌱 Основатель: первый bootstrap MLS-группы');
                            aethraMLS.foundGroup(selectedMlsGroupId, { liveReady: true });
                            await getHistoryKey(selectedMlsGroupId, { retries: 1 });
                            for (const participantId of (chat.participants || [])) {
                                if (Number(participantId) === Number(currentUserId)) continue;
                                await addParticipantToMlsGroup(selectedMlsGroupId, chatId, participantId);
                            }
                            showMlsWaitingBanner(false);
                        }
                    } else {
                        // Мы не основатель: пытаемся вступить по Welcome.
                        const joinResult = await joinMlsGroupViaWelcome(selectedMlsGroupId);
                        if (joinResult === 'no_welcome_yet' || joinResult === 'stale_welcome') {
                            // Основатель офлайн / Welcome устарел: ОДИН запрос, без setTimeout-цикла.
                            // Раньше stale_welcome каждые 5с делал selectChat → publish KP → request_welcome
                            // и забивал консоль, пока основатель не появится.
                            if (joinResult === 'stale_welcome') {
                                console.warn("🔁 Welcome устарел — ждём новое приглашение от основателя…");
                                aethraMLS?.dropGroup?.(selectedMlsGroupId);
                            } else {
                                console.warn("⏳ Welcome ещё не пришёл — ждём основателя…");
                            }

                            const waitKey = String(chatId);
                            if (!selectChat._waitingWelcome) selectChat._waitingWelcome = {};
                            if (!selectChat._waitingWelcome[waitKey]) {
                                selectChat._waitingWelcome[waitKey] = true;
                                try { await publishKeyPackage(); } catch (_) {}
                                if (socket && socket.readyState === WebSocket.OPEN && chat.creator_id) {
                                    socket.send(JSON.stringify({
                                        type: "mls_signal",
                                        signal: "request_welcome",
                                        target_user_id: chat.creator_id,
                                        chat_id: chatId,
                                        mls_group_id: selectedMlsGroupId
                                    }));
                                }
                            }
                            // History-key работает offline (envelope + account ECDH в IDB).
                            // MLS live-канал подтянется, когда основатель появится online.
                            // History-first: если ключ истории есть — чат уже рабочий.
                            // Live-MLS догонит, когда основатель снова online (request_welcome).
                            // Постоянный amber-баннер при работающей history только путал.
                            const hk = await getHistoryKey(selectedMlsGroupId, { retries: 4, retryDelayMs: 400 });
                            if (hk) {
                                showMlsWaitingBanner(false);
                                console.log('ℹ️ History-key есть — баннер скрыт; live MLS подтянется при online основателя');
                            } else {
                                showMlsWaitingBanner(true, 'Ожидание первого обмена ключами с собеседником…');
                            }
                                                } else if (joinResult === 'joined') {
                            if (selectChat._attempts) delete selectChat._attempts[chatId];
                            if (selectChat._waitingWelcome) delete selectChat._waitingWelcome[String(chatId)];
                            if (selectChat._staleAttempts) delete selectChat._staleAttempts[chatId];
                            showMlsWaitingBanner(false);
                            await getHistoryKey(selectedMlsGroupId, { retries: 8, retryDelayMs: 400 });
                        }
                    }
                } catch (e) {
                    console.error("Ошибка инициализации MLS-группы:", e);
                }
            }
        } else {
            selectedMlsGroupId = null;
        }

        const chatHeader = document.getElementById('chatName');
        if (chatHeader && chat.mls_group_id) {
            chatHeader.textContent = chat.name ? chat.name : `Чат #${chatId}`;
            const badge = document.createElement('span');
            badge.className = 'text-emerald-400 text-xs ml-2';
            badge.textContent = '🔒 E2EE';
            chatHeader.appendChild(badge);
        }
      
        renderChatList();
        document.getElementById('chatArea').classList.remove('hidden');
        showChatActivePanel();
        // Mobile: на узком экране скрываем сайдбар, показываем чат
        if (window.matchMedia && window.matchMedia('(max-width: 767px)').matches) {
            const side = document.getElementById('sidebar');
            if (side) side.classList.add('hidden');
        }
      
        const res = await fetch(`/api/messages/chat/${chatId}`, {
            headers: { 'Authorization': `Bearer ${token}` }
        });
      
        let messages = [];
        if (res.ok) {
            const serverMsgs = await res.json();
            // merge с тем, что уже пришло по WS во время загрузки
            const byId = new Map();
            for (const m of (messagesCache[chatId] || [])) {
                const id = m.id || m.message_id;
                if (id != null) byId.set(String(id), m);
            }
            for (const m of serverMsgs) {
                const id = m.id || m.message_id;
                if (id != null) byId.set(String(id), m);
            }
            messages = [...byId.values()].sort((a, b) => Number(a.id || a.message_id) - Number(b.id || b.message_id));
            messagesCache[chatId] = messages;
            // Прогреваем ключ истории ДО рендера — иначе первый renderMessages
            // получит null из getHistoryKey и не сможет расшифровать через fallback.
            if (selectedMlsGroupId) await getHistoryKey(selectedMlsGroupId);
            await renderMessages(messages, chatId);
            startGlobalMessageSync();
            renderChatList();
            
            // Потом помечаем как прочитанные
            for (const msg of messages) {
                if (Number(msg.from_user_id || msg.from_user) !== Number(currentUserId) && 
                    (!msg.status || msg.status !== 'read')) {
                    if (msg.id) updateMessageStatus(msg.id, "read");
                }
            }
        }
      
        if (chat) {
            const nm = chat.name || `Чат #${chatId}`;
            document.getElementById('chatName').textContent = nm;
            if (typeof updateChannelComposeVisibility === 'function') {
              updateChannelComposeVisibility(chat);
            }
            const av = document.getElementById('chatAvatar');
            if (av) {
              av.textContent = (nm.trim().charAt(0) || '#').toUpperCase();
              if (chat.chat_type === 'channel') {
                av.className = 'w-10 h-10 bg-gradient-to-br from-amber-500 to-orange-600 rounded-2xl flex items-center justify-center text-xl font-semibold ring-2 ring-offset-2 ring-offset-[#17212b] ring-amber-400/30 shrink-0';
              } else if (chat.chat_type === 'group') {
                av.className = 'w-10 h-10 bg-gradient-to-br from-violet-500 to-fuchsia-600 rounded-2xl flex items-center justify-center text-xl font-semibold ring-2 ring-offset-2 ring-offset-[#17212b] ring-violet-400/30 shrink-0';
              } else {
                av.className = 'w-10 h-10 bg-gradient-to-br from-indigo-400 to-blue-500 rounded-2xl flex items-center justify-center text-xl font-semibold ring-2 ring-offset-2 ring-offset-[#17212b] ring-blue-400/30 shrink-0';
              }
            }
            if (chat.chat_type === 'group') {
              stopPeerPresencePoll();
              setGroupStatusHeader(chat);
              ensureGroupMemberNames(chat.id);
            } else if (chat.chat_type === 'channel') {
              stopPeerPresencePoll();
              const sub = chat.subscriber_count ?? (chat.participants || []).length;
              const el = document.getElementById('chatStatus');
              const text = document.getElementById('chatStatusText');
              const dot = document.getElementById('chatStatusDot');
              if (el) { el.classList.remove('hidden'); el.className = 'text-slate-500 flex items-center gap-1'; }
              if (text) text.textContent = `${sub} подписчик(ов)`;
              if (dot) dot.className = 'w-2 h-2 bg-amber-400 rounded-full';
            } else {
              startPeerPresencePoll();
            }
        }
    
      } finally { _clearInflight(); }
}

    async function updateMessageStatus(messageId, newStatus) {
        if (!messageId) return;

        try {
            await fetch(`/api/messages/message/${messageId}/status?status=${newStatus}`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` }
            });

            // Обновляем статус только в кэше — не перерисовываем весь список.
            // Раньше вызывался renderMessages() здесь, что при N непрочитанных сообщениях
            // давало N полных перерисовок (O(n²) декрипта + DOM-операций).
            if (selectedChatId && messagesCache[selectedChatId]) {
                const cached = messagesCache[selectedChatId].find(m => (m.id || m.message_id) === messageId);
                if (cached) cached.status = newStatus;
            }
        } catch (e) {
            console.error("Failed to update status", e);
        }
    }

    // ==================== READ RECEIPTS (просто при отрисовке) ====================
    const readReceiptSent = new Set();
    const readReceiptInflight = new Set();

    async function markMessageAsRead(messageId) {
        messageId = Number(messageId);
        if (!messageId || !token) return;
        if (readReceiptSent.has(messageId) || readReceiptInflight.has(messageId)) return;
        readReceiptInflight.add(messageId);
        try {
            const res = await fetch(`/api/messages/message/${messageId}/status?status=read`, {
                method: 'POST',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json',
                },
            });
            if (res.ok || res.status === 404 || res.status === 403) {
                readReceiptSent.add(messageId);
            }
        } catch (_) {
        } finally {
            readReceiptInflight.delete(messageId);
        }
    }

    /** Чужое сообщение нарисовано в открытом чате → сразу read. */
    function sendReadOnRender(msg) {
        if (!msg) return;
        const from = Number(msg.from_user_id ?? msg.from_user);
        if (from === Number(currentUserId)) return;
        const id = Number(msg.id || msg.message_id);
        if (!id || id > 1e15) return; // skip client temp ids
        const mt = msg.message_type || 'application';
        if (mt !== 'application' && mt !== 'text') return;
        markMessageAsRead(id);
    }

    function updateReadReceipt(messageId) {
        messageId = Number(messageId);
        if (!messageId) return;
        readReceiptSent.add(messageId);
        updateMessageStatusUi(messageId, 'read');
        for (const cid of Object.keys(messagesCache || {})) {
            const cached = (messagesCache[cid] || []).find(
                m => String(m.id || m.message_id) === String(messageId)
            );
            if (cached) cached.status = 'read';
        }
        if (messagesMap[messageId]) messagesMap[messageId].status = 'read';
    }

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
    // Валидация метаданных из расшифрованного (но недоверенного) payload.
    // media-safety.js грузится до app.js; если его нет — fail closed.
    const _mediaSafety = (typeof window !== 'undefined' && window.AethraMediaSafety) || {};
    const sanitizeThumbDataUrl = _mediaSafety.sanitizeThumbDataUrl || (() => null);
    const mediaAspectRatio = _mediaSafety.mediaAspectRatio || (() => '');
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

    /** Одна попытка XHR-загрузки. Reject с err.status (0 = сеть/нет ответа). */
    function _uploadEncryptedMediaOnce(chatId, ciphertextBytes, { onProgress } = {}) {
        // XHR — чтобы был upload progress (fetch upload progress почти нигде нет)
        return new Promise((resolve, reject) => {
            const form = new FormData();
            form.append('chat_id', String(chatId));
            form.append('file', new Blob([ciphertextBytes], { type: 'application/octet-stream' }), 'blob.bin');
            const xhr = new XMLHttpRequest();
            xhr.open('POST', '/api/media/upload');
            xhr.setRequestHeader('Authorization', `Bearer ${getToken()}`);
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
                    const err = new Error(detail);
                    err.status = xhr.status;
                    reject(err);
                }
            };
            xhr.onerror = () => {
                const err = new Error('Сеть: не удалось загрузить файл');
                err.status = 0;
                reject(err);
            };
            xhr.send(form);
        });
    }

    /**
     * Загрузка ciphertext с bounded retry: только transient-статусы
     * (сеть/5xx/429/408), 401 → один refresh токена. Политика — в
     * media-safety.js (покрыта Node-тестами).
     */
    async function uploadEncryptedMedia(chatId, ciphertextBytes, { onProgress } = {}) {
        const policy = window.AethraMediaSafety || {};
        const maxAttempts = policy.UPLOAD_MAX_ATTEMPTS || 3;
        const isRetryable = policy.isRetryableUploadStatus || (() => false);
        const delayFor = policy.uploadRetryDelayMs || ((a) => 500 * a);
        let lastErr = null;
        for (let attempt = 1; attempt <= maxAttempts; attempt++) {
            try {
                return await _uploadEncryptedMediaOnce(chatId, ciphertextBytes, { onProgress });
            } catch (e) {
                lastErr = e;
                if (e && e.status === 401 && attempt < maxAttempts) {
                    const nt = await refreshAccessToken();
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

    async function fetchAndDecryptMedia(mediaMeta, { authRetried = false } = {}) {
        const res = await fetch(`/api/media/${encodeURIComponent(mediaMeta.id)}`, {
            credentials: 'include',
            headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (res.status === 401 && !authRetried) {
            const nt = await refreshAccessToken();
            if (nt) {
                // One retry only: a server that keeps answering 401 must not
                // turn this into unbounded recursion.
                return fetchAndDecryptMedia(mediaMeta, { authRetried: true });
            }
        }
        if (!res.ok) throw new Error('Не удалось скачать файл (' + res.status + ')');
        const declared = Number(res.headers.get('content-length'));
        if (Number.isFinite(declared) && declared > MEDIA_MAX_CIPHERTEXT_BYTES) {
            throw new Error('Файл слишком большой');
        }
        const buf = await res.arrayBuffer();
        if (buf.byteLength > MEDIA_MAX_CIPHERTEXT_BYTES) {
            throw new Error('Файл слишком большой');
        }
        return decryptMediaBytes(buf, mediaMeta.key, mediaMeta.iv);
    }

    function onAttachFilesSelected(ev) {
        const files = Array.from(ev.target.files || []);
        ev.target.value = '';
        if (!files.length) return;
        if (!selectedChatId) {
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
        if (Number(r.from) === Number(currentUserId)) who = 'Вы';
        else if (r.from != null) {
          try { who = displayNameForUserId(r.from); } catch (_) { who = `id ${r.from}`; }
        }
        const prev = escHtml((r.preview || '').toString().slice(0, 80));
        return `<div class="reply-quote">
            <div class="reply-quote-author">${escHtml(who)}</div>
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
                const dur = m.duration != null ? formatVoiceDuration(m.duration) : '0:00';
                const bars = Array.from({ length: 16 }, () => '<span></span>').join('');
                parts.push(`
                  <div class="voice-msg" data-media-id="${escHtml(m.id)}" data-msg-id="${msgId || ''}">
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
                    ? `<img class="media-thumb" src="${escHtml(thumbUrl)}" alt="">`
                    : '';
                const mediaTag = kind === 'image'
                    ? `<img class="media-full opacity-0 transition-opacity duration-300" data-media-full alt="">`
                    : `<video class="media-full opacity-0 transition-opacity duration-300" data-media-full controls playsinline></video>`;
                parts.push(`
                  <div class="media-frame" data-aspect="${aspect}" data-media-id="${escHtml(m.id)}" data-msg-id="${msgId || ''}">
                    ${thumb}
                    ${mediaTag}
                    <div class="media-spinner" data-media-spinner>
                      <div class="w-8 h-8 border-2 border-white/30 border-t-white rounded-full animate-spin"></div>
                    </div>
                  </div>`);
            } else {
                parts.push(`
                  <div class="media-file-card" data-media-id="${escHtml(m.id)}" data-msg-id="${msgId || ''}">
                    <i data-lucide="file" class="w-8 h-8 shrink-0"></i>
                    <div class="min-w-0 flex-1">
                      <p class="text-sm font-medium truncate">${escHtml(m.name || 'Файл')}</p>
                      <p class="text-xs opacity-70">${formatBytes(m.size || 0)}</p>
                    </div>
                    <button type="button" class="text-xs underline opacity-90" data-media-download>Скачать</button>
                  </div>`);
            }
        }
        if (content.text) {
            // Caption under media (Telegram-like) vs plain text message
            if (content.media && content.media.id) {
                parts.push(`<div class="media-caption">${escHtml(content.text)}</div>`);
            } else {
                parts.push(`<div class="message-text">${escHtml(content.text)}</div>`);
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
                plain = await fetchAndDecryptMedia(mediaMeta);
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
                            durEl.textContent = formatVoiceDuration(full.duration);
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
                        setLucideIcon(playBtn, 'pause', 'w-4 h-4');
                    } else {
                        full.pause();
                        setLucideIcon(playBtn, 'play', 'w-4 h-4');
                    }
                    if (window.lucide) lucide.createIcons();
                };
                full.onended = () => {
                    setLucideIcon(playBtn, 'play', 'w-4 h-4');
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




    // ==================== SERVER SYNC (все чаты) ====================
    // Источник истины — сервер. Poll по всем чатам, не только открытому.
    let _syncTimer = null;
    let _syncInflight = false;
    const SYNC_INTERVAL_MS = 1500;
    const _lastSyncId = {}; // chatId -> max message id seen

    function maxCachedMessageId(chatId) {
        const list = messagesCache[chatId] || [];
        let max = _lastSyncId[chatId] || 0;
        for (const m of list) {
            const id = Number(m.id || m.message_id);
            if (Number.isFinite(id) && id > max && id < 1e15) max = id;
        }
        return max;
    }

    function stopMessageSync() {
        if (_syncTimer) {
            clearInterval(_syncTimer);
            _syncTimer = null;
        }
    }

    /** Глобальный poll всех чатов (и открытого, и фоновых). */
    function startGlobalMessageSync() {
        stopMessageSync();
        if (!token) return;
        _syncTimer = setInterval(() => {
            if (document.hidden) return;
            syncAllChatsFromServer().catch(() => {});
        }, SYNC_INTERVAL_MS);
        setTimeout(() => syncAllChatsFromServer().catch(() => {}), 500);
    }

    // совместимость со старыми вызовами
    function startMessageSync(_chatId) {
        startGlobalMessageSync();
    }

    async function syncAllChatsFromServer() {
        if (!token || _syncInflight) return;
        if (!chats || !chats.length) return;
        _syncInflight = true;
        try {
            // параллельно, но не больше 4
            const list = [...chats];
            let i = 0;
            async function worker() {
                while (i < list.length) {
                    const c = list[i++];
                    try {
                        await syncChatFromServer(c.id, { background: Number(c.id) !== Number(selectedChatId) });
                    } catch (_) {}
                }
            }
            await Promise.all(Array.from({ length: Math.min(4, list.length) }, () => worker()));
        } finally {
            _syncInflight = false;
        }
    }

    async function syncChatFromServer(chatId, { background = false } = {}) {
        if (!token || !chatId) return;
        chatId = Number(chatId);
        const afterId = maxCachedMessageId(chatId);
        const url = afterId > 0
            ? `/api/messages/chat/${chatId}?after_id=${afterId}&limit=50`
            : `/api/messages/chat/${chatId}?limit=40`;
        const res = await fetch(url, {
            headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) return;
        const msgs = await res.json();
        if (!Array.isArray(msgs) || !msgs.length) return;

        const chat = chats.find(c => Number(c.id) === chatId);
        const mlsG = (chat && chat.mls_group_id) || (Number(selectedChatId) === chatId ? selectedMlsGroupId : null);
        if (mlsG) {
            try { await getHistoryKey(mlsG, { retries: 2, retryDelayMs: 100 }); } catch (_) {}
        }

        if (!messagesCache[chatId]) messagesCache[chatId] = [];
        let added = 0;
        for (const raw of msgs) {
            const id = raw.id || raw.message_id;
            if (id == null) continue;
            const nid = Number(id);
            if (nid > (_lastSyncId[chatId] || 0) && nid < 1e15) _lastSyncId[chatId] = nid;

            const msg = {
                ...raw,
                message_id: id,
                payload: raw.encrypted_payload || raw.payload,
                encrypted_payload: raw.encrypted_payload || raw.payload,
                from_user: raw.from_user_id,
                timestamp: raw.created_at || raw.timestamp,
            };
            const existsById = messagesCache[chatId].some(
                m => String(m.id || m.message_id) === String(id)
            );
            // Optimistic bubble: same client_msg_id, temp UUID id
            const cmid = raw.client_msg_id ? String(raw.client_msg_id) : null;
            const optIdx = cmid
                ? messagesCache[chatId].findIndex(
                    m => m.client_msg_id && String(m.client_msg_id) === cmid
                  )
                : -1;

            if (existsById) {
                const cached = messagesCache[chatId].find(
                    m => String(m.id || m.message_id) === String(id)
                );
                if (cached && raw.status) {
                    cached.status = raw.status;
                    if (raw.status === 'read') updateMessageStatusUi(id, 'read');
                }
                continue;
            }

            if (optIdx >= 0) {
                // Merge server row into optimistic — do NOT add second bubble
                const cached = messagesCache[chatId][optIdx];
                cached.id = id;
                cached.message_id = id;
                cached.status = raw.status || cached.status || 'sent';
                cached.created_at = raw.created_at || cached.created_at;
                if (raw.history_payload) cached.history_payload = raw.history_payload;
                if (raw.history_nonce) cached.history_nonce = raw.history_nonce;
                if (raw.expires_at) cached.expires_at = raw.expires_at;
                const el =
                  document.querySelector(`[data-client-msg-id="${cmid}"]`) ||
                  document.querySelector(`[data-message-id="${cmid}"]`);
                if (el) {
                    el.setAttribute('data-message-id', String(id));
                    el.setAttribute('data-client-msg-id', cmid);
                    const timeEl = el.querySelector('.bubble-time');
                    if (raw.expires_at && timeEl && !timeEl.querySelector('[data-expires-at]')) {
                        const exp = buildExpiryEl(raw.expires_at);
                        if (exp) timeEl.appendChild(exp);
                    }
                }
                updateMessageStatusUi(id, cached.status || 'sent');
                continue;
            }

            messagesCache[chatId].push(msg);
            added++;

            const isMine = Number(msg.from_user_id) === Number(currentUserId);
            const mt = msg.message_type || 'application';

            // Открытый чат — рисуем пузырь
            if (Number(selectedChatId) === chatId && (mt === 'application' || mt === 'text')) {
                await renderNewMessage(msg);
            } else if (!isMine && (mt === 'application' || mt === 'text')) {
                // Фоновый чат — unread + preview
                unreadByChat[chatId] = (unreadByChat[chatId] || 0) + 1;
            }

            // Превью для списка
            try {
                let plain = '';
                try { plain = await decryptMlsMessage(msg, mlsG); } catch (_) {}
                if (plain && !String(plain).startsWith('[')) {
                    setChatPreview(chatId, formatPreviewFromPlain(plain, isMine), msg.created_at);
                } else if (!isMine) {
                    setChatPreview(chatId, 'Новое сообщение', msg.created_at);
                }
            } catch (_) {}
        }
        if (added) {
            messagesCache[chatId].sort(
                (a, b) => Number(a.id || a.message_id) - Number(b.id || b.message_id)
            );
            renderChatList();
            if (!background) console.log(`🔄 Sync chat ${chatId}: +${added}`);
        }
    }

    // ==================== VOICE MESSAGES ====================
    let _voiceRecorder = null;
    let _voiceChunks = [];
    let _voiceStream = null;
    let _voiceTimer = null;
    let _voiceStartedAt = 0;
    let _voiceSending = false;
    let _voiceAudioCtx = null;
    let _voiceAnalyser = null;
    let _voiceMeterRaf = null;
    const VOICE_BAR_COUNT = 24;

    function formatVoiceDuration(sec) {
        const s = Math.max(0, Math.round(Number(sec) || 0));
        const m = Math.floor(s / 60);
        const r = s % 60;
        return `${m}:${String(r).padStart(2, '0')}`;
    }

    function _ensureVoiceLiveBars() {
        const el = document.getElementById('voiceLiveWave');
        if (!el) return null;
        if (el.childElementCount !== VOICE_BAR_COUNT) {
            el.textContent = '';
            for (let i = 0; i < VOICE_BAR_COUNT; i++) el.appendChild(document.createElement('i'));
        }
        return el;
    }

    function _startVoiceLevelMeter(stream) {
        _stopVoiceLevelMeter();
        const wave = _ensureVoiceLiveBars();
        if (!wave) return;
        try {
            const AC = window.AudioContext || window.webkitAudioContext;
            _voiceAudioCtx = new AC();
            const src = _voiceAudioCtx.createMediaStreamSource(stream);
            _voiceAnalyser = _voiceAudioCtx.createAnalyser();
            _voiceAnalyser.fftSize = 256;
            _voiceAnalyser.smoothingTimeConstant = 0.65;
            src.connect(_voiceAnalyser);
            // не подключаем к destination — без эха в колонки
            const data = new Uint8Array(_voiceAnalyser.frequencyBinCount);
            const bars = wave.querySelectorAll('i');

            const tick = () => {
                if (!_voiceAnalyser) return;
                _voiceAnalyser.getByteFrequencyData(data);
                // берём низ+середину спектра — голос, не только HF шум
                const n = bars.length;
                const usable = Math.floor(data.length * 0.45);
                for (let i = 0; i < n; i++) {
                    const i0 = Math.floor((i / n) * usable);
                    const i1 = Math.floor(((i + 1) / n) * usable);
                    let sum = 0;
                    for (let j = i0; j < i1; j++) sum += data[j];
                    const avg = sum / Math.max(1, i1 - i0);
                    // 8%..100%
                    const h = 8 + (avg / 255) * 92;
                    bars[i].style.height = h.toFixed(1) + '%';
                }
                _voiceMeterRaf = requestAnimationFrame(tick);
            };
            _voiceMeterRaf = requestAnimationFrame(tick);
        } catch (e) {
            console.warn('voice level meter:', e);
        }
    }

    function _stopVoiceLevelMeter() {
        if (_voiceMeterRaf) {
            cancelAnimationFrame(_voiceMeterRaf);
            _voiceMeterRaf = null;
        }
        _voiceAnalyser = null;
        if (_voiceAudioCtx) {
            try { _voiceAudioCtx.close(); } catch (_) {}
            _voiceAudioCtx = null;
        }
        const wave = document.getElementById('voiceLiveWave');
        if (wave) {
            wave.querySelectorAll('i').forEach((b) => { b.style.height = '8%'; });
        }
    }

    function _voiceMime() {
        const candidates = [
            'audio/webm;codecs=opus',
            'audio/webm',
            'audio/ogg;codecs=opus',
            'audio/mp4',
        ];
        if (typeof MediaRecorder === 'undefined') return '';
        for (const c of candidates) {
            if (MediaRecorder.isTypeSupported(c)) return c;
        }
        return '';
    }

    async function toggleVoiceRecord() {
        if (_voiceRecorder && _voiceRecorder.state === 'recording') {
            await stopVoiceRecord(true);
            return;
        }
        await startVoiceRecord();
    }

    async function startVoiceRecord() {
        if (!selectedChatId) {
            alert('Сначала откройте чат');
            return;
        }
        if (!requireCryptoReady('Запись голосового')) return;
        if (typeof MediaRecorder === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
            alert('Запись голоса не поддерживается в этом браузере');
            return;
        }
        const mime = _voiceMime();
        try {
            _voiceStream = await navigator.mediaDevices.getUserMedia({
                audio: { echoCancellation: true, noiseSuppression: true },
            });
            _voiceChunks = [];
            _voiceRecorder = mime
                ? new MediaRecorder(_voiceStream, { mimeType: mime })
                : new MediaRecorder(_voiceStream);
            _voiceRecorder.ondataavailable = (e) => {
                if (e.data && e.data.size > 0) _voiceChunks.push(e.data);
            };
            _voiceRecorder.start(200);
            _voiceStartedAt = Date.now();
            const bar = document.getElementById('voiceRecBar');
            const btn = document.getElementById('voiceMicBtn');
            if (bar) bar.classList.remove('hidden');
            if (btn) btn.classList.add('border-red-500', 'bg-red-500/10');
            _startVoiceLevelMeter(_voiceStream);
            const timerEl = document.getElementById('voiceRecTimer');
            if (_voiceTimer) clearInterval(_voiceTimer);
            _voiceTimer = setInterval(() => {
                const sec = (Date.now() - _voiceStartedAt) / 1000;
                if (timerEl) timerEl.textContent = formatVoiceDuration(sec);
                if (sec >= 120) stopVoiceRecord(true); // max 2 min
            }, 200);
            if (window.lucide) lucide.createIcons();
        } catch (e) {
            console.error(e);
            alert('Нет доступа к микрофону: ' + (e.message || e));
            _stopVoiceTracks();
        }
    }

    function _stopVoiceTracks() {
        if (_voiceStream) {
            _voiceStream.getTracks().forEach((t) => t.stop());
            _voiceStream = null;
        }
    }

    function cancelVoiceRecord() {
        try {
            if (_voiceRecorder && _voiceRecorder.state !== 'inactive') {
                _voiceRecorder.ondataavailable = null;
                _voiceRecorder.onstop = null;
                _voiceRecorder.stop();
            }
        } catch (_) {}
        _voiceRecorder = null;
        _voiceChunks = [];
        _stopVoiceLevelMeter();
        _stopVoiceTracks();
        if (_voiceTimer) { clearInterval(_voiceTimer); _voiceTimer = null; }
        const bar = document.getElementById('voiceRecBar');
        const btn = document.getElementById('voiceMicBtn');
        if (bar) bar.classList.add('hidden');
        if (btn) btn.classList.remove('border-red-500', 'bg-red-500/10');
        const timerEl = document.getElementById('voiceRecTimer');
        if (timerEl) timerEl.textContent = '0:00';
    }

    function stopVoiceRecord(sendAfter) {
        return new Promise((resolve) => {
            if (!_voiceRecorder || _voiceRecorder.state === 'inactive') {
                cancelVoiceRecord();
                resolve();
                return;
            }
            const duration = (Date.now() - _voiceStartedAt) / 1000;
            const mime = _voiceRecorder.mimeType || _voiceMime() || 'audio/webm';
            _voiceRecorder.onstop = async () => {
                _stopVoiceLevelMeter();
                _stopVoiceTracks();
                if (_voiceTimer) { clearInterval(_voiceTimer); _voiceTimer = null; }
                const bar = document.getElementById('voiceRecBar');
                const btn = document.getElementById('voiceMicBtn');
                if (bar) bar.classList.add('hidden');
                if (btn) btn.classList.remove('border-red-500', 'bg-red-500/10');
                const blob = new Blob(_voiceChunks, { type: mime });
                _voiceChunks = [];
                _voiceRecorder = null;
                if (!sendAfter || blob.size < 500 || duration < 0.4) {
                    resolve();
                    return;
                }
                try {
                    await sendVoiceBlob(blob, duration, mime);
                } catch (e) {
                    console.error(e);
                    alert(e.message || 'Не удалось отправить голосовое');
                }
                resolve();
            };
            try { _voiceRecorder.stop(); } catch (_) { resolve(); }
        });
    }

    async function sendVoiceBlob(blob, duration, mime) {
        if (_voiceSending || !selectedChatId) return;
        _voiceSending = true;
        isSending = true;
        try {
            setUploadProgress(true, 'Шифрование голосового…', 0.1);
            const buf = await blob.arrayBuffer();
            const enc = await encryptMediaBytes(buf);
            setUploadProgress(true, 'Загрузка голосового…', 0.4);
            const uploaded = await uploadEncryptedMedia(selectedChatId, enc.ciphertext, {
                onProgress: (r) => setUploadProgress(true, `Загрузка голосового… ${Math.round(r * 100)}%`, 0.4 + r * 0.5),
            });
            const ext = (mime || '').includes('ogg') ? 'ogg' : (mime || '').includes('mp4') ? 'm4a' : 'webm';
            const payloadObj = {
                t: 'voice',
                text: '',
                media: {
                    id: uploaded.id,
                    mime: mime || 'audio/webm',
                    name: `voice.${ext}`,
                    size: blob.size,
                    duration: Math.round(duration * 10) / 10,
                    key: enc.keyB64,
                    iv: enc.ivB64,
                },
            };
            await _sendMlsPlaintext(JSON.stringify(payloadObj), payloadObj);
            try {
                setChatPreview(selectedChatId, 'Вы: Голосовое сообщение');
                renderChatList();
            } catch (_) {}
        } finally {
            setUploadProgress(false);
            _voiceSending = false;
            isSending = false;
        }
    }


    // ==================== CHANNEL CRYPTO (shared AES, history-style) ====================
    function channelCryptoKeyId(chatId) {
      return 'channel:' + String(chatId);
    }

    function _channelKeyStorageKey(chatId) {
      return 'aethra_channel_key_' + String(chatId);
    }

    async function _importChannelKeyRaw(rawBytes) {
      return crypto.subtle.importKey(
        'raw', rawBytes,
        { name: 'AES-GCM', length: 256 },
        true,
        ['encrypt', 'decrypt']
      );
    }

    async function loadChannelKeyFromStorage(chatId) {
      const kid = channelCryptoKeyId(chatId);
      if (_historyKeyCache[kid]) return _historyKeyCache[kid];
      try {
        const b64 = localStorage.getItem(_channelKeyStorageKey(chatId));
        if (!b64) return null;
        const bin = atob(b64);
        const raw = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) raw[i] = bin.charCodeAt(i);
        const key = await _importChannelKeyRaw(raw);
        _historyKeyCache[kid] = key;
        return key;
      } catch (e) {
        console.warn('loadChannelKeyFromStorage', e);
        return null;
      }
    }

    async function saveChannelKeyToStorage(chatId, cryptoKey) {
      try {
        const raw = new Uint8Array(await crypto.subtle.exportKey('raw', cryptoKey));
        const b64 = btoa(String.fromCharCode(...raw));
        localStorage.setItem(_channelKeyStorageKey(chatId), b64);
        _historyKeyCache[channelCryptoKeyId(chatId)] = cryptoKey;
      } catch (e) {
        console.warn('saveChannelKeyToStorage', e);
      }
    }

    async function generateAndStoreChannelKey(chatId) {
      const key = await crypto.subtle.generateKey(
        { name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']
      );
      await saveChannelKeyToStorage(chatId, key);
      return key;
    }

    const _channelEnvelope404 = new Set(); // chatIds that returned 404 (don't spam)
    const _channelDistributed = new Set(); // admin already pushed envelopes this session

    async function fetchChannelKeyEnvelope(chatId) {
      if (!getToken()) return null;
      const cid = String(chatId);
      if (_channelEnvelope404.has(cid)) return null;
      try {
        const res = await fetch(`/api/channels/${chatId}/key_envelopes/me`, {
          headers: { Authorization: `Bearer ${getToken()}` },
          credentials: 'include',
        });
        if (res.status === 404) {
          _channelEnvelope404.add(cid);
          return null;
        }
        if (!res.ok) return null;
        const data = await res.json();
        if (!data.encrypted_key) return null;
        const key = await decryptEnvelope(data.encrypted_key);
        if (key) {
          await saveChannelKeyToStorage(chatId, key);
          _channelEnvelope404.delete(cid);
          return key;
        }
      } catch (e) {
        console.warn('fetchChannelKeyEnvelope', e);
      }
      return null;
    }

async function fetchChannelKeyFromServer(chatId) {
      if (!getToken()) return null;
      try {
        const res = await fetch(`/api/channels/${chatId}/crypto_key`, {
          headers: { Authorization: `Bearer ${getToken()}` },
          credentials: 'include',
        });
        if (!res.ok) return null;
        const data = await res.json();
        if (!data.key_b64) return null;
        const bin = atob(data.key_b64);
        const raw = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) raw[i] = bin.charCodeAt(i);
        if (raw.length !== 32) {
          console.warn('channel server key unexpected length', raw.length);
        }
        const key = await _importChannelKeyRaw(raw);
        await saveChannelKeyToStorage(chatId, key);
        return key;
      } catch (e) {
        console.warn('fetchChannelKeyFromServer', e);
        return null;
      }
    }

    async function uploadChannelKeyToServer(chatId, cryptoKey) {
      if (!getToken() || !cryptoKey) return false;
      try {
        const raw = new Uint8Array(await crypto.subtle.exportKey('raw', cryptoKey));
        const key_b64 = btoa(String.fromCharCode(...raw));
        const res = await fetch(`/api/channels/${chatId}/crypto_key`, {
          method: 'PUT',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${getToken()}`,
          },
          credentials: 'include',
          body: JSON.stringify({ key_b64, key_version: 1 }),
        });
        if (res.ok) {
          console.log('🔑 channel key published to server', chatId);
          return true;
        }
        console.warn('upload channel key failed', res.status);
      } catch (e) {
        console.warn('uploadChannelKeyToServer', e);
      }
      return false;
    }

    /** Ensure channel AES key is in _historyKeyCache under channel:{id}. */
    async function ensureChannelCrypto(chat) {
      if (!chat || chat.chat_type !== 'channel') return null;
      const chatId = chat.id;
      const kid = channelCryptoKeyId(chatId);
      let key = _historyKeyCache[kid] || await loadChannelKeyFromStorage(chatId);
      const isAdmin = chat.my_role === 'admin' ||
        (chat.creator_id != null && Number(chat.creator_id) === Number(currentUserId));

      // Prefer server-held key (works when admin offline)
      if (!key) {
        key = await fetchChannelKeyFromServer(chatId);
      }
      // Legacy: per-user envelopes
      if (!key) {
        key = await fetchChannelKeyEnvelope(chatId);
      }
      if (!key && isAdmin) {
        key = await generateAndStoreChannelKey(chatId);
      }
      if (key && isAdmin) {
        // Publish once so future subscribers can fetch offline
        try { await uploadChannelKeyToServer(chatId, key); } catch (e) {
          console.warn('publish channel key', e);
        }
        // Best-effort legacy envelopes too
        if (!_channelDistributed.has(String(chatId))) {
          try {
            await distributeChannelKeyToSubscribers(chatId, key);
            _channelDistributed.add(String(chatId));
          } catch (e) {
            console.warn('distributeChannelKey', e);
          }
        }
      }
      return key || null;
    }

    async function _ecdhPubForUser(uid) {
      // 1) recovery public key
      try {
        const ecdhRes = await fetch(`/api/users/${uid}/recovery_public_key`, {
          headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (ecdhRes.ok) {
          const j = await ecdhRes.json();
          if (j.public_key_jwk) return btoa(JSON.stringify(j.public_key_jwk));
        }
      } catch (_) {}
      // 2) MLS key package ecdh_public_key
      try {
        const kpRes = await fetch(`/api/key_packages/?user_ids=${uid}`, {
          headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (kpRes.ok) {
          const packages = await kpRes.json();
          const list = Array.isArray(packages) ? packages : (packages.packages || packages.key_packages || []);
          const first = list[0] || (packages[uid] && packages[uid][0]);
          if (first && first.ecdh_public_key) return first.ecdh_public_key;
        }
      } catch (_) {}
      return null;
    }

    async function distributeChannelKeyToSubscribers(chatId, cryptoKey) {
      if (!getToken() || !cryptoKey) return;
      let members;
      try {
        const res = await fetch(`/api/channels/${chatId}/members`, {
          headers: { Authorization: `Bearer ${getToken()}` },
          credentials: 'include',
        });
        if (!res.ok) return;
        members = await res.json();
      } catch (_) { return; }
      let rawAes;
      try {
        rawAes = new Uint8Array(await crypto.subtle.exportKey('raw', cryptoKey));
      } catch (_) { return; }
      const envelopes = [];
      for (const m of members || []) {
        const uid = Number(m.id);
        if (uid === Number(currentUserId)) continue;
        const targetEcdhPub = await _ecdhPubForUser(uid);
        if (!targetEcdhPub) {
          console.warn('🔑 no ECDH pub for subscriber', uid);
          continue;
        }
        try {
          const encrypted_key = await encryptKeyForRecipient(rawAes, targetEcdhPub);
          envelopes.push({ user_id: uid, encrypted_key, key_version: 1 });
        } catch (e) {
          console.warn('channel envelope for', uid, e);
        }
      }
      if (!envelopes.length) {
        console.warn('🔑 no channel envelopes to upload (need peer ECDH keys)');
        return;
      }
      try {
        const up = await fetch(`/api/channels/${chatId}/key_envelopes`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${getToken()}`,
          },
          credentials: 'include',
          body: JSON.stringify({ envelopes }),
        });
        if (up.ok) console.log('🔑 channel key envelopes uploaded:', envelopes.length);
        else console.warn('🔑 envelope upload failed', up.status);
      } catch (e) {
        console.warn('upload channel envelopes', e);
      }
    }

    function isChannelChat(chatOrId) {
      if (chatOrId && typeof chatOrId === 'object') return chatOrId.chat_type === 'channel';
      const c = (typeof chats !== 'undefined' ? chats : []).find(x => Number(x.id) === Number(chatOrId));
      return c && c.chat_type === 'channel';
    }


    // ==================== SEND MESSAGE ====================
    let isSending = false;

    async function sendMessage() {
        if (isSending) return;
        const input = document.getElementById('messageInput');
        if (!input) return;
        const text = (input.value || '').trim();
        const hasAttach = pendingAttachments.length > 0;

        if (!selectedChatId) {
            alert('Выберите чат');
            return;
        }
        const _chatForSend = (typeof chats !== 'undefined' ? chats : []).find(c => Number(c.id) === Number(selectedChatId));
        const _isChannelSend = _chatForSend && _chatForSend.chat_type === 'channel';
        if (_isChannelSend && !isChannelAdminUser(_chatForSend)) {
            alert('Только администраторы канала могут публиковать');
            return;
        }
        if ((!text && !hasAttach)) return;

        // Lock immediately — before any await (prevents double Enter / double click)
        isSending = true;
        input.disabled = true;

        try {
            if (!_isChannelSend && !selectedMlsGroupId) {
                alert('Канал шифрования ещё не готов. Откройте чат ещё раз или дождитесь собеседника онлайн.');
                return;
            }
            if (!requireCryptoReady('Отправка')) return;
            if (_isChannelSend) {
                const ck = await ensureChannelCrypto(_chatForSend);
                if (!ck) {
                    alert('Ключ канала ещё не получен. Откройте канал ещё раз или дождитесь, пока админ раздаст ключи.');
                    return;
                }
            } else if (!aethraMLS?.initialized) {
                const hk = selectedMlsGroupId && _historyKeyCache[selectedMlsGroupId];
                if (!hk) {
                    alert("Шифрование ещё инициализируется, подождите секунду...");
                    return;
                }
            }

            // Режим редактирования — PATCH вместо нового сообщения
            if (editingMessageId != null && text && !hasAttach) {
                await _submitEdit(editingMessageId, text);
                input.value = '';
                cancelEdit();
                return;
            }
            if (editingMessageId != null && hasAttach) {
                alert('При редактировании нельзя менять вложения — только текст');
                return;
            }

            // 1) Вложения. Подпись (text) — в одно сообщение с последним media (фото+caption).
            const queue = [...pendingAttachments];
            clearPendingAttachments();
            const caption = text;
            let captionUsed = false;

            const total = queue.length;
            for (let i = 0; i < queue.length; i++) {
                const att = queue[i];
                const isLast = i === queue.length - 1;
                setUploadProgress(true, `Подготовка «${att.file.name}» (${i + 1}/${total})…`, (i) / total);
                const fileForSend = await maybeCompressImageFile(att.file);
                setUploadProgress(true, `Шифрование «${fileForSend.name}» (${i + 1}/${total})…`, (i + 0.05) / total);
                const buf = await fileForSend.arrayBuffer();
                const enc = await encryptMediaBytes(buf);
                setUploadProgress(true, `Загрузка «${att.file.name}» (${i + 1}/${total})…`, (i + 0.15) / total);
                const uploaded = await uploadEncryptedMedia(selectedChatId, enc.ciphertext, {
                    onProgress: (r) => setUploadProgress(
                        true,
                        `Загрузка «${att.file.name}» (${i + 1}/${total})… ${Math.round(r * 100)}%`,
                        (i + r) / total
                    ),
                });
                const kind = att.kind; // image | video | file
                // Caption only on last attachment when there is text
                const msgText = (isLast && caption) ? caption : '';
                if (msgText) captionUsed = true;
                const payloadObj = {
                    t: kind,
                    text: msgText,
                    media: {
                        id: uploaded.id,
                        mime: fileForSend.type || att.file.type || 'application/octet-stream',
                        name: fileForSend.name || att.file.name,
                        size: fileForSend.size || att.file.size,
                        w: att.w || null,
                        h: att.h || null,
                        key: enc.keyB64,
                        iv: enc.ivB64,
                        thumb: att.thumbDataUrl || null,
                    },
                };
                const plain = JSON.stringify(payloadObj);
                await _sendMlsPlaintext(plain, payloadObj);
            }

            // 2) Текст отдельно только если не было вложений (или caption не вшили)
            if (text && !captionUsed) {
                input.value = '';
                await _sendMlsPlaintext(text, { t: 'text', text });
            } else if (captionUsed) {
                input.value = '';
            }
        } catch (e) {
            console.error("Send error:", e);
            alert(e.message || "Ошибка при отправке сообщения");
        } finally {
            setUploadProgress(false);
            isSending = false;
            input.disabled = false;
            input.focus();
        }
    }
    window.sendMessage = sendMessage;

    async function _submitEdit(messageId, newText) {
        const contentObj = { t: 'text', text: newText };
        // preserve reply_to from original if any
        const orig = messagesMap[messageId] || (messagesCache[selectedChatId] || []).find(
            m => String(m.id || m.message_id) === String(messageId)
        );
        if (orig) {
            try {
                const oldPlain = await decryptMlsMessage(orig, selectedMlsGroupId);
                const oc = parseMessageContent(oldPlain);
                if (oc.reply_to) contentObj.reply_to = oc.reply_to;
            } catch (_) {}
        }
        const plainText = JSON.stringify(contentObj);

        let historyEnc = await encryptForHistory(selectedMlsGroupId, plainText);
        if (!historyEnc) {
            await getHistoryKey(selectedMlsGroupId, { retries: 2, retryDelayMs: 200 });
            historyEnc = await encryptForHistory(selectedMlsGroupId, plainText);
        }
        let encryptedPayload = null;
        if (aethraMLS && selectedMlsGroupId && aethraMLS.hasGroup(selectedMlsGroupId)) {
            try {
                encryptedPayload = await aethraMLS.encryptMessage(selectedMlsGroupId, plainText);
            } catch (e) {
                console.warn('MLS edit encrypt fail', e);
            }
        }
        if (!encryptedPayload) {
            const noise = crypto.getRandomValues(new Uint8Array(32));
            encryptedPayload = btoa(String.fromCharCode(...noise));
        }
        if (!historyEnc && !encryptedPayload) throw new Error('Не удалось зашифровать правку');

        const res = await fetch(`/api/messages/message/${messageId}`, {
            method: 'PATCH',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${token}`,
            },
            body: JSON.stringify({
                encrypted_payload: encryptedPayload,
                history_payload: historyEnc?.history_payload,
                history_nonce: historyEnc?.history_nonce,
                message_type: 'application',
            }),
        });
        if (!res.ok) throw new Error(await res.text().catch(() => 'edit failed'));
        const updated = await res.json();
        mlsPlaintextCache[messageId] = plainText;
        await _applyMessageEdit({
            message_id: messageId,
            payload: encryptedPayload,
            history_payload: historyEnc?.history_payload,
            history_nonce: historyEnc?.history_nonce,
            edited_at: updated.edited_at,
            from_user_id: currentUserId,
        });
    }

    async function _sendMlsPlaintext(plainText, contentObj) {
        // History-first + outbox: сообщение появляется сразу (optimistic UI),
        // уходит на сервер сейчас или ставится в очередь при offline/ошибке сети.
        const clientMsgId = (crypto.randomUUID && crypto.randomUUID()) ||
            (`c-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`);
        const chatId = selectedChatId;
        // Channels: no MLS — encrypt only via channel AES key (history_payload)
        const _chatObj = (typeof chats !== 'undefined' ? chats : []).find(c => Number(c.id) === Number(chatId));
        const mlsGroupId = (_chatObj && _chatObj.chat_type === 'channel')
            ? channelCryptoKeyId(chatId)
            : selectedMlsGroupId;

        // Reply: вшиваем quote в plaintext JSON (сервер видит только reply_to_id)
        let replyToId = null;
        if (replyMessage && contentObj && typeof contentObj === 'object') {
            const rid = replyMessage.id || replyMessage.message_id;
            if (rid != null && !String(rid).startsWith('c-')) {
                replyToId = Number(rid);
                let preview = '';
                try {
                    const rp = await decryptMlsMessage(replyMessage, mlsGroupId);
                    const rc = parseMessageContent(rp);
                    preview = (rc.text || rc.t || '').toString().slice(0, 100);
                } catch (_) {}
                contentObj.reply_to = {
                    id: replyToId,
                    from: replyMessage.from_user_id || replyMessage.from_user,
                    preview,
                };
                plainText = JSON.stringify(contentObj);
            }
        } else if (contentObj && typeof contentObj === 'object' && contentObj.t) {
            // нормализуем plaintext как JSON, если передали объект
            if (plainText === contentObj.text || plainText === contentObj) {
                plainText = JSON.stringify(contentObj);
            }
        }

        // 1) History AES — ОБЯЗАТЕЛЕН (сервер-sync / offline). Без него peer не прочитает.
        let historyEnc = await encryptForHistory(mlsGroupId, plainText);
        if (!historyEnc) {
            await getHistoryKey(mlsGroupId, { retries: 6, retryDelayMs: 250 });
            historyEnc = await encryptForHistory(mlsGroupId, plainText);
        }
        if (!historyEnc) {
            throw new Error(
                'Нет ключа истории. Откройте чат ещё раз после того, как оба были online, ' +
                'или дождитесь обмена ключами.'
            );
        }

        // 2) MLS — опционально (live epoch)
        let encryptedPayload = null;
        // После F5 hasGroup может быть true от «пустого» re-found — live encrypt только если liveReady
        const canMls = aethraMLS && mlsGroupId && (
            typeof aethraMLS.isLiveReady === 'function'
                ? aethraMLS.isLiveReady(mlsGroupId)
                : aethraMLS.hasGroup(mlsGroupId)
        );
        if (canMls) {
            try {
                encryptedPayload = await aethraMLS.encryptMessage(mlsGroupId, plainText);
            } catch (e) {
                console.warn('MLS encrypt недоступен, шлём через history-key:', e.message || e);
            }
        }

        // Opaque placeholder, если MLS нет — получатель читает history_payload
        if (!encryptedPayload) {
            const noise = crypto.getRandomValues(new Uint8Array(32));
            encryptedPayload = toB64(noise);
        }

        const optimistic = {
            id: clientMsgId,
            message_id: clientMsgId,
            client_msg_id: clientMsgId,
            chat_id: chatId,
            from_user: currentUserId,
            from_user_id: currentUserId,
            payload: encryptedPayload,
            encrypted_payload: encryptedPayload,
            message_type: 'application',
            timestamp: new Date().toISOString(),
            created_at: new Date().toISOString(),
            status: 'pending',
            plainText_local: plainText,
            ...(historyEnc || {}),
        };
        mlsPlaintextCache[clientMsgId] = plainText;
        if (chatId) {
            if (!messagesCache[chatId]) messagesCache[chatId] = [];
            messagesCache[chatId].push(optimistic);
        }
        await renderNewMessage(optimistic);

        const fwdMeta = window._pendingForwardMeta || null;
        if (window._pendingForwardMeta) window._pendingForwardMeta = null;
        const queueItem = {
            client_msg_id: clientMsgId,
            user_id: currentUserId != null ? Number(currentUserId) : null,
            chat_id: chatId,
            mls_group_id: mlsGroupId,
            payload: encryptedPayload,
            message_type: 'application',
            plainText: plainText,
            reply_to_id: replyToId,
            created_at: Date.now(),
            attempts: 0,
            ...(historyEnc || {}),
            ...(fwdMeta || {}),
        };
        cancelReply();

        const online = typeof navigator === 'undefined' || navigator.onLine;
        if (!online) {
            queueItem.status = 'queued';
            await outboxPut(queueItem);
            updateMessageStatusUi(clientMsgId, 'queued');
            await updateOutboxBadge();
            setNetworkBanner(false);
            return;
        }

        try {
            updateMessageStatusUi(clientMsgId, 'sending');
            const sent = await _deliverToServer(queueItem);
            const serverId = sent && typeof sent === 'object' ? sent.id : sent;
            if (chatId && messagesCache[chatId]) {
                const cached = messagesCache[chatId].find(m => m.client_msg_id === clientMsgId || m.id === clientMsgId);
                if (cached) {
                    cached.id = serverId;
                    cached.message_id = serverId;
                    cached.status = 'sent';
                    if (sent && sent.expires_at) cached.expires_at = sent.expires_at;
                }
            }
            if (serverId != null) {
                mlsPlaintextCache[serverId] = plainText;
                _applySentMetaToUi(clientMsgId, serverId, sent);
                updateMessageStatusUi(serverId, 'sent');
            } else {
                _applySentMetaToUi(clientMsgId, null, sent);
                updateMessageStatusUi(clientMsgId, 'sent');
            }
            console.log('✅ Сообщение отправлено, ID:', serverId);
            try {
                const c = parseMessageContent(plainText);
                const prev = c.text || (c.t === 'image' ? 'Фото' : c.t === 'video' ? 'Видео' : c.t === 'file' ? 'Файл' : 'Сообщение');
                setChatPreview(chatId, `Вы: ${prev}`);
                renderChatList();
            } catch (_) {}
        } catch (e) {
            console.warn('Отправка не удалась — в outbox:', e);
            queueItem.attempts = 1;
            queueItem.last_error = String(e && e.message || e);
            await outboxPut(queueItem);
            updateMessageStatusUi(clientMsgId, 'failed');
            await updateOutboxBadge();
            // Sprint D: не ждём только online/WS — ставим timer retry
            if (_outboxBackoffMs <= 0) _outboxBackoffMs = OUTBOX_BACKOFF_MIN_MS;
            _scheduleOutboxRetry();
        }
    }

    /** Обновить optimistic bubble: client id → server id + TTL badge. */
    function _applySentMetaToUi(clientMsgId, serverId, sent) {
        const el = document.querySelector(`[data-message-id="${clientMsgId}"]`)
            || document.querySelector(`[data-client-msg-id="${clientMsgId}"]`);
        if (!el) return;
        if (serverId != null) {
            el.setAttribute('data-message-id', String(serverId));
            el.setAttribute('data-client-msg-id', clientMsgId);
        }
        const expiresAt = sent && sent.expires_at;
        const timeEl = el.querySelector('.bubble-time');
        if (expiresAt && timeEl && !timeEl.querySelector('[data-expires-at]')) {
            const exp = buildExpiryEl(expiresAt);
            if (exp) timeEl.appendChild(exp);
        }
    }

    /** Доставка на сервер: каналы → POST /api/messages/; иначе MLS relay */
    async function _deliverToServer(item) {
        const isChannel =
            (item.mls_group_id && String(item.mls_group_id).startsWith('channel:')) ||
            (typeof chats !== 'undefined' &&
                (chats || []).some(
                    (c) => Number(c.id) === Number(item.chat_id) && c.chat_type === 'channel'
                ));

        let res;
        if (isChannel) {
            // Channel: no MLS group — regular message API (history_payload is E2EE body)
            res = await fetch('/api/messages/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${token}`,
                },
                body: JSON.stringify({
                    chat_id: item.chat_id,
                    encrypted_payload: item.payload || item.encrypted_payload || 'channel',
                    message_type: item.message_type || 'application',
                    history_payload: item.history_payload || undefined,
                    history_nonce: item.history_nonce || undefined,
                    client_msg_id: item.client_msg_id || undefined,
                    reply_to_id: item.reply_to_id || undefined,
                    forwarded_from_message_id: item.forwarded_from_message_id || undefined,
                    forwarded_from_chat_id: item.forwarded_from_chat_id || undefined,
                }),
            });
        } else {
            res = await fetch('/api/messages/mls/relay', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${token}`,
                },
                body: JSON.stringify({
                    mls_group_id: item.mls_group_id,
                    chat_id: item.chat_id,
                    payload: item.payload,
                    message_type: item.message_type || 'application',
                    history_payload: item.history_payload || undefined,
                    history_nonce: item.history_nonce || undefined,
                    client_msg_id: item.client_msg_id || undefined,
                    reply_to_id: item.reply_to_id || undefined,
                    forwarded_from_message_id: item.forwarded_from_message_id || undefined,
                    forwarded_from_chat_id: item.forwarded_from_chat_id || undefined,
                }),
            });
        }
        if (!res.ok) {
            const errText = await res.text().catch(() => '');
            throw new Error(`HTTP ${res.status} ${errText}`.trim());
        }
        const responseData = await res.json();
        return {
            id: responseData.id || responseData.message_id || null,
            expires_at: responseData.expires_at || null,
        };
    }


// ==================== XSS HELPER ====================

function safeAvatarUrl(url) {
    // Только локальные загруженные аватары — блокируем внешние tracking-pixel URL.
    if (!url || typeof url !== 'string') return null;
    const u = url.trim();
    if (u.startsWith('/static/avatars/') && !u.includes('..') && !u.includes('://')) {
        return u;
    }
    return null;
}

/** CSP-safe avatar (data URL) — replaces via.placeholder.com */
function _localAvatarDataUrl(letter) {
    const ch = String(letter || '?').charAt(0).toUpperCase();
    const svg =
        `<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128">` +
        `<rect width="128" height="128" fill="#4f46e5"/>` +
        `<text x="64" y="80" text-anchor="middle" font-size="56" font-family="sans-serif" fill="#fff">${ch}</text>` +
        `</svg>`;
    return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}

/**
 * Разобрать HTML-строку: один корневой элемент → Element, несколько → DocumentFragment.
 * ТОЛЬКО для HTML, собранного внутренними билдерами (buildMessageBodyHtml,
 * groupSenderLabelHtml), где весь пользовательский контент проходит escHtml().
 * Для любого нового контента использовать DOM API/textContent напрямую.
 */
function _htmlToElement(html) {
    if (!html) return null;
    const tmp = document.createElement('template');
    tmp.innerHTML = String(html).trim();
    if (!tmp.content.firstElementChild) return null;
    // Несколько корневых элементов (forwarded-label + media + caption,
    // reply-quote + text, ...) нельзя терять: отдаём весь fragment.
    if (tmp.content.children.length === 1) return tmp.content.firstElementChild;
    return tmp.content;
}

function escHtml(str) {
    if (str == null) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

// ==================== RENDER MESSAGES ====================

    function scrollMessagesToEnd(force) {
      const container = document.getElementById('messagesContainer');
      if (!container) return;
      const go = () => {
        container.scrollTop = container.scrollHeight;
      };
      go();
      // after images/fonts layout
      requestAnimationFrame(() => {
        go();
        setTimeout(go, 50);
        setTimeout(go, 200);
      });
    }

async function renderMessages(messages, expectedChatId = null) {
    // Пока грузилась история, пользователь мог переключить чат: старый async-ответ
    // не должен перерисовать контейнер чужим чатом.
    if (expectedChatId != null && Number(expectedChatId) !== Number(selectedChatId)) {
        console.log('renderMessages: stale chat, skip', expectedChatId);
        return;
    }
    const container = document.getElementById('messagesContainer');

    // Накапливаем элементы в DocumentFragment — одна запись в DOM в конце (O(n) вместо O(n²)),
    // без innerHTML: защита от stored XSS даже если где-то забудут escHtml().
    const contentByMsgId = {};
    const fragment = document.createDocumentFragment();
    messagesMap = {};

    for (const msg of messages) {
        // commit/proposal — служебные MLS-сообщения, применяем к группе, не рисуем
        if (msg.message_type && msg.message_type !== "application" && msg.message_type !== "text") {
            try { await decryptMlsMessage(msg, selectedMlsGroupId); } catch (e) {}
            continue;
        }

        if (isLocallyHidden(msg.id)) continue;
        if (msg.is_deleted) continue;
        messagesMap[msg.id] = msg;

        const isMine = Number(msg.from_user_id || msg.from_user) === Number(currentUserId);
        const date = formatMsgClock(msg.created_at || msg.timestamp || Date.now());

        let displayText = "[Расшифровка...]";
        try {
            displayText = await decryptMlsMessage(msg, selectedMlsGroupId);
        } catch (e) {}
        const content = parseMessageContent(displayText);
        contentByMsgId[String(msg.id)] = content;
        if (!hasRenderableBody(content)) continue;
        let bodyHtml = (displayText === "[Расшифровка...]" || displayText === "[Не удалось расшифровать]")
            ? `<div class="message-text">${escHtml(displayText)}</div>`
            : buildMessageBodyHtml(content, msg.id);

        const editedMark = (!msg.is_deleted && msg.edited_at) ? '<span class="text-[10px] text-slate-500 ml-1">изм.</span>' : '';
        const senderLabel = groupSenderLabelHtml(msg.from_user_id || msg.from_user, isMine);

        const div = document.createElement('div');
        div.className = `flex ${isMine ? 'justify-end' : 'justify-start'} mb-4`;
        div.setAttribute('data-message-id', msg.id);
        if (msg.client_msg_id) div.setAttribute('data-client-msg-id', msg.client_msg_id);

        const bubble = document.createElement('div');
        bubble.className = `${isMine ? 'bubble-me' : 'bubble-other'}${content && content.media ? ' bubble-media' : ''}`;

        // Sender label (group only) — уже escHtml() внутри groupSenderLabelHtml
        if (senderLabel) {
            const el = _htmlToElement(senderLabel);
            if (el) bubble.appendChild(el);
        }

        // Тело сообщения (текст + медиа) — уже escHtml() внутри buildMessageBodyHtml
        const bodyEl = _htmlToElement(bodyHtml);
        if (bodyEl) bubble.appendChild(bodyEl);

        // Время + пометка редактирования + статус — только DOM
        const timeDiv = document.createElement('div');
        timeDiv.className = 'bubble-time';
        timeDiv.textContent = date;
        if (typeof editedMark !== 'undefined' && editedMark) {
            const em = document.createElement('span');
            em.className = 'text-[10px] text-slate-500 ml-1';
            em.textContent = 'изм.';
            timeDiv.appendChild(em);
        }
        const statusEl = buildStatusEl(msg.status || 'sent', msg.chat_id || selectedChatId);
        if (statusEl) timeDiv.appendChild(statusEl);
        const expiryEl = buildExpiryEl(msg.expires_at);
        if (expiryEl) timeDiv.appendChild(expiryEl);

        bubble.appendChild(timeDiv);
        div.appendChild(bubble);
        fragment.appendChild(div);
    }

    container.textContent = '';
    // Old frame elements are detached now: their blob: URLs are safe to free
    // (hydrateMediaIn below only creates URLs for the new frames).
    revokeAllMediaUrls();
    container.appendChild(fragment);
    scrollMessagesToEnd(true);
    container.scrollTop = container.scrollHeight;
        await hydrateMediaIn(container, contentByMsgId);
    // Read receipts для всех чужих, которые отрисовали
    for (const msg of messages) {
        sendReadOnRender(msg);
    }
    // Sprint E/F: hydrate reactions + pins
    if (selectedChatId != null) {
        try { await loadChatReactions(selectedChatId); } catch (_) {}
        try { await refreshPinsBar(); } catch (_) {}
        try { updateDisappearIndicator(); syncDisappearSelect(); } catch (_) {}
    }
}

// ==================== RENDER NEW MESSAGE ====================
async function renderNewMessage(msg) {
    // commit/proposal — нет текста для отображения, только обновление состояния группы
    if (msg.message_type && msg.message_type !== "application" && msg.message_type !== "text") {
        return;
    }

    const container = document.getElementById('messagesContainer');
    if (!container) return;
    const isMine = Number(msg.from_user || msg.from_user_id) === Number(currentUserId);
    const date = formatMsgClock(msg.timestamp || msg.created_at || Date.now());
    const messageId = msg.message_id || msg.id || Date.now();

    // Не дублируем пузырь (WS + sync + optimistic client_msg_id)
    const cmidAttr = msg.client_msg_id ? String(msg.client_msg_id) : null;
    if (
        container.querySelector(`[data-message-id="${messageId}"]`) ||
        (cmidAttr && container.querySelector(`[data-client-msg-id="${cmidAttr}"]`))
    ) {
        // Upgrade optimistic UUID → server id if needed
        if (cmidAttr) {
            const el = container.querySelector(`[data-client-msg-id="${cmidAttr}"]`);
            if (el && messageId != null) el.setAttribute('data-message-id', String(messageId));
        }
        messagesMap[messageId] = msg;
        return;
    }

    const mlsG = msg.mls_group_id || selectedMlsGroupId;
    let displayText = "[Расшифровка...]";
    try {
        // Прогрев history-key перед decrypt — иначе первый live-пакет может упасть
        if (mlsG && msg.history_payload) {
            try { await getHistoryKey(mlsG, { retries: 2, retryDelayMs: 150 }); } catch (_) {}
        }
        displayText = await decryptMlsMessage(msg, mlsG);
        // Retry once if placeholder and history exists
        if (displayText && String(displayText).startsWith('[') && msg.history_payload && mlsG) {
            try {
                await getHistoryKey(mlsG, { retries: 4, retryDelayMs: 200 });
                if (messageId != null) delete mlsPlaintextCache[messageId];
                displayText = await decryptMlsMessage(msg, mlsG);
            } catch (_) {}
        }
    } catch (e) {}

    messagesMap[messageId] = msg;
    if (msg.is_deleted || isLocallyHidden(messageId)) {
        displayText = null; // handled below
    }
    // Локальный optimistic: уже знаем plaintext, не ждём decrypt
    if (msg.plainText_local) {
        displayText = msg.plainText_local;
        mlsPlaintextCache[messageId] = msg.plainText_local;
    }
    let content = { t: 'text', text: '' };
    let bodyHtml;
    if (msg.is_deleted || isLocallyHidden(messageId) || displayText === null) {
        // Telegram-style: no tombstone — skip bubble entirely
        return;
    } else {
        content = parseMessageContent(displayText);
        if (!hasRenderableBody(content)) return;
        bodyHtml = (displayText === "[Расшифровка...]" || displayText === "[Не удалось расшифровать]")
            ? `<div class="message-text">${escHtml(displayText)}</div>`
            : buildMessageBodyHtml(content, messageId);
    }
    const editedMark = (!msg.is_deleted && msg.edited_at) ? '<span class="text-[10px] text-slate-500 ml-1">изм.</span>' : '';
    const senderLabel = groupSenderLabelHtml(msg.from_user || msg.from_user_id, isMine);

    const div = document.createElement('div');
    div.className = `flex ${isMine ? 'justify-end' : 'justify-start'} mb-4`;
    div.setAttribute('data-message-id', messageId);
    if (msg.client_msg_id) div.setAttribute('data-client-msg-id', msg.client_msg_id);

    const bubble = document.createElement('div');
    bubble.className = `${isMine ? 'bubble-me' : 'bubble-other'}${content && content.media ? ' bubble-media' : ''}`;

    // Sender label (group only) — уже escHtml() внутри groupSenderLabelHtml
    if (senderLabel) {
        const el = _htmlToElement(senderLabel);
        if (el) bubble.appendChild(el);
    }

    // Тело сообщения (текст + медиа) — уже escHtml() внутри buildMessageBodyHtml
    const bodyEl = _htmlToElement(bodyHtml);
    if (bodyEl) bubble.appendChild(bodyEl);

    // Время + пометка редактирования + статус — только DOM
    const timeDiv = document.createElement('div');
    timeDiv.className = 'bubble-time';
    timeDiv.textContent = date;
    if (typeof editedMark !== 'undefined' && editedMark) {
        const em = document.createElement('span');
        em.className = 'text-[10px] text-slate-500 ml-1';
        em.textContent = 'изм.';
        timeDiv.appendChild(em);
    }
    const statusEl = buildStatusEl(msg.status || 'sent', msg.chat_id || selectedChatId);
    if (statusEl) timeDiv.appendChild(statusEl);
    const expiryEl = buildExpiryEl(msg.expires_at);
    if (expiryEl) timeDiv.appendChild(expiryEl);

    bubble.appendChild(timeDiv);
    div.appendChild(bubble);
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
    // Read receipt = просто факт отрисовки чужого сообщения
    sendReadOnRender(msg);
    await hydrateMediaIn(div, { [String(messageId)]: content });
}

    // ==================== MODALS ====================
    let _ncTimer = null;
    let _ncResolvedUser = null; // {id, username, full_name, ...} после успешного поиска
    let _ncMode = 'private'; // private | group
    let _ncGroupMembers = []; // [{id, username, full_name}]

    function setNewChatMode(mode) {
      if (mode === 'group') _ncMode = 'group';
      else if (mode === 'channel') _ncMode = 'channel';
      else _ncMode = 'private';
      const tabP = document.getElementById('ncTabPrivate');
      const tabG = document.getElementById('ncTabGroup');
      const tabC = document.getElementById('ncTabChannel');
      const nameWrap = document.getElementById('ncGroupNameWrap');
      const membersEl = document.getElementById('ncGroupMembers');
      const chFields = document.getElementById('ncChannelFields');
      const userInput = document.getElementById('newParticipantUsername');
      const userWrap = userInput ? userInput.closest('.relative') || userInput.parentElement : null;
      const active = 'flex-1 py-2.5 rounded-xl text-sm font-semibold bg-gradient-to-r from-blue-600 to-indigo-600 text-white';
      const idle = 'flex-1 py-2.5 rounded-xl text-sm font-medium text-slate-400 hover:text-slate-200';
      if (tabP) tabP.className = _ncMode === 'private' ? active : idle;
      if (tabG) tabG.className = _ncMode === 'group' ? active : idle;
      if (tabC) tabC.className = _ncMode === 'channel' ? active : idle;
      if (nameWrap) nameWrap.classList.toggle('hidden', _ncMode !== 'group');
      if (membersEl) membersEl.classList.toggle('hidden', _ncMode !== 'group');
      if (chFields) chFields.classList.toggle('hidden', _ncMode !== 'channel');
      const hideUser = _ncMode === 'channel';
      if (userWrap) userWrap.classList.toggle('hidden', hideUser);
      const hint = document.getElementById('newChatHint');
      if (hint && hideUser) {
        hint.textContent = 'Канал создаётся закрытым. Подписчиков приглашайте ссылкой.';
        hint.className = 'text-xs text-slate-500 mb-6 min-h-[1rem]';
      }
      _ncResolvedUser = null;
      const result = document.getElementById('newChatResult');
      if (result) { result.classList.add('hidden'); result.textContent = ''; }
      _updateNcCreateBtn();
      renderNcGroupChips();
    }

    function renderNcGroupChips() {
      const box = document.getElementById('ncGroupMembers');
      if (!box) return;
      box.textContent = '';
      if (!_ncGroupMembers.length) {
        const span = document.createElement('span');
        span.className = 'text-xs text-slate-500';
        span.textContent = 'Добавьте участников поиском';
        box.appendChild(span);
        return;
      }
      for (const u of _ncGroupMembers) {
        const chip = document.createElement('span');
        chip.className = 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[#1e2937] border border-slate-700 text-xs';
        chip.appendChild(document.createTextNode('@' + (u.username || '') + ' '));
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'text-slate-400 hover:text-red-400';
        btn.dataset.act = 'removeNcGroupMember';
        btn.dataset.arg = String(u.id);
        btn.dataset.evt = 'click';
        btn.textContent = '×';
        chip.appendChild(btn);
        box.appendChild(chip);
      }
    }

    function removeNcGroupMember(id) {
      _ncGroupMembers = _ncGroupMembers.filter(u => Number(u.id) !== Number(id));
      renderNcGroupChips();
      _updateNcCreateBtn();
    }

    function addResolvedToGroup() {
      if (!_ncResolvedUser) return;
      const id = Number(_ncResolvedUser.id);
      if (id === Number(currentUserId)) return;
      if (_ncGroupMembers.some(u => Number(u.id) === id)) return;
      if (_ncGroupMembers.length >= 49) {
        alert('Максимум 49 участников (+ вы)');
        return;
      }
      _ncGroupMembers.push({
        id: _ncResolvedUser.id,
        username: _ncResolvedUser.username,
        full_name: _ncResolvedUser.full_name,
      });
      _ncResolvedUser = null;
      const input = document.getElementById('newParticipantUsername');
      if (input) input.value = '';
      const result = document.getElementById('newChatResult');
      if (result) { result.classList.add('hidden'); result.textContent = ''; }
      renderNcGroupChips();
      _updateNcCreateBtn();
    }

    function _updateNcCreateBtn() {
      const btn = document.getElementById('newChatCreateBtn');
      if (!btn) return;
      let ok = false;
      if (_ncMode === 'private') ok = !!_ncResolvedUser;
      else if (_ncMode === 'channel') ok = !!(document.getElementById('newChannelName')?.value || '').trim();
      else ok = _ncGroupMembers.length >= 1;
      btn.disabled = !ok;
      btn.classList.toggle('opacity-40', !ok);
      btn.classList.toggle('cursor-not-allowed', !ok);
      btn.textContent = 'Создать';
    }

    function showNewChatModal() {
      if (!requireCryptoReady('Создание чата')) return;
      const input = document.getElementById('newParticipantUsername');
      const hint = document.getElementById('newChatHint');
      const result = document.getElementById('newChatResult');
      const spinner = document.getElementById('newChatSpinner');
      const btn = document.getElementById('newChatCreateBtn');
      const gname = document.getElementById('newGroupName');
      _ncResolvedUser = null;
      _ncGroupMembers = [];
      if (input) input.value = '';
      if (gname) gname.value = '';
      if (hint) {
        hint.textContent = 'Начните вводить, чтобы найти пользователя';
        hint.className = 'text-xs text-slate-500 mb-6 min-h-[1rem]';
        hint.classList.remove('hidden');
      }
      if (result) { result.classList.add('hidden'); result.textContent = ''; }
      if (spinner) spinner.classList.add('hidden');
      setNewChatMode('private');
      document.getElementById('newChatModal').classList.remove('hidden');
      if (input) {
        // Enter = «добавить в группу» / «создать личный чат». Раньше это был
        // второй data-act на input, но дубли атрибутов HTML игнорируются.
        input.onkeydown = (e) => {
          if (e.key !== 'Enter') return;
          e.preventDefault();
          if (_ncMode === 'group') addResolvedToGroup();
          else if (_ncMode === 'private') createNewChat();
        };
        setTimeout(() => input.focus(), 50);
      }
    }

    function hideNewChatModal() {
      document.getElementById('newChatModal').classList.add('hidden');
    }

    function onNewChatUsernameInput(val) {
      clearTimeout(_ncTimer);
      const hint = document.getElementById('newChatHint');
      const result = document.getElementById('newChatResult');
      const spinner = document.getElementById('newChatSpinner');
      _ncResolvedUser = null;
      if (_ncMode === 'private') _updateNcCreateBtn();
      const username = (val || '').replace(/^@/, '').trim();
      if (!username) {
        if (hint) {
          hint.textContent = 'Начните вводить, чтобы найти пользователя';
          hint.className = 'text-xs text-slate-500 mb-6 min-h-[1rem]';
        }
        if (result) { result.classList.add('hidden'); result.textContent = ''; }
        if (spinner) spinner.classList.add('hidden');
        return;
      }
      if (spinner) spinner.classList.remove('hidden');
      _ncTimer = setTimeout(async () => {
        try {
          const res = await fetch(`/api/users/by-username/${encodeURIComponent(username)}`, {
            headers: { 'Authorization': `Bearer ${token}` }
          });
          if (spinner) spinner.classList.add('hidden');
          if (res.status === 404) {
            if (hint) {
              hint.classList.remove('hidden');
              hint.textContent = `Пользователь @${username} не найден`;
              hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
            }
            if (result) { result.classList.add('hidden'); result.textContent = ''; }
            return;
          }
          if (!res.ok) {
            if (hint) {
              hint.classList.remove('hidden');
              hint.textContent = 'Не удалось выполнить поиск';
              hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
            }
            return;
          }
          const user = await res.json();
          if (Number(user.id) === Number(currentUserId)) {
            if (hint) {
              hint.classList.remove('hidden');
              hint.textContent = 'Нельзя добавить себя';
              hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
            }
            return;
          }
          _ncResolvedUser = user;
          const letter = (user.full_name || user.username || '?')[0].toUpperCase();
          if (result) {
            result.classList.remove('hidden');
            result.textContent = '';
            const card = document.createElement('div');
            card.className = 'flex items-center gap-3 bg-[#1e2937] rounded-2xl p-3 border border-slate-700';

            const av = document.createElement('div');
            av.className = 'w-11 h-11 rounded-2xl bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center font-semibold shrink-0';
            av.textContent = letter;
            card.appendChild(av);

            const info = document.createElement('div');
            info.className = 'min-w-0';
            const nameP = document.createElement('p');
            nameP.className = 'font-medium text-sm truncate';
            nameP.textContent = user.full_name || user.username;
            const userP = document.createElement('p');
            userP.className = 'text-slate-500 font-mono-id text-xs';
            userP.textContent = '@' + user.username;
            info.appendChild(nameP);
            info.appendChild(userP);
            card.appendChild(info);

            const actionWrap = document.createElement('div');
            actionWrap.className = 'ml-auto shrink-0';
            if (_ncMode === 'group') {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.dataset.act = 'addResolvedToGroup';
                btn.dataset.evt = 'click';
                btn.className = 'px-3 py-1.5 rounded-xl bg-blue-600/20 text-blue-300 text-xs font-semibold';
                btn.textContent = 'Добавить';
                actionWrap.appendChild(btn);
            } else {
                const i = document.createElement('i');
                i.dataset.lucide = 'check-circle-2';
                i.className = 'w-5 h-5 ml-auto shrink-0 text-emerald-400';
                actionWrap.appendChild(i);
            }
            card.appendChild(actionWrap);

            result.appendChild(card);
            if (window.lucide) lucide.createIcons();
          }
          if (hint) {
            hint.textContent = _ncMode === 'group' ? 'Нажмите «Добавить» или Enter' : 'Можно создать чат';
            hint.className = 'text-xs text-emerald-400/80 mb-6 min-h-[1rem]';
          }
          _updateNcCreateBtn();
        } catch (e) {
          if (spinner) spinner.classList.add('hidden');
          console.error(e);
        }
      }, 320);
    }

    async function createNewChat() {
        if (!requireCryptoReady('Создание чата')) return;
        const btn = document.getElementById('newChatCreateBtn');
        const hint = document.getElementById('newChatHint');

        if (_ncMode === 'channel') {
          const cname = (document.getElementById('newChannelName')?.value || '').trim();
          const cdesc = (document.getElementById('newChannelDesc')?.value || '').trim();
          if (!cname) {
            if (hint) { hint.textContent = 'Укажите название канала'; hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]'; }
            return;
          }
          if (btn) { btn.disabled = true; btn.textContent = 'Создаём…'; }
          try {
            const res = await fetch('/api/channels/', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
              body: JSON.stringify({ name: cname, description: cdesc || null })
            });
            if (!res.ok) {
              const err = await res.json().catch(() => ({}));
              if (hint) { hint.textContent = err.detail || 'Ошибка создания канала'; hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]'; }
              return;
            }
            const newChat = await res.json();
            console.log('✅ Канал создан:', newChat);
            try { await generateAndStoreChannelKey(newChat.id); } catch (e) { console.warn(e); }
            hideNewChatModal();
            await loadMyChats();
            setTimeout(async () => { await selectChat(newChat.id); }, 400);
          } catch (e) {
            console.error(e);
            if (hint) { hint.textContent = 'Ошибка создания канала'; hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]'; }
          } finally { _updateNcCreateBtn(); }
          return;
        }

        if (_ncMode === 'group') {
          if (!_ncGroupMembers.length) {
            if (hint) {
              hint.textContent = 'Добавьте хотя бы одного участника';
              hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
            }
            return;
          }
          const gname = (document.getElementById('newGroupName')?.value || '').trim();
          const participant_ids = _ncGroupMembers.map(u => Number(u.id));
          if (btn) { btn.disabled = true; btn.textContent = 'Создаём…'; }
          try {
            const res = await fetch('/api/chats/', {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${token}`
              },
              body: JSON.stringify({ participant_ids, name: gname || null })
            });
            if (!res.ok) {
              const err = await res.json().catch(() => ({}));
              if (hint) {
                hint.textContent = err.detail || 'Ошибка создания группы';
                hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
              }
              return;
            }
            const newChat = await res.json();
            console.log('✅ Группа создана:', newChat);
            hideNewChatModal();
            await loadMyChats();
            setTimeout(async () => { await selectChat(newChat.id); }, 500);
          } catch (e) {
            console.error(e);
            if (hint) {
              hint.textContent = 'Ошибка создания группы';
              hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
            }
          } finally {
            _updateNcCreateBtn();
          }
          return;
        }

        if (!_ncResolvedUser) {
          if (hint) {
            hint.classList.remove('hidden');
            hint.textContent = 'Сначала найдите пользователя по username';
            hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
          }
          return;
        }
        const user = _ncResolvedUser;

        // Если приватный чат уже есть — открываем
        const existing = (typeof chats !== 'undefined' ? chats : []).find(c =>
          c.chat_type === 'private'
          && Array.isArray(c.participants)
          && c.participants.map(Number).includes(Number(user.id))
          && c.participants.map(Number).includes(Number(currentUserId))
        );
        if (existing) {
          hideNewChatModal();
          await selectChat(existing.id);
          return;
        }

        if (btn) { btn.disabled = true; btn.textContent = 'Создаём…'; }
        try {
            const res = await fetch('/api/chats/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': `Bearer ${token}`
                },
                body: JSON.stringify({ participant_ids: [user.id] })
            });

            if (!res.ok) {
              const err = await res.json().catch(() => ({}));
              if (hint) {
                hint.classList.remove('hidden');
                hint.textContent = err.detail || 'Ошибка создания чата';
                hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
              }
              return;
            }

            const newChat = await res.json();
            console.log("✅ Чат создан:", newChat);
            hideNewChatModal();
            await loadMyChats();
            setTimeout(async () => { await selectChat(newChat.id); }, 500);
        } catch (e) {
            console.error(e);
            if (hint) {
              hint.classList.remove('hidden');
              hint.textContent = 'Ошибка создания чата';
              hint.className = 'text-xs text-red-400 mb-6 min-h-[1rem]';
            }
        } finally {
            _updateNcCreateBtn();
        }
    }

    // ---- Group info ----
    function hideGroupInfoModal() {
      const m = document.getElementById('groupInfoModal');
      if (m) m.classList.add('hidden');
      window._aethraGroupInfoChatId = null;
    }

    function getGroupInfoChatId() {
      return window._aethraGroupInfoChatId != null ? Number(window._aethraGroupInfoChatId) : Number(selectedChatId);
    }

    /** Показать статусное сообщение в списке участников группы без innerHTML. */
    function _setGroupInfoListStatus(list, text, cls) {
      if (!list) return;
      list.textContent = '';
      const p = document.createElement('p');
      p.className = `text-sm py-2 ${cls || 'text-slate-500'}`;
      p.textContent = text;
      list.appendChild(p);
    }

    async function openGroupInfoModal(chatId) {
      const chat = chats.find(c => Number(c.id) === Number(chatId));
      if (!chat || chat.chat_type !== 'group') return;
      window._aethraGroupInfoChatId = Number(chatId);
      const modal = document.getElementById('groupInfoModal');
      const title = document.getElementById('groupInfoTitle');
      const meta = document.getElementById('groupInfoMeta');
      const list = document.getElementById('groupInfoMembers');
      const adminBox = document.getElementById('groupInfoAdminActions');
      const renameInp = document.getElementById('groupRenameInput');
      const leaveBtn = document.getElementById('groupLeaveBtn');
      if (title) title.textContent = chat.name || `Группа #${chat.id}`;
      if (renameInp) renameInp.value = chat.name || '';
      if (meta) meta.textContent = 'Загрузка…';
      const isAdmin = (chat.my_role === 'admin') || (chat.creator_id != null && Number(chat.creator_id) === Number(currentUserId));
      if (adminBox) adminBox.classList.toggle('hidden', !isAdmin);
      if (leaveBtn) leaveBtn.classList.remove('hidden');
      const linkText = document.getElementById('groupInviteLinkText');
      const copyBtn = document.getElementById('groupInviteCopyBtn');
      if (linkText) { linkText.classList.add('hidden'); linkText.textContent = ''; }
      if (copyBtn) copyBtn.classList.add('hidden');
      window._lastGroupInviteUrl = null;
      _setGroupInfoListStatus(list, 'Загрузка участников…', 'text-slate-500');
      if (modal) modal.classList.remove('hidden');
      if (window.lucide) lucide.createIcons();
      try {
        const res = await fetch(`/api/chats/${chatId}/members`, {
          credentials: 'include',
          headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (!res.ok) {
          _setGroupInfoListStatus(list, 'Не удалось загрузить список', 'text-red-400');
          return;
        }
        const members = await res.json();
        for (const m of members) cacheUserBrief(m);
        if (list) {
            list.textContent = '';
            for (const m of members) {
                const isSelf = Number(m.id) === Number(currentUserId);
                const isMemAdmin = m.is_admin || m.role === 'admin';

                const item = document.createElement('div');
                item.className = 'flex items-center gap-3 py-2.5 border-b border-slate-800/80 last:border-0';

                // Аватар
                const av = (typeof safeAvatarUrl === 'function' && m.avatar_url) ? safeAvatarUrl(m.avatar_url) : null;
                if (av) {
                    const img = document.createElement('img');
                    img.src = av;
                    img.alt = '';
                    img.className = 'w-9 h-9 rounded-xl object-cover shrink-0';
                    item.appendChild(img);
                } else {
                    const div = document.createElement('div');
                    div.className = 'w-9 h-9 rounded-xl bg-gradient-to-br from-indigo-500 to-blue-600 flex items-center justify-center text-sm font-semibold shrink-0';
                    div.textContent = (m.full_name || m.username || '?')[0].toUpperCase();
                    item.appendChild(div);
                }

                // Информация
                const info = document.createElement('div');
                info.className = 'min-w-0 flex-1';
                const nameP = document.createElement('p');
                nameP.className = 'text-sm font-medium truncate';
                nameP.textContent = m.full_name || m.username;
                const userP = document.createElement('p');
                userP.className = 'text-xs text-slate-500 font-mono';
                userP.textContent = '@' + m.username;
                info.appendChild(nameP);
                info.appendChild(userP);
                item.appendChild(info);

                // Действия (бейджи + кнопки ролей/кика)
                const actions = document.createElement('div');
                actions.className = 'flex flex-col items-end gap-1 shrink-0';

                const badges = document.createElement('div');
                badges.className = 'flex gap-1';
                if (isSelf) {
                    const b = document.createElement('span');
                    b.className = 'text-[10px] px-2 py-0.5 rounded-full bg-blue-500/15 text-blue-300';
                    b.textContent = 'вы';
                    badges.appendChild(b);
                }
                if (isMemAdmin) {
                    const b = document.createElement('span');
                    b.className = 'text-[10px] px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300';
                    b.textContent = 'админ';
                    badges.appendChild(b);
                }
                actions.appendChild(badges);

                const btns = document.createElement('div');
                btns.className = 'flex gap-1';
                if (isAdmin && !isSelf) {
                    if (isMemAdmin) {
                        const btn = document.createElement('button');
                        btn.type = 'button';
                        btn.dataset.act = 'setGroupMemberRole';
                        btn.dataset.arg = String(m.id);
                        btn.dataset.arg2 = 'member';
                        btn.dataset.evt = 'click';
                        btn.className = 'text-[11px] px-2 py-1 rounded-lg bg-slate-700/50 text-slate-300 hover:bg-slate-700';
                        btn.textContent = 'Снять админ';
                        btns.appendChild(btn);
                    } else {
                        const btn = document.createElement('button');
                        btn.type = 'button';
                        btn.dataset.act = 'setGroupMemberRole';
                        btn.dataset.arg = String(m.id);
                        btn.dataset.arg2 = 'admin';
                        btn.dataset.evt = 'click';
                        btn.className = 'text-[11px] px-2 py-1 rounded-lg bg-amber-500/10 text-amber-300 hover:bg-amber-500/20';
                        btn.textContent = 'Админ';
                        btns.appendChild(btn);
                    }
                }
                if (isAdmin && !isSelf) {
                    const btn = document.createElement('button');
                    btn.type = 'button';
                    btn.dataset.act = 'kickGroupMember';
                    btn.dataset.arg = String(m.id);
                    btn.dataset.evt = 'click';
                    btn.className = 'text-[11px] px-2 py-1 rounded-lg bg-red-500/10 text-red-400 hover:bg-red-500/20';
                    btn.textContent = 'Искл.';
                    btns.appendChild(btn);
                }
                actions.appendChild(btns);
                item.appendChild(actions);

                list.appendChild(item);
            }
        }
        const n = members.length;
        const word = n === 1 ? 'участник' : (n > 1 && n < 5 ? 'участника' : 'участников');
        if (meta) meta.textContent = `${n} / 50 ${word}`;
        // Лимит 50: не даём начать добавление, сервер всё равно откажет.
        const atLimit = n >= 50;
        for (const elId of ['groupInviteUsername', 'groupInviteBtn', 'groupInviteCreateLinkBtn']) {
            const el = document.getElementById(elId);
            if (!el) continue;
            el.disabled = atLimit;
            el.classList.toggle('opacity-40', atLimit);
            el.classList.toggle('cursor-not-allowed', atLimit);
        }
        const invInput = document.getElementById('groupInviteUsername');
        if (invInput) invInput.placeholder = atLimit ? 'Лимит 50 участников' : 'username';
        if (window.lucide) lucide.createIcons();
      } catch (e) {
        console.error(e);
        _setGroupInfoListStatus(list, 'Ошибка сети', 'text-red-400');
      }
    }
    window.openGroupInfoModal = openGroupInfoModal;
    window.hideGroupInfoModal = hideGroupInfoModal;

    /** Normalize FastAPI `detail` (string | {msg}[] | object) for alerts. */
    function _apiDetail(err, fallback) {
      const d = err && err.detail;
      if (typeof d === 'string' && d) return d;
      if (Array.isArray(d) && d.length) {
        return d.map((x) => (typeof x === 'string' ? x : (x.msg || JSON.stringify(x)))).join('; ');
      }
      if (d && typeof d === 'object' && d.msg) return String(d.msg);
      return fallback || 'Ошибка запроса';
    }

    async function renameCurrentGroup() {
      const gid = getGroupInfoChatId();
      if (!gid || !getToken()) return;
      const name = (document.getElementById('groupRenameInput')?.value || '').trim();
      if (!name) {
        alert('Введите название группы');
        return;
      }
      try {
        const res = await fetch(`/api/chats/${gid}`, {
          method: 'PATCH',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ name }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(_apiDetail(err, 'Не удалось переименовать'));
          return;
        }
        const updated = await res.json();
        const c = chats.find(x => Number(x.id) === Number(gid));
        if (c) c.name = updated.name;
        const title = document.getElementById('groupInfoTitle');
        if (title) title.textContent = updated.name;
        if (Number(selectedChatId) === Number(gid)) {
          const hn = document.getElementById('chatName');
          if (hn) hn.textContent = updated.name;
        }
        await loadMyChats();
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }
    window.renameCurrentGroup = renameCurrentGroup;

    async function inviteToCurrentGroup() {
      const gid = getGroupInfoChatId();
      if (!gid || !getToken()) return;
      const chatNow = (chats || []).find(x => Number(x.id) === Number(gid));
      if (chatNow && Array.isArray(chatNow.participants) && chatNow.participants.length >= 50) {
        alert('В группе максимум 50 участников');
        return;
      }
      const raw = (document.getElementById('groupInviteUsername')?.value || '').replace(/^@/, '').trim();
      if (!raw) {
        alert('Укажите username');
        return;
      }
      try {
        const find = await fetch(`/api/users/by-username/${encodeURIComponent(raw)}`, {
          credentials: 'include',
          headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (!find.ok) {
          alert(find.status === 404 ? 'Пользователь не найден' : 'Ошибка поиска');
          return;
        }
        const user = await find.json();
        if (Number(user.id) === Number(currentUserId)) {
          alert('Нельзя добавить себя');
          return;
        }
        const res = await fetch(`/api/chats/${gid}/members`, {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ participant_ids: [user.id] }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(_apiDetail(err, 'Не удалось добавить'));
          return;
        }
        const updated = await res.json();
        const c = chats.find(x => Number(x.id) === Number(gid));
        if (c) {
          c.participants = updated.participants;
          if (updated.my_role) c.my_role = updated.my_role;
        }
        const inv = document.getElementById('groupInviteUsername');
        if (inv) inv.value = '';
        // MLS Welcome under the group being edited (not whatever chat is selected)
        let mlsOk = false;
        try {
          if (updated.mls_group_id && typeof addParticipantToMlsGroup === 'function') {
            mlsOk = await addParticipantToMlsGroup(updated.mls_group_id, gid, user.id);
          }
        } catch (e) {
          console.warn('MLS add after invite:', e);
        }
        if (!mlsOk && updated.mls_group_id) {
          console.warn('MLS Welcome не отправлен — участник в ACL, crypto догонит по request_welcome');
        }
        await openGroupInfoModal(gid);
        await loadMyChats();
        if (Number(selectedChatId) === Number(gid) && c) setGroupStatusHeader(c);
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }
    window.inviteToCurrentGroup = inviteToCurrentGroup;

    // ==================== PROFILE ====================
    let currentUserProfile = null;
    let isViewingOtherProfile = false;

    function setProfileModalMode(own) {
      const edit = document.getElementById('profileEditFields');
      const view = document.getElementById('profileViewFields');
      const saveBtn = document.getElementById('saveProfileBtn');
      const cam = document.getElementById('avatarEditOverlay');
      if (edit) edit.classList.toggle('hidden', !own);
      if (view) view.classList.toggle('hidden', own);
      if (saveBtn) saveBtn.classList.toggle('hidden', !own);
      if (cam) cam.classList.toggle('hidden', !own);
    }

    function fillProfileViewOnly(user) {
      const bio = (user && user.bio) ? String(user.bio).trim() : '';
      const bioEl = document.getElementById('profileViewBio');
      const wrap = document.getElementById('profileViewBioWrap');
      const empty = document.getElementById('profileViewEmpty');
      if (bioEl) bioEl.textContent = bio;
      if (wrap) wrap.classList.toggle('hidden', !bio);
      if (empty) empty.classList.toggle('hidden', !!bio);
    }
      
    async function loadUserProfile() {
      if (!token) return;
      try {
        const res = await fetch('/api/users/me', {
          headers: { 'Authorization': `Bearer ${token}` }
        });
        if (res.ok) currentUserProfile = await res.json();
      } catch(e) {}
    }
    
    // === Свой профиль ===
    function onProfileAvatarClick() {
      if (isViewingOtherProfile) return;
      const inp = document.getElementById('avatarInput');
      if (inp) inp.click();
    }

    function showMyProfile() {
      isViewingOtherProfile = false;
      _profileViewUserId = currentUserId;
      const blockWrap = document.getElementById('profileBlockActions');
      if (blockWrap) blockWrap.classList.add('hidden');
      const lsEl = document.getElementById('profileLastSeen');
      if (lsEl) lsEl.classList.add('hidden');
      const _pav = document.getElementById('profileAvatar');
      if (_pav) { _pav.style.cursor = 'pointer'; _pav.classList.add('cursor-pointer'); }
      const modal = document.getElementById('profileModal');
      modal.classList.remove('hidden');
    
      if (currentUserProfile) {
        // Основная информация
        document.getElementById('profileFullName').textContent = currentUserProfile.full_name || `User ${currentUserId}`;
        document.getElementById('profileUsername').textContent = `@${currentUserProfile.username || 'user'}`;
      
        // Поля редактирования
        document.getElementById('editFullName').value = currentUserProfile.full_name || '';
        document.getElementById('editBio').value = currentUserProfile.bio || '';
      
        // Verified badge
        document.getElementById('verifiedBadge').classList.toggle('hidden', !currentUserProfile.is_verified);
      
        // === АВАТАРКА ===
        const avatarImg = document.getElementById('profileAvatar');
        const safeMe = safeAvatarUrl(currentUserProfile.avatar_url);
        avatarImg.src = safeMe || _localAvatarDataUrl(currentUserProfile.username || 'GX');
      
        document.getElementById('editFullName').disabled = false;
        document.getElementById('editBio').disabled = false;
        setProfileModalMode(true);
      }
    }
    
        function getChatPeerId(chat) {
        if (!chat) return null;
        // Группы: peer_id нет — не подставляем «первого другого» как 1:1
        if (chat.chat_type === 'group') return null;
        if (chat.peer_id != null) return Number(chat.peer_id);
        if (Array.isArray(chat.participants)) {
            const other = chat.participants.map(Number).find((id) => id !== Number(currentUserId));
            return other != null ? other : null;
        }
        return null;
    }

    
    const _userNameCache = {}; // id -> {username, full_name}

    function displayNameForUserId(uid) {
      const u = _userNameCache[Number(uid)];
      if (!u) return `User ${uid}`;
      return u.full_name || u.username || `User ${uid}`;
    }

    function cacheUserBrief(u) {
      if (!u || u.id == null) return;
      _userNameCache[Number(u.id)] = {
        username: u.username,
        full_name: u.full_name,
      };
    }

    async function ensureGroupMemberNames(chatId) {
      if (!token || !chatId) return;
      try {
        const res = await fetch(`/api/chats/${chatId}/members`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) return;
        const members = await res.json();
        for (const m of members) cacheUserBrief(m);
      } catch (_) {}
    }

    function groupSenderLabelHtml(fromId, isMine) {
      const chat = chats.find(c => Number(c.id) === Number(selectedChatId));
      if (!chat || chat.chat_type !== 'group' || isMine) return '';
      const name = escHtml(displayNameForUserId(fromId));
      return `<div class="text-[11px] font-semibold text-violet-300/90 mb-0.5 px-0.5">${name}</div>`;
    }

function setGroupStatusHeader(chat) {
        const n = (chat && Array.isArray(chat.participants)) ? chat.participants.length : 0;
        const el = document.getElementById('chatStatus');
        const text = document.getElementById('chatStatusText');
        const dot = document.getElementById('chatStatusDot');
        const typing = document.getElementById('typingHeader');
        if (typing && !typing.classList.contains('hidden')) return;
        if (el) {
            el.classList.remove('hidden');
            el.className = 'text-slate-500 flex items-center gap-1';
        }
        if (text) text.textContent = n ? `${n} участников` : 'группа';
        if (dot) dot.className = 'w-2 h-2 bg-violet-400 rounded-full';
    }


    

    async function setGroupMemberRole(userId, role) {
      const gid = getGroupInfoChatId();
      if (!gid || !getToken() || userId == null) return;
      const r = role || 'member';
      try {
        const res = await fetch(`/api/chats/${gid}/members/${userId}/role`, {
          method: 'PATCH',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ role: r }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(_apiDetail(err, 'Не удалось изменить роль'));
          return;
        }
        await openGroupInfoModal(getGroupInfoChatId());
        await loadMyChats();
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }
    window.setGroupMemberRole = setGroupMemberRole;

    async function createGroupInviteLink() {
      const gid = getGroupInfoChatId();
      if (!gid || !getToken()) return;
      try {
        const res = await fetch(`/api/chats/${gid}/invites`, {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ expires_in_hours: 168, max_uses: 50 }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(_apiDetail(err, 'Не удалось создать ссылку'));
          return;
        }
        const data = await res.json();
        const url = (window.location.origin || '') + (data.invite_url || `/?invite=${data.token}`);
        window._lastGroupInviteUrl = url;
        const el = document.getElementById('groupInviteLinkText');
        const btn = document.getElementById('groupInviteCopyBtn');
        if (el) { el.textContent = url; el.classList.remove('hidden'); }
        if (btn) btn.classList.remove('hidden');
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }
    window.createGroupInviteLink = createGroupInviteLink;

    async function copyGroupInviteLink() {
      const url = window._lastGroupInviteUrl;
      if (!url) return;
      try {
        await navigator.clipboard.writeText(url);
        alert('Ссылка скопирована');
      } catch (_) {
        prompt('Скопируйте ссылку:', url);
      }
    }
    window.copyGroupInviteLink = copyGroupInviteLink;

    async function tryJoinInviteFromUrl() {
      if (!token) return;
      const params = new URLSearchParams(window.location.search || '');
      const inv = params.get('invite');
      if (!inv) return;
      console.log('🔗 invite token from URL:', inv.slice(0, 12) + '…');

      const stripInvite = () => {
        try {
          const u = new URL(window.location.href);
          u.searchParams.delete('invite');
          window.history.replaceState({}, '', u.pathname + u.search + u.hash);
        } catch (_) {}
      };

      try {
        // Preview: try channel first (channel invites live in same table but join differs)
        let info = null;
        let isChannel = false;
        try {
          const chPrev = await fetch(`/api/channels/invites/preview/${encodeURIComponent(inv)}`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (chPrev.ok) {
            const j = await chPrev.json();
            if (j && j.valid && j.chat_id) {
              info = j;
              isChannel = (j.chat_type === 'channel') || true;
            } else if (j && j.detail && j.chat_id === 0) {
              // not a channel invite
            }
          }
        } catch (_) {}

        if (!info) {
          const prev = await fetch(`/api/chats/invites/preview/${encodeURIComponent(inv)}`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          if (!prev.ok) {
            alert('Ссылка-приглашение не найдена или недоступна');
            stripInvite();
            return;
          }
          info = await prev.json();
          isChannel = info.chat_type === 'channel';
        }

        if (!info.valid) {
          alert(info.detail || 'Ссылка-приглашение недействительна');
          stripInvite();
          return;
        }

        const label = isChannel ? 'канал' : 'группу';
        const countLabel = isChannel
          ? `${info.member_count} подп.`
          : `${info.member_count} уч.`;
        if (!confirm(`Вступить в ${label} «${info.chat_name}» (${countLabel})?`)) {
          return;
        }

        let res;
        if (isChannel) {
          res = await fetch(`/api/channels/invites/join/${encodeURIComponent(inv)}`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${token}` },
          });
        } else {
          res = await fetch(`/api/chats/invites/join/${encodeURIComponent(inv)}`, {
            method: 'POST',
            headers: { Authorization: `Bearer ${token}` },
          });
          if (res.status === 404 || res.status === 400) {
            res = await fetch(`/api/channels/invites/join/${encodeURIComponent(inv)}`, {
              method: 'POST',
              headers: { Authorization: `Bearer ${token}` },
            });
          }
        }

        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(err.detail || 'Не удалось вступить');
          return;
        }
        const chat = await res.json();
        console.log('🔗 joined via invite:', chat.id, chat.chat_type);
        stripInvite();
        await loadMyChats();
        if (chat && chat.id && typeof selectChat === 'function') {
          await selectChat(chat.id);
        }
      } catch (e) {
        console.error('tryJoinInviteFromUrl', e);
        alert('Ошибка при обработке приглашения');
      }
    }
    window.tryJoinInviteFromUrl = tryJoinInviteFromUrl;

    async function leaveCurrentGroup() {
      const gid = getGroupInfoChatId();
      if (!gid || !getToken()) return;
      if (!confirm('Выйти из этой группы?')) return;
      try {
        const chat = chats.find(x => Number(x.id) === Number(gid));
        const mlsGroupId = chat?.mls_group_id || selectedMlsGroupId;

        // MLS self-Remove (если карта leaf'ов полная) + relay before server ACL leave
        if (mlsGroupId && aethraMLS?.isLiveReady?.(mlsGroupId) && currentUserId != null) {
          try {
            await syncMlsLeafMap(mlsGroupId);
            const memberIds = Array.isArray(chat?.participants) ? chat.participants.map(Number) : [];
            if (!aethraMLS.canSafelyRemove?.(mlsGroupId, memberIds)) {
              console.warn('MLS self-Remove skipped (leaf map incomplete) — ACL-only leave');
            } else {
              const removed = aethraMLS.removeMember(mlsGroupId, currentUserId);
              if (removed?.commit) {
                await fetch('/api/messages/mls/relay', {
                  method: 'POST',
                  credentials: 'include',
                  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
                  body: JSON.stringify({
                    mls_group_id: mlsGroupId,
                    chat_id: gid,
                    payload: removed.commit,
                    message_type: 'commit',
                  }),
                });
                console.log('🔐 MLS self-Remove commit relayed on leave');
              }
            }
          } catch (e) {
            console.warn('MLS self-Remove on leave failed, continuing ACL leave:', e);
          }
          try { aethraMLS.dropGroup?.(mlsGroupId); } catch (_) {}
        }

        const res = await fetch(`/api/chats/${gid}/members/me`, {
          method: 'DELETE',
          credentials: 'include',
          headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (!res.ok && res.status !== 204) {
          const err = await res.json().catch(() => ({}));
          alert(err.detail || 'Не удалось выйти');
          return;
        }
        hideGroupInfoModal();
        selectedChatId = null;
        selectedMlsGroupId = null;
        await loadMyChats();
        const empty = document.getElementById('chatEmptyState');
        const panel = document.getElementById('chatActivePanel');
        if (empty) empty.classList.remove('hidden');
        if (panel) panel.classList.add('hidden');
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }


    // ==================== CHANNELS UI ====================
    let _channelInfoChatId = null;
    let _channelInviteUrl = null;
    function getChannelInfoChatId() { return _channelInfoChatId || selectedChatId; }
    function hideChannelInfoModal() {
      document.getElementById('channelInfoModal')?.classList.add('hidden');
      _channelInfoChatId = null;
    }
    async function openChannelInfoModal(chatId) {
      const cid = chatId || selectedChatId;
      if (!cid || !getToken()) return;
      _channelInfoChatId = Number(cid);
      const chat = (chats || []).find(c => Number(c.id) === Number(cid));
      const title = document.getElementById('channelInfoTitle');
      const descEl = document.getElementById('channelInfoDesc');
      const meta = document.getElementById('channelInfoMeta');
      const adminBox = document.getElementById('channelInfoAdminActions');
      const membersBox = document.getElementById('channelInfoMembers');
      if (title) title.textContent = chat?.name || 'Канал';
      if (descEl) {
        if (chat?.description) { descEl.textContent = chat.description; descEl.classList.remove('hidden'); }
        else { descEl.textContent = ''; descEl.classList.add('hidden'); }
      }
      const subCount = chat?.subscriber_count ?? (chat?.participants?.length || 0);
      if (meta) meta.textContent = `${subCount} подписчик(ов) · закрытый канал`;
      const isAdmin = chat?.my_role === 'admin' || (chat?.creator_id != null && Number(chat.creator_id) === Number(currentUserId));
      if (adminBox) adminBox.classList.toggle('hidden', !isAdmin);
      const renameIn = document.getElementById('channelRenameInput');
      if (renameIn) renameIn.value = chat?.name || '';
      const descIn = document.getElementById('channelDescInput');
      if (descIn) descIn.value = chat?.description || '';
      if (membersBox) {
        membersBox.textContent = '';
        const loading = document.createElement('p');
        loading.className = 'text-slate-500 text-xs';
        loading.textContent = 'Загрузка…';
        membersBox.appendChild(loading);
      }
      document.getElementById('channelInfoModal')?.classList.remove('hidden');
      // key version (admin)
      try {
        const kv = document.getElementById('channelKeyVersionText');
        if (kv && isAdmin) {
          const kr = await fetch(`/api/channels/${cid}/crypto_key`, { headers: { Authorization: `Bearer ${getToken()}` } });
          if (kr.ok) {
            const kd = await kr.json();
            kv.textContent = `Текущая версия ключа: ${kd.key_version}`;
          } else {
            kv.textContent = 'Ключ ещё не опубликован';
          }
        }
      } catch (_) {}
      try {
        const res = await fetch(`/api/channels/${cid}/members`, { headers: { Authorization: `Bearer ${getToken()}` }, credentials: 'include' });
        const list = res.ok ? await res.json() : [];
        if (membersBox) {
          const sorted = [...(list || [])].sort((a, b) => {
            if (a.role === 'admin' && b.role !== 'admin') return -1;
            if (b.role === 'admin' && a.role !== 'admin') return 1;
            return String(a.username || '').localeCompare(String(b.username || ''));
          });
          membersBox.textContent = '';

          const head = document.createElement('div');
          head.className = 'flex items-center justify-between mb-2';
          const headSpan = document.createElement('span');
          headSpan.className = 'text-xs font-semibold text-slate-400 uppercase tracking-wide';
          headSpan.textContent = `Подписчики · ${sorted.length}`;
          head.appendChild(headSpan);
          membersBox.appendChild(head);

          if (!sorted.length) {
            const empty = document.createElement('p');
            empty.className = 'text-slate-500 text-xs';
            empty.textContent = 'Пусто';
            membersBox.appendChild(empty);
          }

          for (const m of sorted) {
            const isSelf = Number(m.id) === Number(currentUserId);
            const isAdm = m.role === 'admin';

            const row = document.createElement('div');
            row.className = 'flex items-center gap-2.5 py-2 border-b border-slate-800/70';

            const av = document.createElement('div');
            av.className = 'w-8 h-8 rounded-xl bg-gradient-to-br from-amber-500/80 to-orange-600 flex items-center justify-center text-xs font-semibold shrink-0';
            av.textContent = (m.username || m.full_name || '?').charAt(0).toUpperCase();
            row.appendChild(av);

            const info = document.createElement('div');
            info.className = 'min-w-0 flex-1';
            const nameRow = document.createElement('div');
            nameRow.className = 'flex items-center gap-1.5 truncate';
            const nameSpan = document.createElement('span');
            nameSpan.className = 'font-medium text-slate-200 truncate';
            nameSpan.textContent = m.full_name || m.username || `User ${m.id}`;
            const badge = document.createElement('span');
            badge.className = isAdm
              ? 'text-[10px] px-1.5 py-0.5 rounded-md bg-amber-500/15 text-amber-300 font-medium'
              : 'text-[10px] px-1.5 py-0.5 rounded-md bg-slate-700/60 text-slate-400';
            badge.textContent = isAdm ? 'admin' : 'member';
            nameRow.appendChild(nameSpan);
            nameRow.appendChild(badge);
            const uname = document.createElement('div');
            uname.className = 'text-[11px] text-slate-500 truncate';
            uname.textContent = '@' + (m.username || '');
            info.appendChild(nameRow);
            info.appendChild(uname);
            row.appendChild(info);

            const actions = document.createElement('div');
            actions.className = 'flex items-center gap-1 shrink-0';
            if (isAdmin && !isSelf) {
              const mkBtn = (act, cls, text) => {
                const b = document.createElement('button');
                b.type = 'button';
                b.className = cls;
                b.dataset.act = act;
                b.dataset.arg = String(m.id);
                b.dataset.evt = 'click';
                b.textContent = text;
                return b;
              };
              if (isAdm) {
                actions.appendChild(mkBtn('demoteChannelMember', 'text-[11px] px-2 py-1 rounded-lg bg-slate-700/50 text-slate-300 hover:bg-slate-700', 'Снять админ'));
              } else {
                actions.appendChild(mkBtn('promoteChannelMember', 'text-[11px] px-2 py-1 rounded-lg bg-amber-500/10 text-amber-300 hover:bg-amber-500/20', 'Админ'));
              }
              actions.appendChild(mkBtn('kickChannelMember', 'text-[11px] px-2 py-1 rounded-lg bg-red-500/10 text-red-400 hover:bg-red-500/20', 'Искл.'));
            } else if (isSelf) {
              const you = document.createElement('span');
              you.className = 'text-[11px] text-slate-500';
              you.textContent = 'вы';
              actions.appendChild(you);
            }
            row.appendChild(actions);
            membersBox.appendChild(row);
          }
        }
      } catch (_) {
        if (membersBox) {
          membersBox.textContent = '';
          const err = document.createElement('p');
          err.className = 'text-red-400 text-xs';
          err.textContent = 'Ошибка';
          membersBox.appendChild(err);
        }
      }
    }
    async function renameCurrentChannel() {
      const cid = getChannelInfoChatId();
      const name = (document.getElementById('channelRenameInput')?.value || '').trim();
      if (!cid || !name) return;
      const res = await fetch(`/api/channels/${cid}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` }, body: JSON.stringify({ name }) });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      await loadMyChats(); await openChannelInfoModal(cid);
    }
    async function saveChannelDescription() {
      const cid = getChannelInfoChatId();
      const description = (document.getElementById('channelDescInput')?.value || '').trim();
      if (!cid) return;
      const res = await fetch(`/api/channels/${cid}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` }, body: JSON.stringify({ description }) });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      await loadMyChats(); await openChannelInfoModal(cid);
    }
    async function createChannelInviteLink() {
      const cid = getChannelInfoChatId();
      if (!cid) return;
      const res = await fetch(`/api/channels/${cid}/invites`, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` }, body: JSON.stringify({ expires_in_hours: 168 }) });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      const data = await res.json();
      _channelInviteUrl = (location.origin || '') + (data.invite_url || `/?invite=${data.token}`);
      const txt = document.getElementById('channelInviteLinkText');
      const copyBtn = document.getElementById('channelInviteCopyBtn');
      if (txt) { txt.textContent = _channelInviteUrl; txt.classList.remove('hidden'); }
      if (copyBtn) copyBtn.classList.remove('hidden');
    }
    async function copyChannelInviteLink() {
      if (!_channelInviteUrl) return;
      try { await navigator.clipboard.writeText(_channelInviteUrl); alert('Скопировано'); }
      catch (_) { prompt('Ссылка:', _channelInviteUrl); }
    }
    async function leaveCurrentChannel() {
      const cid = getChannelInfoChatId();
      if (!cid || !confirm('Отписаться от канала?')) return;
      const res = await fetch(`/api/channels/${cid}/leave`, { method: 'POST', headers: { Authorization: `Bearer ${getToken()}` } });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      try { localStorage.removeItem('aethra_channel_key_' + cid); } catch (_) {}
      hideChannelInfoModal(); selectedChatId = null; await loadMyChats();
      document.getElementById('chatEmptyState')?.classList.remove('hidden');
      document.getElementById('chatActivePanel')?.classList.add('hidden');
    }
    async function kickChannelMember(userId) {
      const cid = getChannelInfoChatId();
      if (!cid || !confirm('Исключить подписчика из канала?')) return;
      const res = await fetch(`/api/channels/${cid}/members/${userId}`, { method: 'DELETE', headers: { Authorization: `Bearer ${getToken()}` } });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      await openChannelInfoModal(cid); await loadMyChats();
    }
    async function promoteChannelMember(userId) {
      const cid = getChannelInfoChatId();
      if (!cid) return;
      if (!confirm('Назначить администратором канала?')) return;
      const res = await fetch(`/api/channels/${cid}/members/${userId}/role`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` }, body: JSON.stringify({ role: 'admin' }) });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      await openChannelInfoModal(cid);
    }
    async function demoteChannelMember(userId) {
      const cid = getChannelInfoChatId();
      if (!cid) return;
      if (!confirm('Снять права администратора?')) return;
      const res = await fetch(`/api/channels/${cid}/members/${userId}/role`, { method: 'PATCH', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` }, body: JSON.stringify({ role: 'member' }) });
      if (!res.ok) { alert((await res.json().catch(()=>({}))).detail || 'Ошибка'); return; }
      await openChannelInfoModal(cid);
    }
    async function rotateChannelKey() {
      const cid = getChannelInfoChatId();
      if (!cid || !getToken()) return;
      if (!confirm('Сменить ключ шифрования канала?\n\nНовые посты будут с новым ключом. Подписчики подтянут его автоматически.')) return;
      try {
        const raw = crypto.getRandomValues(new Uint8Array(32));
        const key = await crypto.subtle.importKey('raw', raw, { name: 'AES-GCM' }, true, ['encrypt', 'decrypt']);
        const key_b64 = btoa(String.fromCharCode(...raw));
        const res = await fetch(`/api/channels/${cid}/crypto_key/rotate`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ key_b64, key_version: 1 }),
        });
        if (!res.ok) {
          alert((await res.json().catch(() => ({}))).detail || 'Не удалось сменить ключ');
          return;
        }
        const data = await res.json();
        await saveChannelKeyToStorage(cid, key);
        const kid = channelCryptoKeyId(cid);
        _historyKeyCache[kid] = key;
        try { _channelDistributed.delete(String(cid)); } catch (_) {}
        const verEl = document.getElementById('channelKeyVersionText');
        if (verEl) verEl.textContent = `Текущая версия ключа: ${data.key_version}`;
        console.log('🔑 channel key rotated', cid, 'v' + data.key_version);
        alert('Ключ канала обновлён (v' + data.key_version + ')');
      } catch (e) {
        console.error(e);
        alert('Ошибка смены ключа');
      }
    }
    window.rotateChannelKey = rotateChannelKey;
    window.demoteChannelMember = demoteChannelMember;

function isChannelAdminUser(chat) {
      if (!chat || chat.chat_type !== 'channel') return false;
      return chat.my_role === 'admin' ||
        (chat.creator_id != null && Number(chat.creator_id) === Number(currentUserId));
    }

    function updateChannelComposeVisibility(chat) {
      const input = document.getElementById('messageInput');
      const composeRoot = document.getElementById('composerRoot') ||
        document.querySelector('#chatActivePanel .p-4.bg-\[\#17212b\]') ||
        (input && input.closest('.p-4'));
      const attachBtn = document.querySelector('[data-act="openAttachPicker"]');
      const voiceBtn = document.getElementById('voiceMicBtn');
      const sendBtn = document.querySelector('[data-act="sendMessage"][data-evt="click"]');

      const resetComposer = () => {
        if (input) {
          input.disabled = false;
          if (input.dataset.ph) input.placeholder = input.dataset.ph;
        }
        if (attachBtn) attachBtn.disabled = false;
        if (voiceBtn) voiceBtn.disabled = false;
        if (sendBtn) sendBtn.disabled = false;
        if (composeRoot) {
          composeRoot.classList.remove('composer-readonly');
          composeRoot.style.opacity = '';
          composeRoot.style.pointerEvents = '';
        }
      };

      if (!chat || chat.chat_type !== 'channel') {
        resetComposer();
        return;
      }
      const isAdmin = isChannelAdminUser(chat);
      if (!isAdmin) {
        if (input) {
          if (!input.dataset.ph) input.dataset.ph = input.placeholder || '';
          input.placeholder = 'Только администраторы могут публиковать';
          input.disabled = true;
          input.value = '';
        }
        if (attachBtn) attachBtn.disabled = true;
        if (voiceBtn) voiceBtn.disabled = true;
        if (sendBtn) sendBtn.disabled = true;
        if (composeRoot) {
          composeRoot.classList.add('composer-readonly');
          composeRoot.style.opacity = '0.55';
          composeRoot.style.pointerEvents = 'none';
        }
        // hide reply/edit bars while subscriber
        document.getElementById('replyBar')?.classList.add('hidden');
        document.getElementById('editBar')?.classList.add('hidden');
        try { if (typeof cancelReply === 'function') cancelReply(); } catch (_) {}
        try { if (typeof clearPendingAttachments === 'function') clearPendingAttachments(); } catch (_) {}
      } else {
        resetComposer();
      }
    }
    window.openChannelInfoModal = openChannelInfoModal;
    window.hideChannelInfoModal = hideChannelInfoModal;
    window.createChannelInviteLink = createChannelInviteLink;
    window.copyChannelInviteLink = copyChannelInviteLink;
    window.leaveCurrentChannel = leaveCurrentChannel;
    window.kickChannelMember = kickChannelMember;
    window.promoteChannelMember = promoteChannelMember;
    window.renameCurrentChannel = renameCurrentChannel;
    window.saveChannelDescription = saveChannelDescription;

    async function kickGroupMember(userId) {
      const gid = getGroupInfoChatId();
      if (!gid || !getToken() || userId == null) return;
      if (!confirm('Исключить участника из группы?')) return;
      try {
        const chat = chats.find(x => Number(x.id) === Number(gid));
        const mlsGroupId = chat?.mls_group_id || null;

        // 1) MLS Remove commit (если карта leaf'ов полная) + relay остальным — до серверного ACL
        if (mlsGroupId && aethraMLS?.isLiveReady?.(mlsGroupId)) {
          try {
            await syncMlsLeafMap(mlsGroupId);
            const memberIds = Array.isArray(chat?.participants) ? chat.participants.map(Number) : [];
            if (aethraMLS.canSafelyRemove?.(mlsGroupId, memberIds)) {
              const removed = aethraMLS.removeMember(mlsGroupId, userId);
              if (removed?.commit) {
                await fetch('/api/messages/mls/relay', {
                  method: 'POST',
                  credentials: 'include',
                  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
                  body: JSON.stringify({
                    mls_group_id: mlsGroupId,
                    chat_id: gid,
                    payload: removed.commit,
                    message_type: 'commit',
                  }),
                });
                console.log(`🔐 MLS Remove commit for user ${userId} relayed`);
              } else {
                console.warn('MLS Remove skipped (no commit) — ACL-only kick');
              }
            } else {
              console.warn('MLS Remove skipped (leaf map incomplete) — ACL-only kick');
            }
          } catch (e) {
            console.warn('MLS Remove failed, continuing with server kick:', e);
          }
        }

        // 2) Server ACL
        const res = await fetch(`/api/chats/${gid}/members/${userId}`, {
          method: 'DELETE',
          credentials: 'include',
          headers: { Authorization: `Bearer ${getToken()}` },
        });
        if (!res.ok && res.status !== 204) {
          const err = await res.json().catch(() => ({}));
          alert(_apiDetail(err, 'Не удалось исключить'));
          return;
        }
        const c = chats.find(x => Number(x.id) === Number(gid));
        if (c && Array.isArray(c.participants)) {
          c.participants = c.participants.filter(id => Number(id) !== Number(userId));
          if (Number(selectedChatId) === Number(gid)) setGroupStatusHeader(c);
        }
        await openGroupInfoModal(gid);
        await loadMyChats();
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }
    window.kickGroupMember = kickGroupMember;
    window.leaveCurrentGroup = leaveCurrentGroup;

async function openCurrentChatPeerProfile() {
        if (!selectedChatId) return;
        const chat = chats.find((c) => Number(c.id) === Number(selectedChatId));
        if (!chat) return;
        if (chat.chat_type === 'group') {
            await openGroupInfoModal(chat.id);
            return;
        } else if (chat.chat_type === 'channel') {
            await openChannelInfoModal(chat.id);
            return;
        }
        const peerId = getChatPeerId(chat);
        if (!peerId) {
            showMyProfile();
            return;
        }
        await openUserProfileById(peerId);
    }

    async function openUserProfileById(userId) {
        if (!token || userId == null) return;
        try {
            const res = await fetch(`/api/users/${userId}`, {
                headers: { Authorization: `Bearer ${token}` },
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                alert(err.detail || 'Не удалось загрузить профиль');
                return;
            }
            showUserProfile(await res.json());
            if (window.lucide) lucide.createIcons();
        } catch (e) {
            console.error(e);
            alert('Ошибка загрузки профиля');
        }
    }

    let _profileViewUserId = null;

    function formatLastSeen(iso) {
      if (!iso) return '';
      try {
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return '';
        const now = Date.now();
        const diff = (now - d.getTime()) / 1000;
        if (diff < 60) return 'в сети';
        if (diff < 3600) return `был(а) ${Math.floor(diff / 60)} мин назад`;
        if (diff < 86400) return `был(а) ${Math.floor(diff / 3600)} ч назад`;
        return `был(а) ${d.toLocaleString()}`;
      } catch (_) { return ''; }
    }

    
    let _peerPresenceTimer = null;
    let _wsHeartbeatTimer = null;

    function startWsHeartbeat() {
      stopWsHeartbeat();
      _wsHeartbeatTimer = setInterval(() => {
        if (socket && socket.readyState === WebSocket.OPEN) {
          try { socket.send(JSON.stringify({ type: 'heartbeat' })); } catch (_) {}
        }
      }, 30000);
    }
    function stopWsHeartbeat() {
      if (_wsHeartbeatTimer) { clearInterval(_wsHeartbeatTimer); _wsHeartbeatTimer = null; }
    }

    function setChatStatusUI({ online, last_seen_at, hidden }) {
      const el = document.getElementById('chatStatus');
      const text = document.getElementById('chatStatusText');
      const dot = document.getElementById('chatStatusDot');
      if (!el || !text) return;
      // typing indicator wins when visible
      const typing = document.getElementById('typingHeader');
      if (typing && !typing.classList.contains('hidden')) return;

      if (hidden) {
        text.textContent = '';
        el.classList.add('hidden');
        return;
      }
      el.classList.remove('hidden');
      if (online) {
        text.textContent = 'онлайн';
        el.className = 'text-emerald-400 flex items-center gap-1';
        if (dot) {
          dot.className = 'w-2 h-2 bg-emerald-400 rounded-full animate-pulse';
        }
      } else {
        const label = formatLastSeen(last_seen_at);
        text.textContent = label || 'не в сети';
        el.className = 'text-slate-500 flex items-center gap-1';
        if (dot) {
          dot.className = 'w-2 h-2 bg-slate-500 rounded-full';
        }
      }
    }

    async function refreshPeerPresence() {
      if (!token || !selectedChatId) return;
      const chat = chats.find((c) => Number(c.id) === Number(selectedChatId));
      if (!chat || chat.chat_type === 'group') {
        if (chat) setGroupStatusHeader(chat);
        return;
      }
      const peerId = getChatPeerId(chat);
      if (!peerId) {
        setChatStatusUI({ hidden: true });
        return;
      }
      try {
        const res = await fetch(`/api/users/${peerId}/presence`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
          setChatStatusUI({ online: false, last_seen_at: null });
          return;
        }
        const data = await res.json();
        setChatStatusUI({
          online: !!data.online,
          last_seen_at: data.last_seen_at,
          hidden: false,
        });
      } catch (_) {
        /* ignore transient errors */
      }
    }

    function startPeerPresencePoll() {
      stopPeerPresencePoll();
      refreshPeerPresence();
      _peerPresenceTimer = setInterval(refreshPeerPresence, 15000);
    }
    function stopPeerPresencePoll() {
      if (_peerPresenceTimer) { clearInterval(_peerPresenceTimer); _peerPresenceTimer = null; }
    }

function showUserProfile(user) {
      isViewingOtherProfile = true;
      _profileViewUserId = user.id;
      const modal = document.getElementById('profileModal');
      modal.classList.remove('hidden');
    
      document.getElementById('profileFullName').textContent = user.full_name || user.username || 'Пользователь';
      document.getElementById('profileUsername').textContent = `@${user.username || 'user'}`;

      const lsEl = document.getElementById('profileLastSeen');
      if (lsEl) {
        if (user.last_seen_at) {
          lsEl.textContent = formatLastSeen(user.last_seen_at);
          lsEl.classList.remove('hidden');
        } else {
          lsEl.textContent = '';
          lsEl.classList.add('hidden');
        }
      }
    
      document.getElementById('verifiedBadge').classList.toggle('hidden', !user.is_verified);
    
      const avatarImg = document.getElementById('profileAvatar');
      const safeOther = safeAvatarUrl(user.avatar_url);
      avatarImg.src = safeOther || _localAvatarDataUrl(user.username || '?');
    
      fillProfileViewOnly(user);
      setProfileModalMode(false);
      const _pav = document.getElementById('profileAvatar');
      if (_pav) { _pav.style.cursor = 'default'; _pav.classList.remove('cursor-pointer'); }

      const blockWrap = document.getElementById('profileBlockActions');
      const blockBtn = document.getElementById('profileBlockBtn');
      if (blockWrap && blockBtn && Number(user.id) !== Number(currentUserId)) {
        blockWrap.classList.remove('hidden');
        const blocked = !!user.is_blocked_by_me;
        blockBtn.textContent = blocked ? 'Разблокировать' : 'Заблокировать';
        blockBtn.onclick = () => toggleBlockUser(user.id, blocked);
      } else if (blockWrap) {
        blockWrap.classList.add('hidden');
      }
    }

    async function toggleBlockUser(userId, currentlyBlocked) {
      if (!token || userId == null) return;
      const path = `/api/users/me/block/${userId}`;
      const method = currentlyBlocked ? 'DELETE' : 'POST';
      if (!currentlyBlocked && !confirm('Заблокировать пользователя? Он не сможет писать вам и создать новый чат.')) return;
      try {
        const res = await fetch(path, { method, headers: { Authorization: `Bearer ${token}` } });
        if (!res.ok && res.status !== 204) {
          const err = await res.json().catch(() => ({}));
          alert(err.detail || 'Ошибка');
          return;
        }
        hideProfileModal();
        if (typeof loadSettingsBlocked === 'function') loadSettingsBlocked();
        alert(currentlyBlocked ? 'Пользователь разблокирован' : 'Пользователь заблокирован');
      } catch (e) {
        console.error(e);
        alert('Ошибка сети');
      }
    }

    async function loadSettingsBlocked() {
      const box = document.getElementById('settingsBlockedList');
      if (!box || !token) return;
      try {
        const res = await fetch('/api/users/me/blocked', { headers: { Authorization: `Bearer ${token}` } });
        const _statusMsg = (text) => {
          box.textContent = '';
          const p = document.createElement('p');
          p.className = 'text-slate-500';
          p.textContent = text;
          box.appendChild(p);
        };
        if (!res.ok) { _statusMsg('Не удалось загрузить'); return; }
        const list = await res.json();
        if (!list.length) {
          _statusMsg('Список пуст');
          return;
        }
        box.textContent = '';
        for (const u of list) {
            const item = document.createElement('div');
            item.className = 'flex items-center justify-between gap-2 py-2 border-b border-slate-800/80 last:border-0';

            const info = document.createElement('div');
            info.className = 'min-w-0';
            const nameP = document.createElement('p');
            nameP.className = 'text-sm text-slate-200 truncate';
            nameP.textContent = u.full_name || u.username;
            const userP = document.createElement('p');
            userP.className = 'text-xs text-slate-500 font-mono';
            userP.textContent = '@' + u.username;
            info.appendChild(nameP);
            info.appendChild(userP);
            item.appendChild(info);

            const btn = document.createElement('button');
            btn.type = 'button';
            btn.dataset.act = 'toggleBlockUser';
            btn.dataset.arg = String(u.id);
            btn.dataset.arg2 = 'true';
            btn.dataset.evt = 'click';
            btn.className = 'shrink-0 px-3 py-1.5 text-xs rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200';
            btn.textContent = 'Разблок.';
            item.appendChild(btn);

            box.appendChild(item);
        }
      } catch (e) {
        box.textContent = '';
        const p = document.createElement('p');
        p.className = 'text-slate-500';
        p.textContent = 'Ошибка загрузки';
        box.appendChild(p);
      }
    }

    async function settingsSaveLastSeenPrivacy() {
      const sel = document.getElementById('settingsLastSeenVisibility');
      if (!sel || !token) return;
      try {
        const res = await fetch('/api/users/me/privacy/last-seen', {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({ last_seen_visibility: sel.value }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(err.detail || 'Не удалось сохранить');
        }
      } catch (e) { console.error(e); }
    }

    async function settingsSaveMessagePrivacy() {
      const sel = document.getElementById('settingsMessagePrivacy');
      if (!sel || !token) return;
      try {
        const res = await fetch('/api/users/me/privacy/messages', {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
          body: JSON.stringify({ message_privacy: sel.value }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          alert(err.detail || 'Не удалось сохранить');
        }
      } catch (e) { console.error(e); }
    }

    async function loadLastSeenPrivacySetting() {
      const sel = document.getElementById('settingsLastSeenVisibility');
      const msgSel = document.getElementById('settingsMessagePrivacy');
      if ((!sel && !msgSel) || !token) return;
      try {
        const res = await fetch('/api/users/me', { headers: { Authorization: `Bearer ${token}` } });
        if (!res.ok) return;
        const me = await res.json();
        if (sel && me.last_seen_visibility) sel.value = me.last_seen_visibility;
        if (msgSel) msgSel.value = me.message_privacy || 'everyone';
      } catch (_) {}
    }

    
    async function saveProfileChanges() {
      if (isViewingOtherProfile) return;
    
      const fullName = document.getElementById('editFullName').value.trim();
      const bio = document.getElementById('editBio').value.trim();
    
      try {
        const res = await fetch('/api/users/me', {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${token}`
          },
          body: JSON.stringify({ full_name: fullName || null, bio: bio || null })
        });
      
        if (res.ok) {
          currentUserProfile = await res.json();
          alert("✅ Профиль обновлён");
          hideProfileModal();
        }
      } catch(e) {
        alert("Ошибка сохранения");
      }
    }
    
    async function uploadAvatar(event) {
      if (isViewingOtherProfile) {
        event.target.value = '';
        return;
      }
      const file = event.target.files[0];
      if (!file) return;
    
      const formData = new FormData();
      formData.append('file', file);
    
      try {
        const res = await fetch('/api/users/me/avatar', {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${token}` },
          body: formData
        });
      
        if (res.ok) {
          const updatedUser = await res.json();
          currentUserProfile = updatedUser;
          document.getElementById('profileAvatar').src = safeAvatarUrl(updatedUser.avatar_url) || updatedUser.avatar_url;
          alert("Аватарка обновлена");
        }
      } catch(e) {
        console.error(e);
      }
    }
    
    function hideProfileModal() {
      document.getElementById('profileModal').classList.add('hidden');
    }
    
    // ==================== CHAT HEADER CLICK ====================
    function makeChatHeaderClickable() {
      const chatHeader = document.querySelector('#chatArea > div:first-child'); // шапка чата
      if (chatHeader) {
        chatHeader.style.cursor = 'pointer';
        chatHeader.addEventListener('click', (e) => {
          // Чтобы не срабатывало при клике на кнопку "назад" (на мобильных)
          if (!e.target.closest('button')) {
            openCurrentChatPeerProfile();
          }
        });
      }
    }
    
    // Вызываем после загрузки страницы
    window.addEventListener('load', () => {
      // Небольшая задержка, чтобы DOM точно загрузился
      setTimeout(makeChatHeaderClickable, 500);
    });


    // ==================== TYPING INDICATOR ====================
    let typingTimeout = null;
    let currentlyTyping = false;

    function sendTypingEvent(isTypingNow) {
        const _tch = (typeof chats !== 'undefined' ? chats : []).find(c => Number(c.id) === Number(selectedChatId));
        if (_tch && _tch.chat_type === 'channel' && !isChannelAdminUser(_tch)) return;

        if (!socket || socket.readyState !== WebSocket.OPEN || !selectedChatId) return;
        // Настройки → Чаты → «Индикатор «печатает»»: если выключено, не сообщаем
        // собеседникам, что печатаем (кроме события "перестал печатать" — его
        // всегда можно/нужно послать, чтобы не оставить у них залипший индикатор).
        if (isTypingNow && !settingsTypingIndicatorEnabled()) return;

        socket.send(JSON.stringify({
            type: "typing",
            chat_id: selectedChatId,
            is_typing: isTypingNow
        }));
    }

    function setupTypingListener() {
        const input = document.getElementById('messageInput');

        input.addEventListener('input', () => {
            if (!currentlyTyping) {
                currentlyTyping = true;
                sendTypingEvent(true);
            }
          
            clearTimeout(typingTimeout);
            typingTimeout = setTimeout(() => {
                currentlyTyping = false;
                sendTypingEvent(false);
            }, 1300);
        });
      
        input.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                clearTimeout(typingTimeout);
                currentlyTyping = false;
                sendTypingEvent(false);
            }
        });
    }

    function showTypingIndicator() {
        const typingHeader = document.getElementById('typingHeader');
        const statusNormal = document.getElementById('chatStatus');
    
        if (typingHeader && statusNormal) {
            typingHeader.classList.remove('hidden');
            statusNormal.classList.add('hidden');
        }
    }

    function hideTypingIndicator() {
        const typingHeader = document.getElementById('typingHeader');
        const statusNormal = document.getElementById('chatStatus');
    
        if (typingHeader) typingHeader.classList.add('hidden');
        if (statusNormal) statusNormal.classList.remove('hidden');
        const chat = chats.find((c) => Number(c.id) === Number(selectedChatId));
        if (chat && chat.chat_type === 'group' && typeof setGroupStatusHeader === 'function') {
          setGroupStatusHeader(chat);
        } else if (typeof refreshPeerPresence === 'function') {
          refreshPeerPresence();
        }
    }


    // ==================== MESSAGE CONTEXT MENU ====================
    let currentContextMessageId = null;
    let contextMenu = null;

    function initContextMenu() {
        contextMenu = document.getElementById('contextMenu');
        if (!contextMenu) {
            console.warn('contextMenu element missing');
            return;
        }
        document.addEventListener('click', (e) => {
            if (contextMenu && !contextMenu.contains(e.target)) {
                contextMenu.style.display = 'none';
            }
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === "Escape" && contextMenu) contextMenu.style.display = 'none';
        });
    }

    function attachContextMenu() {
        const container = document.getElementById('messagesContainer');
        if (!container || container._ctxMenuBound) return;
        container._ctxMenuBound = true;

        const openMenu = (e, clientX, clientY) => {
            const bubble = e.target.closest('.bubble-me, .bubble-other');
            if (!bubble) return false;
            const messageEl = bubble.closest('[data-message-id]');
            if (!messageEl) return false;

            const rawId = messageEl.getAttribute('data-message-id');
            const messageId = /^\d+$/.test(rawId) ? parseInt(rawId, 10) : rawId;

            currentContextMessageId = messageId;
            currentContextMessage = messagesMap[messageId]
                || (messagesCache[selectedChatId] || []).find(
                    m => String(m.id || m.message_id) === String(messageId)
                );

            const isMine = messageEl.classList.contains('justify-end');
            const editBtn = document.getElementById('editBtn');
            const delBtn = document.getElementById('deleteBtn');
            if (editBtn) editBtn.style.display = isMine ? 'flex' : 'none';
            if (delBtn) delBtn.style.display = isMine ? 'flex' : 'none';
            const pinLabel = document.getElementById('pinBtnLabel');
            if (pinLabel) {
                pinLabel.textContent = (currentContextMessage && currentContextMessage.pinned_at)
                    ? 'Открепить' : 'Закрепить';
            }

            // Picker feedback: подсветить эмодзи, на которые я уже отреагировал.
            const mine = new Set(
                (_reactionsByMsg[String(messageId)] || [])
                    .filter((r) => r.me)
                    .map((r) => String(r.emoji))
            );
            for (const btn of document.querySelectorAll('.reaction-emoji-btn')) {
                btn.classList.toggle('active', mine.has(String(btn.dataset.arg)));
                btn.setAttribute('aria-pressed', mine.has(String(btn.dataset.arg)) ? 'true' : 'false');
            }

            if (!contextMenu) contextMenu = document.getElementById('contextMenu');
            if (!contextMenu) return false;

            contextMenu.style.display = 'block';
            // fixed: client coords; clamp to viewport
            const mw = contextMenu.offsetWidth || 200;
            const mh = contextMenu.offsetHeight || 200;
            let x = clientX, y = clientY;
            if (x + mw > window.innerWidth - 8) x = window.innerWidth - mw - 8;
            if (y + mh > window.innerHeight - 8) y = window.innerHeight - mh - 8;
            if (x < 8) x = 8;
            if (y < 8) y = 8;
            contextMenu.style.left = `${x}px`;
            contextMenu.style.top = `${y}px`;
            return true;
        };

        container.addEventListener('contextmenu', (e) => {
            if (openMenu(e, e.clientX, e.clientY)) {
                e.preventDefault();
                e.stopPropagation();
            }
        });

        // Long-press на тач (мобилки без ПКМ)
        let _lpTimer = null;
        let _lpStart = null;
        let _lpOpenedAt = 0;
        const cancelLongPress = () => {
            if (_lpTimer) {
                clearTimeout(_lpTimer);
                _lpTimer = null;
            }
            _lpStart = null;
        };
        container.addEventListener('touchstart', (e) => {
            cancelLongPress();
            if (e.touches.length !== 1) return;
            const t = e.touches[0];
            const target = e.target;
            _lpStart = { x: t.clientX, y: t.clientY };
            _lpTimer = setTimeout(() => {
                _lpTimer = null;
                const start = _lpStart;
                _lpStart = null;
                if (!start) return;
                // e.target сохраняется, но сам TouchEvent уже неактуален;
                // openMenu нужен только target + координаты.
                if (openMenu({ target }, start.x, start.y)) {
                    // Следующий synthetic click после touchend не должен
                    // немедленно закрыть только что открытое меню.
                    _lpOpenedAt = Date.now();
                    try { if (navigator.vibrate) navigator.vibrate(10); } catch (_) {}
                }
            }, 500);
        }, { passive: true });
        container.addEventListener('touchmove', (e) => {
            if (!_lpTimer || !_lpStart) return;
            const t = e.touches[0];
            if (!t) {
                cancelLongPress();
                return;
            }
            // Палец сдвинулся — это скролл, а не долгое нажатие.
            if (Math.abs(t.clientX - _lpStart.x) > 10 || Math.abs(t.clientY - _lpStart.y) > 10) {
                cancelLongPress();
            }
        }, { passive: true });
        container.addEventListener('touchend', cancelLongPress);
        container.addEventListener('touchcancel', cancelLongPress);
        container.addEventListener('click', (e) => {
            if (_lpOpenedAt && Date.now() - _lpOpenedAt < 700) {
                e.preventDefault();
                e.stopPropagation();
                _lpOpenedAt = 0;
            }
        }, true);
    }

    // ==================== Действия ====================

    function showMessageInfo() {
        if (!currentContextMessage) return;
    
        const msg = currentContextMessage;
    
        alert(
    `ID: ${msg.id}
    
    Создано:
    ${msg.created_at || '-'}
    
    Прочитано:
    ${msg.read_at || '-'}
    
    Статус:
    ${msg.status || '-'}
    
    Тип:
    ${msg.message_type || '-'}`
        );
    
        contextMenu.style.display = 'none';
    }

    async function copyMessage() {
      if (!currentContextMessage) return;

      const text = await decryptMlsMessage(currentContextMessage, selectedMlsGroupId);

      await navigator.clipboard.writeText(text || '');

      contextMenu.style.display = 'none';
    }

    function _localHiddenSet() {
        try {
            return new Set(JSON.parse(localStorage.getItem(LOCAL_HIDDEN_KEY) || '[]').map(String));
        } catch (_) {
            return new Set();
        }
    }
    function _localHideMessage(id) {
        const s = _localHiddenSet();
        s.add(String(id));
        localStorage.setItem(LOCAL_HIDDEN_KEY, JSON.stringify([...s]));
    }
    function isLocallyHidden(id) {
        return _localHiddenSet().has(String(id));
    }

    function cancelReply() {
        replyMessage = null;
        const bar = document.getElementById('replyBar');
        if (bar) bar.classList.add('hidden');
    }

    function cancelEdit() {
        editingMessageId = null;
        const bar = document.getElementById('editBar');
        if (bar) bar.classList.add('hidden');
        const input = document.getElementById('messageInput');
        if (input) input.value = '';
    }

    // ---- Sprint E: reactions / forward / local search ----
    const _reactionsByMsg = {}; // messageId -> [{emoji, count, user_ids, me}]
    let _forwardSourceMsg = null;
    let _pinsCache = []; // {message_id, pinned_at, ...}

    function applyPinUi(messageId, pinned) {
        const el = document.querySelector(`[data-message-id="${messageId}"]`);
        if (!el) return;
        const bubble = el.querySelector('.bubble-me, .bubble-other');
        if (!bubble) return;
        let badge = bubble.querySelector('.pin-badge');
        if (pinned) {
            if (!badge) {
                badge = document.createElement('div');
                badge.className = 'pin-badge';
                badge.textContent = '📌';
                bubble.insertBefore(badge, bubble.firstChild);
            }
        } else if (badge) {
            badge.remove();
        }
    }

    async function refreshPinsBar() {
        const bar = document.getElementById('pinsBar');
        if (!bar || !selectedChatId || !token) return;
        const chatIdAtStart = Number(selectedChatId);
        try {
            const res = await fetch(`/api/messages/chat/${selectedChatId}/pins`, {
                headers: { Authorization: `Bearer ${token}` },
            });
            if (!res.ok) return;
            const data = await res.json();
            if (Number(selectedChatId) !== chatIdAtStart) return; // чат переключили
            _pinsCache = data.pins || [];
            if (!_pinsCache.length) {
                bar.classList.add('hidden');
                bar.textContent = '';
                return;
            }
            bar.classList.remove('hidden');
            bar.textContent = '';
            for (const p of _pinsCache) {
                const chip = document.createElement('span');
                chip.className = 'pin-chip inline-flex items-center gap-1 max-w-[14rem]';

                const open = document.createElement('button');
                open.type = 'button';
                open.className = 'truncate text-left';
                open.dataset.act = 'scrollToMessage';
                open.dataset.arg = String(p.message_id);
                open.dataset.evt = 'click';
                open.title = `Перейти к сообщению #${p.message_id}`;
                open.textContent = '📌 ' + _pinPreviewText(p.message_id);
                chip.appendChild(open);

                const unpin = document.createElement('button');
                unpin.type = 'button';
                unpin.className = 'shrink-0 opacity-70 hover:opacity-100';
                unpin.dataset.act = 'unpinMessageFromBar';
                unpin.dataset.arg = String(p.message_id);
                unpin.dataset.evt = 'click';
                unpin.title = 'Открепить';
                unpin.textContent = '×';
                chip.appendChild(unpin);

                bar.appendChild(chip);
            }
            // mark bubbles
            for (const p of _pinsCache) applyPinUi(p.message_id, true);
        } catch (e) {
            console.warn('pins', e);
        }
    }

    /** Текст-превью для pin-chip: сервер ciphertext не расшифровывает. */
    function _pinPreviewText(messageId) {
        const cached = mlsPlaintextCache[messageId] ?? mlsPlaintextCache[String(messageId)];
        if (!cached) return `#${messageId}`;
        const c = parseMessageContent(cached);
        let text = String(c.text || '').trim();
        if (!text && c.media) {
            const mime = String(c.media.mime || '');
            text = mime.startsWith('image/') ? 'Фото'
                : mime.startsWith('video/') ? 'Видео'
                : mime.startsWith('audio/') ? 'Голосовое'
                : 'Файл';
        }
        if (!text) text = `#${messageId}`;
        return text.length > 34 ? text.slice(0, 34) + '…' : text;
    }

    async function unpinMessageFromBar(messageId) {
        if (!token || messageId == null) return;
        try {
            const res = await fetch(`/api/messages/message/${messageId}/pin`, {
                method: 'DELETE',
                headers: { Authorization: `Bearer ${token}` },
            });
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                alert(err.detail || 'Не удалось открепить сообщение');
                return;
            }
            applyPinUi(messageId, false);
            const m = (messagesCache[selectedChatId] || []).find(
                (x) => String(x.id || x.message_id) === String(messageId)
            );
            if (m) m.pinned_at = null;
            await refreshPinsBar();
        } catch (e) {
            console.error(e);
        }
    }
    window.unpinMessageFromBar = unpinMessageFromBar;

    function scrollToMessage(messageId) {
        const el = document.querySelector(`[data-message-id="${messageId}"]`);
        if (el) {
            el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            el.classList.add('msg-search-hit');
            setTimeout(() => el.classList.remove('msg-search-hit'), 1500);
        }
    }
    window.scrollToMessage = scrollToMessage;

    async function togglePinMessage() {
        if (!currentContextMessage || !token) return;
        const mid = currentContextMessage.id || currentContextMessage.message_id;
        const isPinned = !!(currentContextMessage.pinned_at);
        if (contextMenu) contextMenu.style.display = 'none';
        try {
            const res = await fetch(`/api/messages/message/${mid}/pin`, {
                method: isPinned ? 'DELETE' : 'POST',
                headers: { Authorization: `Bearer ${token}` },
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                alert(data.detail || 'Не удалось изменить закрепление');
                return;
            }
            const pinned = data.status === 'pinned' || data.status === 'already_pinned';
            currentContextMessage.pinned_at = pinned ? (data.pinned_at || new Date().toISOString()) : null;
            applyPinUi(mid, pinned);
            await refreshPinsBar();
        } catch (e) {
            console.error(e);
        }
    }
    window.togglePinMessage = togglePinMessage;

    async function setChatDisappear(sec) {
        if (!selectedChatId || !token) return;
        try {
            const res = await fetch(`/api/chats/${selectedChatId}/disappear`, {
                method: 'PATCH',
                headers: {
                    'Content-Type': 'application/json',
                    Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify({ disappear_after_sec: sec == null ? 0 : Number(sec) }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                alert(data.detail || 'Не удалось сохранить');
                return;
            }
            const c = (chats || []).find((x) => Number(x.id) === Number(selectedChatId));
            if (c) c.disappear_after_sec = data.disappear_after_sec;
            updateDisappearIndicator();
            alert(data.disappear_after_sec
                ? `Автоудаление: ${data.disappear_after_sec} с`
                : 'Автоудаление выключено');
        } catch (e) {
            console.error(e);
        }
    }
    window.setChatDisappear = setChatDisappear;

    function updateDisappearIndicator() {
        const el = document.getElementById('disappearHint');
        if (!el) return;
        const c = (chats || []).find((x) => Number(x.id) === Number(selectedChatId));
        const sec = c && c.disappear_after_sec;
        if (sec) {
            el.classList.remove('hidden');
            el.textContent = `⏱ ${sec}с`;
            el.title = 'Новые сообщения исчезают через ' + sec + ' с';
        } else {
            el.classList.add('hidden');
        }
    }

    function syncDisappearSelect() {
        const sel = document.getElementById('disappearSelect');
        if (!sel) return;
        const c = (chats || []).find((x) => Number(x.id) === Number(selectedChatId));
        sel.value = String((c && c.disappear_after_sec) || 0);
    }

    function onDisappearSelect(value) {
        setChatDisappear(value === '' || value === '0' ? 0 : Number(value));
    }
    window.onDisappearSelect = onDisappearSelect;

    function renderReactionsForMessage(messageId) {
        const el = document.querySelector(`[data-message-id="${messageId}"]`);
        if (!el) return;
        const bubble = el.querySelector('.bubble-me, .bubble-other');
        if (!bubble) return;
        let bar = bubble.querySelector('.msg-reactions');
        const list = _reactionsByMsg[String(messageId)] || [];
        if (!list.length) {
            if (bar) bar.remove();
            return;
        }
        if (!bar) {
            bar = document.createElement('div');
            bar.className = 'msg-reactions';
            bubble.appendChild(bar);
        }
        bar.textContent = '';
        for (const r of list) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'msg-reaction-chip' + (r.me ? ' me' : '');
            btn.dataset.act = 'reactOnMessage';
            btn.dataset.arg = String(messageId);
            btn.dataset.arg2 = r.emoji;
            btn.dataset.evt = 'click';
            btn.title = r.emoji;
            btn.textContent = r.emoji;
            const cnt = document.createElement('span');
            cnt.className = 'cnt';
            cnt.textContent = String(r.count);
            btn.appendChild(cnt);
            bar.appendChild(btn);
        }
    }

    let _reactionsHydratedChat = null;
    async function loadChatReactions(chatId) {
        if (!token || chatId == null) return;
        try {
            const res = await fetch(`/api/messages/chat/${chatId}/reactions`, {
                credentials: 'include',
                headers: { Authorization: `Bearer ${getToken()}` },
            });
            if (!res.ok) return;
            const data = await res.json();
            // Чат успели переключить, пока шёл запрос — ответ уже не актуален.
            if (Number(chatId) !== Number(selectedChatId)) return;
            const messages = data.messages || {};
            if (Number(_reactionsHydratedChat) !== Number(chatId)) {
                // Другой чат: кэш реакций прошлого чата не должен протекать сюда.
                for (const key of Object.keys(_reactionsByMsg)) delete _reactionsByMsg[key];
                _reactionsHydratedChat = Number(chatId);
            }
            // Сервер авторитетен: убираем записи, которых больше нет (последнюю
            // реакцию могли снять с другого устройства), и перерисовываем все
            // видимые сообщения, чтобы старые chip'ы исчезли.
            for (const key of Object.keys(_reactionsByMsg)) {
                if (!(key in messages)) delete _reactionsByMsg[key];
            }
            for (const [mid, list] of Object.entries(messages)) {
                _reactionsByMsg[String(mid)] = list;
            }
            const container = document.getElementById('messagesContainer');
            if (container) {
                for (const el of container.querySelectorAll('[data-message-id]')) {
                    renderReactionsForMessage(el.getAttribute('data-message-id'));
                }
            }
        } catch (e) {
            console.warn('loadChatReactions', e);
        }
    }

    async function reactEmoji(emoji, messageIdFromChip) {
        const mid = messageIdFromChip != null
            ? messageIdFromChip
            : (currentContextMessage && (currentContextMessage.id || currentContextMessage.message_id));
        if (!mid || !getToken() || !emoji) return;
        if (contextMenu) contextMenu.style.display = 'none';
        try {
            let res = await fetch(`/api/messages/message/${mid}/reactions`, {
                method: 'POST',
                credentials: 'include',
                headers: {
                    'Content-Type': 'application/json',
                    Authorization: `Bearer ${getToken()}`,
                },
                body: JSON.stringify({ emoji: String(emoji) }),
            });
            if (res.status === 401) {
                const nt = await refreshAccessToken();
                if (nt) {
                    res = await fetch(`/api/messages/message/${mid}/reactions`, {
                        method: 'POST',
                        credentials: 'include',
                        headers: {
                            'Content-Type': 'application/json',
                            Authorization: `Bearer ${nt}`,
                        },
                        body: JSON.stringify({ emoji: String(emoji) }),
                    });
                }
            }
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                console.warn('react failed', err);
                return;
            }
            const data = await res.json();
            _reactionsByMsg[String(mid)] = data.reactions || [];
            renderReactionsForMessage(mid);
        } catch (e) {
            console.error(e);
        }
    }
    window.reactEmoji = reactEmoji;

    function forwardMessage() {
        if (!currentContextMessage) return;
        _forwardSourceMsg = currentContextMessage;
        if (contextMenu) contextMenu.style.display = 'none';
        openForwardModal();
    }
    window.forwardMessage = forwardMessage;

    function closeForwardModal() {
        const m = document.getElementById('forwardModal');
        if (m) m.classList.add('hidden');
        _forwardSourceMsg = null;
    }
    window.closeForwardModal = closeForwardModal;

    function openForwardModal() {
        const modal = document.getElementById('forwardModal');
        const list = document.getElementById('forwardChatList');
        if (!modal || !list) return;
        list.textContent = '';
        const items = (chats || []).filter((c) => Number(c.id) !== Number(selectedChatId));
        if (!items.length) {
            const p = document.createElement('p');
            p.className = 'text-sm text-slate-500 p-3';
            p.textContent = 'Нет других чатов';
            list.appendChild(p);
        } else {
            for (const c of items) {
                const name = c.name || c.peer_username || c.title || `Чат #${c.id}`;
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'w-full text-left px-3 py-2.5 rounded-xl hover:bg-slate-800 text-sm flex items-center gap-2';
                btn.textContent = name;
                btn.setAttribute('data-act', 'forwardToChat');
                btn.setAttribute('data-arg', String(c.id));
                btn.setAttribute('data-evt', 'click');
                list.appendChild(btn);
            }
        }
        modal.classList.remove('hidden');
    }

    async function forwardToChat(targetChatId) {
        if (!_forwardSourceMsg || !token || targetChatId == null) return;
        const src = _forwardSourceMsg;
        const srcId = src.id || src.message_id;
        const srcChat = src.chat_id || selectedChatId;
        closeForwardModal();

        let plain = '';
        try {
            plain = await decryptMlsMessage(src, selectedMlsGroupId);
        } catch (e) {
            alert('Не удалось расшифровать исходное сообщение');
            return;
        }
        if (!plain || String(plain).startsWith('[')) {
            alert('Сообщение ещё не расшифровано');
            return;
        }

        // Parse content; mark as forward in plaintext JSON if object
        let contentObj;
        try {
            contentObj = JSON.parse(plain);
            if (typeof contentObj !== 'object' || contentObj === null) {
                contentObj = { t: 'text', text: String(plain) };
            }
        } catch (_) {
            contentObj = { t: 'text', text: String(plain) };
        }
        const hasBody = hasRenderableBody(contentObj);
        contentObj.forwarded = true;
        contentObj.forwarded_from_message_id = srcId;
        contentObj.forwarded_from_chat_id = srcChat;
        if (!hasBody) {
            alert('Нечего пересылать: сообщение пустое');
            return;
        }

        const targetChat = (chats || []).find((c) => Number(c.id) === Number(targetChatId));
        if (!targetChat) {
            alert('Чат не найден');
            return;
        }
        const prevSelected = selectedChatId;
        const prevMls = selectedMlsGroupId;
        const input = document.getElementById('messageInput');
        const prevInput = input ? input.value : '';
        try {
            const isChannel = targetChat.chat_type === 'channel';
            if (!targetChat.mls_group_id && !isChannel) {
                alert('В целевом чате нет канала шифрования');
                return;
            }
            if (isChannel) {
                const ck = await ensureChannelCrypto(targetChat);
                if (!ck) {
                    alert('Нет ключа канала — откройте канал с аккаунта администратора');
                    return;
                }
            }
            // Media is encrypted under a per-file key and its server row is
            // bound to the source chat's ACL. A forwarded media bubble that
            // reuses the old id would be undownloadable in the target chat
            // ("empty" bubble), so decrypt → re-encrypt → re-upload first.
            if (contentObj.media && contentObj.media.id) {
                try {
                    const plainMedia = await fetchAndDecryptMedia(contentObj.media);
                    const enc = await encryptMediaBytes(plainMedia);
                    const up = await uploadEncryptedMedia(Number(targetChatId), enc.ciphertext, {
                        onProgress: (r) => setUploadProgress(
                            true, `Пересылка вложения… ${Math.round(r * 100)}%`, r
                        ),
                    });
                    contentObj.media = {
                        ...contentObj.media,
                        id: up.id,
                        key: enc.keyB64,
                        iv: enc.ivB64,
                        size: up.size != null ? up.size : contentObj.media.size,
                    };
                } catch (mediaErr) {
                    console.error('forward media failed', mediaErr);
                    alert('Не удалось переслать вложение');
                    return;
                } finally {
                    setUploadProgress(false);
                }
            }
            selectedChatId = Number(targetChatId);
            selectedMlsGroupId = targetChat.mls_group_id
                || (targetChat.chat_type === 'channel' ? channelCryptoKeyId(targetChatId) : null);
            const srcIdNum = Number(srcId);
            const srcChatNum = Number(srcChat);
            window._pendingForwardMeta = {
                forwarded_from_message_id: Number.isFinite(srcIdNum) ? srcIdNum : undefined,
                forwarded_from_chat_id: Number.isFinite(srcChatNum) ? srcChatNum : undefined,
            };
            // Always send structured JSON (preserves media refs + forwarded flag)
            const plain = JSON.stringify(contentObj);
            await _sendMlsPlaintext(plain, contentObj);
            closeForwardModal();
        } catch (e) {
            console.error('forward failed', e);
            window._pendingForwardMeta = null;
            alert('Не удалось переслать: ' + (e.message || e));
        } finally {
            selectedChatId = prevSelected;
            selectedMlsGroupId = prevMls;
            if (input) input.value = prevInput;
            window._pendingForwardMeta = null;
        }
    }
    window.forwardToChat = forwardToChat;

    function toggleChatSearch() {
        const bar = document.getElementById('chatSearchBar');
        const input = document.getElementById('chatSearchInput');
        if (!bar) return;
        const open = !bar.classList.contains('open');
        if (open) {
            bar.classList.add('open');
            if (input) {
                input.value = '';
                input.focus();
            }
        } else {
            bar.classList.remove('open');
            _applyChatSearch('');
        }
    }
    window.toggleChatSearch = toggleChatSearch;

    function _applyChatSearch(q) {
        const container = document.getElementById('messagesContainer');
        if (!container) return;
        const query = (q || '').trim().toLowerCase();
        const nodes = container.querySelectorAll('[data-message-id]');
        nodes.forEach((node) => {
            node.classList.remove('msg-search-hit');
            if (!query) {
                node.style.display = '';
                return;
            }
            const mid = node.getAttribute('data-message-id');
            let plain = mlsPlaintextCache[mid] || mlsPlaintextCache[String(mid)] || '';
            if (!plain && messagesMap[mid]) {
                // already cached from decrypt on render
            }
            const text = String(plain).toLowerCase();
            const hit = text.includes(query);
            node.style.display = hit ? '' : 'none';
            if (hit) node.classList.add('msg-search-hit');
        });
    }

    // Wire search input
    (function wireChatSearch() {
        const input = document.getElementById('chatSearchInput');
        if (!input || input._aethraSearchWired) return;
        input._aethraSearchWired = true;
        input.addEventListener('input', () => _applyChatSearch(input.value));
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                toggleChatSearch();
            }
        });
    })();

    async function replyToMessage() {
        if (!currentContextMessage) return;
        cancelEdit();
        replyMessage = currentContextMessage;
        contextMenu.style.display = 'none';

        const bar = document.getElementById('replyBar');
        const authorEl = document.getElementById('replyBarAuthor');
        const textEl = document.getElementById('replyBarText');
        let preview = '';
        try {
            const plain = await decryptMlsMessage(currentContextMessage, selectedMlsGroupId);
            const c = parseMessageContent(plain);
            preview = (c.text || (c.t === 'image' ? 'Фото' : c.t === 'video' ? 'Видео' : c.t === 'file' ? 'Файл' : plain) || '').slice(0, 120);
        } catch (_) {
            preview = 'Сообщение';
        }
        const fromId = currentContextMessage.from_user_id || currentContextMessage.from_user;
        if (authorEl) authorEl.textContent = Number(fromId) === Number(currentUserId) ? 'Вы' : `id ${fromId}`;
        if (textEl) textEl.textContent = preview;
        if (bar) {
            bar.classList.remove('hidden');
            if (window.lucide) try { lucide.createIcons(); } catch (_) {}
        }
        document.getElementById('messageInput')?.focus();
    }

    async function editMessage() {
        if (!currentContextMessage) return;
        const mid = currentContextMessage.id || currentContextMessage.message_id;
        if (mid == null || String(mid).startsWith('c-')) {
            alert('Дождитесь отправки сообщения, затем редактируйте');
            return;
        }
        cancelReply();
        editingMessageId = Number(mid);
        contextMenu.style.display = 'none';

        let plain = '';
        try {
            plain = await decryptMlsMessage(currentContextMessage, selectedMlsGroupId);
        } catch (_) {}
        const c = parseMessageContent(plain);
        const input = document.getElementById('messageInput');
        if (input) input.value = c.text || (typeof plain === 'string' && !plain.startsWith('{') ? plain : '');
        const bar = document.getElementById('editBar');
        if (bar) {
            bar.classList.remove('hidden');
            if (window.lucide) try { lucide.createIcons(); } catch (_) {}
        }
        input?.focus();
    }

    async function deleteMessage() {
        if (!currentContextMessage) return;
        contextMenu.style.display = 'none';
        const mid = currentContextMessage.id || currentContextMessage.message_id;
        if (mid == null) return;

        const isMine = Number(currentContextMessage.from_user_id || currentContextMessage.from_user) === Number(currentUserId);
        let scope = 'me';
        if (isMine) {
            const choice = confirm('Удалить для всех?\n\nOK — для всех\nОтмена — только у себя');
            // confirm OK = true = for all; Cancel = for me only is awkward UX
            // Better: two-step
            const forAll = confirm('OK = удалить ДЛЯ ВСЕХ\nОтмена = только у меня');
            scope = forAll ? 'all' : 'me';
        }

        if (scope === 'me') {
            _localHideMessage(mid);
            _markMessageDeletedInUi(mid);
            return;
        }

        try {
            const res = await fetch(`/api/messages/message/${mid}?scope=all`, {
                method: 'DELETE',
                headers: { 'Authorization': `Bearer ${token}` },
            });
            if (!res.ok) {
                const t = await res.text().catch(() => '');
                throw new Error(t || `HTTP ${res.status}`);
            }
            _markMessageDeletedInUi(mid);
        } catch (e) {
            alert('Не удалось удалить: ' + (e.message || e));
        }
    }

    function _markMessageDeletedInUi(messageId) {
        if (selectedChatId && messagesCache[selectedChatId]) {
            const m = messagesCache[selectedChatId].find(x => String(x.id || x.message_id) === String(messageId));
            if (m) m.is_deleted = 1;
        }
        if (messagesMap[messageId]) messagesMap[messageId].is_deleted = 1;
        const el = document.querySelector(`[data-message-id="${messageId}"]`);
        if (el) {
            const bubble = el.querySelector('.bubble-me, .bubble-other');
            if (bubble) {
                const row = bubble.closest('[data-message-id]') || bubble.parentElement;
                if (row) row.remove();
                else bubble.remove();
            }
        }
    }

    async function _applyMessageEdit(data) {
        const mid = data.message_id || data.id;
        if (mid == null) return;
        const patch = {
            encrypted_payload: data.payload || data.encrypted_payload,
            payload: data.payload || data.encrypted_payload,
            history_payload: data.history_payload,
            history_nonce: data.history_nonce,
            edited_at: data.edited_at || new Date().toISOString(),
            is_deleted: 0,
        };
        if (selectedChatId && messagesCache[selectedChatId]) {
            const m = messagesCache[selectedChatId].find(x => String(x.id || x.message_id) === String(mid));
            if (m) Object.assign(m, patch);
        }
        if (messagesMap[mid]) Object.assign(messagesMap[mid], patch);
        delete mlsPlaintextCache[mid];

        const el = document.querySelector(`[data-message-id="${mid}"]`);
        if (!el) return;
        const msg = messagesMap[mid] || { id: mid, ...patch, from_user_id: data.from_user_id };
        let displayText = '[Расшифровка...]';
        try { displayText = await decryptMlsMessage(msg, selectedMlsGroupId); } catch (_) {}
        const content = parseMessageContent(displayText);
        const bodyHtml = buildMessageBodyHtml(content, mid);
        const bubble = el.querySelector('.bubble-me, .bubble-other');
        if (bubble) {
            const time = bubble.querySelector('.bubble-time');
            bubble.textContent = '';
            // Тело (уже escHtml() внутри buildMessageBodyHtml)
            const bodyEl = _htmlToElement(bodyHtml);
            if (bodyEl) bubble.appendChild(bodyEl);
            // Время + пометка редактирования — только DOM
            const timeDiv = document.createElement('div');
            timeDiv.className = 'bubble-time';
            if (time) timeDiv.appendChild(time.cloneNode(true));
            const em = document.createElement('span');
            em.className = 'text-[10px] text-slate-500 ml-1';
            em.textContent = 'изм.';
            timeDiv.appendChild(em);
            bubble.appendChild(timeDiv);
            await hydrateMediaIn(el, { [String(mid)]: content });
        }
    }



    // ==================== QR LOGIN (см. docs/aethra-qr-login-design.md) ====================
    //
    // Device A (это устройство, если оно НЕ авторизовано): генерирует эфемерную
    // ECDH-keypair, отдаёт публичную часть серверу, рисует QR + fp, слушает
    // /status (WS с fallback на polling). Как только Device B прислал
    // зашифрованный payload — расшифровывает его локально своим ephemeral
    // private key и получает account-level recovery keypair (§4.5 дизайна),
    // так что recovery-фразу вводить не нужно.
    //
    // Device B (это устройство, если оно авторизовано): сканирует QR камерой,
    // показывает fp для визуальной сверки (защита от QR-relay/фишинга — см.
    // §6 дизайна), после «Подтвердить» шифрует свой account-level ключ под
    // эфемерный публичный ключ Device A и отправляет.
    //
    // Внешние библиотеки (qrcode-рендер, jsQR-сканер) грузятся динамическим
    // import() с esm.sh — тем же паттерном, что уже используется для bip39
    // в recovery-флоу выше по файлу.

    let _qrcodeLib = null;
    async function _loadQrcodeLib() {
        if (_qrcodeLib) return _qrcodeLib;
        const mod = await import('/static/vendor/qrcode.js');
        // Bundled as ESM default export (require_browser()).
        _qrcodeLib = mod.default || mod;
        return _qrcodeLib;
    }

    let _jsQR = null;
    async function _loadJsQR() {
        if (_jsQR) return _jsQR;
        _jsQR = (await import('/static/vendor/jsqr.js')).default;
        return _jsQR;
    }

    /**
     * Зашифровать произвольный JSON-payload под чужой ECDH публичный ключ.
     * В отличие от encryptKeyForRecipient() (которая пакует всё в один blob
     * для history_key_envelope), здесь нужны три отдельных поля — так задан
     * QrConfirmRequest на сервере (§4.4 дизайна): server_pubkey_jwk отдельно
     * от ciphertext/nonce.
     */
    async function qrEncryptPayload(payloadObj, recipientPubkeyJwk) {
        const recipientPub = await crypto.subtle.importKey(
            'jwk', recipientPubkeyJwk, { name: 'ECDH', namedCurve: 'P-256' }, false, []
        );
        const ephemeral = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']);
        const sharedKey = await ecdhHkdfAesKey(
            ephemeral.privateKey, recipientPub, 'aethra-qr-payload-v2', ['encrypt']
        );
        const nonce = crypto.getRandomValues(new Uint8Array(12));
        const plaintext = new TextEncoder().encode(JSON.stringify(payloadObj));
        const cipher = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce }, sharedKey, plaintext);
        return {
            server_pubkey_jwk: await crypto.subtle.exportKey('jwk', ephemeral.publicKey),
            ciphertext: toB64(cipher),
            nonce: toB64(nonce),
        };
    }

    /** Обратная операция — расшифровать своим ephemeral private key (Device A). */
    /** Base64url (no pad) of raw bytes. */
    function _b64urlFromBytes(buf) {
        const bytes = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
        let s = btoa(String.fromCharCode(...bytes));
        return s.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    }

    /**
     * Proof of possession for QR /exchange: ECDSA P-256 SHA-256 over
     * `aethra-qr-exchange-v1|{sessionId}|{exchangeToken}` (raw r||s).
     * Ephemeral key is ECDH; we re-import JWK as ECDSA for signing.
     */
    async function _qrExchangeProof(ecdhPrivateKey, sessionId, exchangeToken) {
        const jwk = await crypto.subtle.exportKey('jwk', ecdhPrivateKey);
        const ecdsaPriv = await crypto.subtle.importKey(
            'jwk',
            { ...jwk, key_ops: ['sign'], alg: 'ES256' },
            { name: 'ECDSA', namedCurve: 'P-256' },
            false,
            ['sign']
        );
        const msg = new TextEncoder().encode(
            `aethra-qr-exchange-v1|${sessionId}|${exchangeToken}`
        );
        const sig = await crypto.subtle.sign(
            { name: 'ECDSA', hash: 'SHA-256' },
            ecdsaPriv,
            msg
        );
        return _b64urlFromBytes(sig);
    }

    async function qrDecryptPayload(ephemeralPrivateKey, serverPubkeyJwk, ciphertextB64, nonceB64) {
        const senderPub = await crypto.subtle.importKey(
            'jwk', serverPubkeyJwk, { name: 'ECDH', namedCurve: 'P-256' }, false, []
        );
        const sharedKey = await ecdhHkdfAesKey(
            ephemeralPrivateKey, senderPub, 'aethra-qr-payload-v2', ['decrypt']
        );
        const plaintext = await crypto.subtle.decrypt(
            { name: 'AES-GCM', iv: fromB64(nonceB64) }, sharedKey, fromB64(ciphertextB64)
        );
        return JSON.parse(new TextDecoder().decode(plaintext));
    }

    // ---------- Device A: показываем QR, ждём подтверждения ----------

    let qrLoginSessionId = null;
    let qrLoginExchangeToken = null; // секрет из /create, НЕ кладём в QR — нужен только для /exchange
    let qrLoginEphemeralPriv = null;
    let qrLoginWs = null;
    let qrLoginPollTimer = null;
    let qrLoginDone = false; // защита от двойного exchange (WS-сообщение + параллельный poll)

    function openQrLoginModal() {
        document.getElementById('loginModal').classList.add('hidden');
        document.getElementById('qrLoginModal').classList.remove('hidden');
        startQrLogin();
    }

    function closeQrLoginModal() {
        _teardownQrLogin();
        document.getElementById('qrLoginModal').classList.add('hidden');
        document.getElementById('loginModal').classList.remove('hidden');
    }

    function _teardownQrLogin() {
        if (qrLoginWs) { try { qrLoginWs.close(); } catch (_) {} qrLoginWs = null; }
        if (qrLoginPollTimer) { clearInterval(qrLoginPollTimer); qrLoginPollTimer = null; }
        qrLoginSessionId = null;
        qrLoginExchangeToken = null;
        qrLoginEphemeralPriv = null;
        qrLoginDone = false;
    }

    function _setQrLoginStatus(text) {
        document.getElementById('qrLoginStatus').textContent = text;
    }

    async function startQrLogin() {
        _teardownQrLogin();
        document.getElementById('qrLoginRefreshBtn').classList.add('hidden');
        document.getElementById('qrLoginImage').classList.add('hidden');
        document.getElementById('qrLoginSpinner').classList.remove('hidden');
        document.getElementById('qrLoginSpinner').textContent = 'Генерация кода…';
        document.getElementById('qrLoginFp').textContent = '------';
        _setQrLoginStatus('Ожидаем сканирование…');

        try {
            const kp = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']);
            qrLoginEphemeralPriv = kp.privateKey;
            const pubJwk = await crypto.subtle.exportKey('jwk', kp.publicKey);

            const res = await fetch('/api/auth/qr/create', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ client_pubkey_jwk: pubJwk }),
            });
            if (!res.ok) throw new Error(`create: ${res.status}`);
            const data = await res.json();

            qrLoginSessionId = data.session_id;
            // exchange_token — секрет, нужен только этой вкладке для /exchange.
            // Специально НЕ кладём его в deepLink/QR: QR может быть сфотографирован
            // или перехвачен на экране, и не должен сам по себе давать доступ к аккаунту.
            qrLoginExchangeToken = data.exchange_token;
            document.getElementById('qrLoginFp').textContent = data.fp;

            const deepLink = `aethra://qr-login?session=${encodeURIComponent(data.session_id)}&fp=${encodeURIComponent(data.fp)}`;
            const QRCode = await _loadQrcodeLib();
            const dataUrl = await QRCode.toDataURL(deepLink, { width: 240, margin: 1 });
            const img = document.getElementById('qrLoginImage');
            img.src = dataUrl;
            img.classList.remove('hidden');
            document.getElementById('qrLoginSpinner').classList.add('hidden');

            _connectQrLoginChannel(data.session_id);
        } catch (err) {
            console.error('❌ Не удалось создать QR-сессию:', err);
            document.getElementById('qrLoginSpinner').textContent = 'Не удалось создать код';
            document.getElementById('qrLoginRefreshBtn').classList.remove('hidden');
        }
    }

    function _connectQrLoginChannel(sessionId) {
        const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        try {
            qrLoginWs = new WebSocket(`${wsProto}//${location.host}/api/auth/qr/${sessionId}/ws`);
            qrLoginWs.onmessage = (ev) => _handleQrLoginStatus(JSON.parse(ev.data));
            qrLoginWs.onerror = () => {
                // WS недоступен (прокси/фаервол и т.п.) — переключаемся на polling, как
                // и предусмотрено §7 дизайна ("WS предпочтительнее, polling — fallback").
                if (qrLoginWs) { qrLoginWs.close(); qrLoginWs = null; }
                if (!qrLoginPollTimer) _startQrLoginPolling(sessionId);
            };
        } catch (_) {
            _startQrLoginPolling(sessionId);
        }
        // Всегда держим polling как подстраховку на случай, если WS тихо оборвётся
        // без onerror (например, соединение просто не проксируется), с более редким
        // интервалом, чтобы не дублировать нагрузку, пока WS жив.
        _startQrLoginPolling(sessionId, 2500);
    }

    function _startQrLoginPolling(sessionId, intervalMs = 1500) {
        if (qrLoginPollTimer) clearInterval(qrLoginPollTimer);
        qrLoginPollTimer = setInterval(async () => {
            if (qrLoginDone || qrLoginSessionId !== sessionId) return;
            try {
                const res = await fetch(`/api/auth/qr/${sessionId}/status`);
                if (res.status === 404) { clearInterval(qrLoginPollTimer); return; }
                if (!res.ok) return;
                _handleQrLoginStatus(await res.json());
            } catch (_) { /* следующий тик попробует снова */ }
        }, intervalMs);
    }

    async function _handleQrLoginStatus(payload) {
        if (qrLoginDone) return;

        if (payload.status === 'scanned') {
            _setQrLoginStatus('Телефон отсканировал код — ждём подтверждения…');
        } else if (payload.status === 'denied') {
            qrLoginDone = true;
            _setQrLoginStatus('Вход отклонён на телефоне.');
            document.getElementById('qrLoginRefreshBtn').classList.remove('hidden');
        } else if (payload.status === 'expired') {
            qrLoginDone = true;
            _setQrLoginStatus('Код истёк.');
            document.getElementById('qrLoginRefreshBtn').classList.remove('hidden');
        } else if (payload.status === 'confirmed') {
            qrLoginDone = true; // ровно один exchange — WS и poll могут прислать confirmed почти одновременно
            await _finishQrLogin(payload);
        }
    }

    async function _finishQrLogin(confirmedPayload) {
        _setQrLoginStatus('Подтверждено — входим…');
        try {
            const decrypted = await qrDecryptPayload(
                qrLoginEphemeralPriv,
                confirmedPayload.server_pubkey_jwk,
                confirmedPayload.ciphertext,
                confirmedPayload.nonce
            );

            // Сохраняем account-level recovery keypair локально — это то, что
            // избавляет от ручного ввода recovery-фразы (см. §1, §4.5 дизайна).
            if (decrypted.account_ecdh_private_key_jwk && decrypted.account_ecdh_public_key_jwk) {
                const publicKey = await crypto.subtle.importKey(
                    'jwk', decrypted.account_ecdh_public_key_jwk, { name: 'ECDH', namedCurve: 'P-256' }, true, []
                );
                const privateKey = await crypto.subtle.importKey(
                    'jwk', decrypted.account_ecdh_private_key_jwk, { name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveKey', 'deriveBits']
                );
                await _cacheAccountKeypair({ privateKey, publicKey });
            } else {
                console.warn('⚠️ QR-подтверждение не содержало account recovery key — история может быть недоступна до recovery-фразы.');
            }

            const sessionId = qrLoginSessionId;
            // PoP: ECDSA-sign over session_id + exchange_token with ephemeral key
            const clientProof = await _qrExchangeProof(
                qrLoginEphemeralPriv, sessionId, qrLoginExchangeToken
            );
            const res = await fetch(`/api/auth/qr/${sessionId}/exchange`, {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    exchange_token: qrLoginExchangeToken,
                    client_proof: clientProof,
                }),
            });
            if (!res.ok) throw new Error(`exchange: ${res.status}`);
            const data = await res.json();

            _teardownQrLogin();
            document.getElementById('qrLoginModal').classList.add('hidden');
            await completeLogin(data.access_token);
        } catch (err) {
            console.error('❌ Не удалось завершить QR-вход:');
            _setQrLoginStatus('Не удалось завершить вход. Попробуйте ещё раз.');
            document.getElementById('qrLoginRefreshBtn').classList.remove('hidden');
        }
    }

    // ---------- Device B: сканируем камерой, подтверждаем ----------

    let qrScanStream = null;
    let qrScanRafId = null;
    let qrScanPendingSessionId = null;
    let qrScanPendingClientPubkey = null; // client_pubkey_jwk сессии, отдаёт /scan (не секрет)
    let qrScanBusy = false; // защита от повторного /scan на каждый кадр, пока запрос летит

    async function openQrScanModal() {
        document.getElementById('qrScanModal').classList.remove('hidden');
        document.getElementById('qrScanCameraScreen').classList.remove('hidden');
        document.getElementById('qrScanConfirmScreen').classList.add('hidden');
        document.getElementById('qrScanError').classList.add('hidden');
        qrScanPendingSessionId = null;
        qrScanPendingClientPubkey = null;
        qrScanBusy = false;

        try {
            qrScanStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        } catch (err) {
            console.error('❌ Нет доступа к камере:', err);
            const errEl = document.getElementById('qrScanError');
            errEl.textContent = 'Нет доступа к камере. Разрешите доступ и попробуйте снова.';
            errEl.classList.remove('hidden');
            return;
        }

        const video = document.getElementById('qrScanVideo');
        video.srcObject = qrScanStream;
        await video.play().catch(() => {});

        const jsQR = await _loadJsQR();
        const canvas = document.getElementById('qrScanCanvas');
        const ctx = canvas.getContext('2d', { willReadFrequently: true });

        const tick = () => {
            if (!qrScanStream) return; // модал закрыт
            if (video.readyState === video.HAVE_ENOUGH_DATA && !qrScanBusy) {
                canvas.width = video.videoWidth;
                canvas.height = video.videoHeight;
                ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
                const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
                const code = jsQR(imageData.data, imageData.width, imageData.height);
                if (code && code.data) {
                    const parsed = _parseQrLoginDeepLink(code.data);
                    if (parsed) _onQrCodeScanned(parsed);
                }
            }
            qrScanRafId = requestAnimationFrame(tick);
        };
        qrScanRafId = requestAnimationFrame(tick);
    }

    function closeQrScanModal() {
        if (qrScanRafId) { cancelAnimationFrame(qrScanRafId); qrScanRafId = null; }
        if (qrScanStream) { qrScanStream.getTracks().forEach(t => t.stop()); qrScanStream = null; }
        qrScanPendingSessionId = null;
        qrScanPendingClientPubkey = null;
        document.getElementById('qrScanModal').classList.add('hidden');
    }

    function _parseQrLoginDeepLink(text) {
        const m = /^aethra:\/\/qr-login\?(.+)$/.exec(text || '');
        if (!m) return null;
        const params = new URLSearchParams(m[1]);
        const session = params.get('session');
        const fp = params.get('fp');
        if (!session || !fp) return null;
        return { session, fp };
    }

    async function _onQrCodeScanned({ session, fp }) {
        if (qrScanBusy || qrScanPendingSessionId === session) return;
        qrScanBusy = true;
        try {
            const res = await fetch(`/api/auth/qr/${session}/scan`, {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}` },
            });
            if (!res.ok) {
                // Истёкший/чужой/уже использованный код — просто продолжаем сканировать,
                // ничего не показываем пользователю (мог просто дважды поймать старый кадр).
                qrScanBusy = false;
                return;
            }
            const scanData = await res.json();
            qrScanPendingSessionId = session;
            qrScanPendingClientPubkey = scanData.client_pubkey_jwk;

            // Останавливаем камеру и переключаемся на экран подтверждения.
            if (qrScanRafId) { cancelAnimationFrame(qrScanRafId); qrScanRafId = null; }
            if (qrScanStream) { qrScanStream.getTracks().forEach(t => t.stop()); qrScanStream = null; }

            document.getElementById('qrScanFp').textContent = fp;
            document.getElementById('qrScanCameraScreen').classList.add('hidden');
            document.getElementById('qrScanConfirmScreen').classList.remove('hidden');
            document.getElementById('qrScanConfirmError').classList.add('hidden');
        } catch (err) {
            console.error('❌ /scan упал:', err);
            qrScanBusy = false;
        }
    }

    async function confirmQrScan() {
        const sessionId = qrScanPendingSessionId;
        const clientPubkeyJwk = qrScanPendingClientPubkey;
        if (!sessionId || !clientPubkeyJwk) return;

        const btn = document.getElementById('qrScanConfirmBtn');
        const errEl = document.getElementById('qrScanConfirmError');
        errEl.classList.add('hidden');
        btn.disabled = true;
        try {
            // Собственный account-level recovery keypair этого (уже авторизованного)
            // устройства — то же хранилище/те же ключи, что использует recovery-флоу
            // выше. Если его почему-то нет локально (не должно случиться на уже
            // авторизованном устройстве, но на всякий случай) — не можем передать
            // бесшовный доступ; сообщаем пользователю честно и не подтверждаем.
            let accountKp;
            try {
                accountKp = await getOrCreateEcdhKeyPair();
            } catch (e) {
                throw new Error('На этом устройстве не найден ключ восстановления истории. Войдите на новом устройстве через recovery-фразу.');
            }
            const payload = {
                account_ecdh_public_key_jwk: await crypto.subtle.exportKey('jwk', accountKp.publicKey),
                account_ecdh_private_key_jwk: await crypto.subtle.exportKey('jwk', accountKp.privateKey),
            };

            const confirmBody = await qrEncryptPayload(payload, clientPubkeyJwk);

            const res = await fetch(`/api/auth/qr/${sessionId}/confirm`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify(confirmBody),
            });
            if (!res.ok) {
                const body = await res.json().catch(() => ({}));
                throw new Error(body.detail || `confirm: ${res.status}`);
            }

            qrScanPendingSessionId = null;
            qrScanPendingClientPubkey = null;
            closeQrScanModal();
        } catch (err) {
            console.error('❌ Не удалось подтвердить QR-вход:', err);
            errEl.textContent = err.message || 'Не удалось подтвердить вход. Попробуйте снова.';
            errEl.classList.remove('hidden');
        } finally {
            btn.disabled = false;
        }
    }

    async function denyQrScan() {
        const sessionId = qrScanPendingSessionId;
        if (!sessionId) { closeQrScanModal(); return; }
        try {
            await fetch(`/api/auth/qr/${sessionId}/deny`, {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}` },
            });
        } catch (_) { /* сессия и так протухнет по TTL */ }
        closeQrScanModal();
    }


    // ==================== WEB PUSH + PWA ====================
    function urlBase64ToUint8Array(base64String) {
        const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
        const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
        const raw = atob(base64);
        const out = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
        return out;
    }

    async function registerServiceWorker() {
        if (!('serviceWorker' in navigator)) return null;
        try {
            const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
            console.log('✅ Service Worker registered', reg.scope);
            return reg;
        } catch (e) {
            console.warn('SW register failed:', e);
            return null;
        }
    }

    async function subscribeWebPush() {
        if (!settingsNotificationsEnabled()) return;
        if (!('Notification' in window) || !('PushManager' in window)) {
            console.warn('Push API not available');
            return;
        }
        if (!token) return;

        let permission = Notification.permission;
        if (permission === 'default') {
            permission = await Notification.requestPermission();
        }
        if (permission !== 'granted') {
            console.warn('Notification permission:', permission);
            return;
        }

        const reg = await navigator.serviceWorker.ready;
        let sub = await reg.pushManager.getSubscription();
        if (!sub) {
            const res = await fetch('/api/push/vapid-public-key', {
                headers: token ? { Authorization: `Bearer ${token}` } : {},
            });
            if (!res.ok) {
                console.warn('VAPID public key unavailable', res.status);
                return;
            }
            const { publicKey } = await res.json();
            sub = await reg.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: urlBase64ToUint8Array(publicKey),
            });
        }

        const json = sub.toJSON();
        await fetch('/api/push/subscribe', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({
                endpoint: json.endpoint,
                keys: { p256dh: json.keys.p256dh, auth: json.keys.auth },
            }),
        });
        console.log('✅ Web Push subscribed');
    }

    async function unsubscribeWebPush() {
        if (!('serviceWorker' in navigator)) return;
        try {
            const reg = await navigator.serviceWorker.ready;
            const sub = await reg.pushManager.getSubscription();
            if (!sub) return;
            const json = sub.toJSON();
            if (token) {
                await fetch('/api/push/subscribe', {
                    method: 'DELETE',
                    headers: {
                        'Content-Type': 'application/json',
                        Authorization: `Bearer ${token}`,
                    },
                    body: JSON.stringify({
                        endpoint: json.endpoint,
                        keys: { p256dh: json.keys.p256dh, auth: json.keys.auth },
                    }),
                }).catch(() => {});
            }
            await sub.unsubscribe();
            console.log('Web Push unsubscribed');
        } catch (e) {
            console.warn('unsubscribe push:', e);
        }
    }

    // Open chat from notification click
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.addEventListener('message', (event) => {
            if (event.data?.type === 'notification_click' && event.data.chat_id != null) {
                selectChat(Number(event.data.chat_id));
            }
        });
    }

    // ==================== INIT ====================
    setInterval(refreshExpiryBadges, 30000);
    lucide.createIcons();
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden && token) {
            syncAllChatsFromServer().catch(() => {});
        }
    });

    window.onload = async () => {
        applyChatWallpaper();
        buildAuthLattice();
        setAuthTab('login');
        await registerServiceWorker();
        await autoLogin();
        initContextMenu();
        attachContextMenu();
        if (token) {
            subscribeWebPush().catch((e) => console.warn('push subscribe:', e));
        }
        // deep link ?chat=ID
        try {
            const q = new URLSearchParams(location.search).get('chat');
            if (q && token) setTimeout(() => selectChat(Number(q)), 800);
        } catch (_) {}
    };


    

    // ==================== MIGRATION TO MLS ====================
    async function migrateCurrentChatToMls() {
      if (!selectedChatId) return alert("Нет выбранного чата");
    
      if (!confirm("Преобразовать этот чат в MLS?")) return;
    
      try {
        const res = await fetch(`/api/chats/migrate-to-mls/${selectedChatId}`, {
          method: 'POST',
          headers: { 
            'Authorization': `Bearer ${token}`,
            'Content-Type': 'application/json'
          }
        });
      
        const result = await res.json();
      
        if (res.ok) {
          alert("✅ Чат успешно мигрирован в MLS!");

          // Полностью перезагружаем список чатов
          await loadMyChats();

          // Переоткрываем текущий чат
          setTimeout(() => {
            selectChat(selectedChatId);
          }, 500);
        } else {
          alert("Ошибка: " + (result.detail || "Неизвестная ошибка"));
        }
      } catch (e) {
        console.error(e);
        alert("Ошибка соединения при миграции");
      }
    }
    
    // ==================== SETTINGS ====================
    // Обои чата: локальная настройка браузера (сервер не должен знать о
    // оформлении). Значение — id пресета или "color:#rrggbb".
    const WALLPAPER_KEY = 'aethra_chat_wallpaper';
    const WALLPAPER_PRESETS = {
      aurora: 'linear-gradient(135deg, #2563eb 0%, #6366f1 50%, #8b5cf6 100%)',
      emerald: 'linear-gradient(135deg, #34d399 0%, #0d9488 100%)',
      sunset: 'linear-gradient(135deg, #fbbf24 0%, #f43f5e 100%)',
      solid: '#232f47',
    };
    const WALLPAPER_COLOR_RE = /^#[0-9a-f]{6}$/i;

    function getChatWallpaper() {
      try { return localStorage.getItem(WALLPAPER_KEY) || ''; } catch (_) { return ''; }
    }

    function applyChatWallpaper() {
      const container = document.getElementById('messagesContainer');
      const value = getChatWallpaper();
      let css = '';
      if (value.startsWith('color:')) {
        const hex = value.slice(6);
        if (WALLPAPER_COLOR_RE.test(hex)) css = hex;
      } else if (WALLPAPER_PRESETS[value]) {
        css = WALLPAPER_PRESETS[value];
      }
      if (container) container.style.background = css;
      document.querySelectorAll('[data-wallpaper]').forEach((el) => {
        const on = el.dataset.wallpaper === value;
        el.style.outline = on ? '2px solid #60a5fa' : '';
        el.style.outlineOffset = on ? '2px' : '';
      });
      const colorInput = document.getElementById('wallpaperCustomColor');
      if (colorInput && value.startsWith('color:') && WALLPAPER_COLOR_RE.test(value.slice(6))) {
        colorInput.value = value.slice(6);
      }
    }

    function settingsPickWallpaper(id) {
      if (!WALLPAPER_PRESETS[id]) return;
      try { localStorage.setItem(WALLPAPER_KEY, id); } catch (_) {}
      applyChatWallpaper();
    }

    function settingsPickWallpaperColor(value) {
      const hex = String(value || '');
      if (!WALLPAPER_COLOR_RE.test(hex)) return;
      try { localStorage.setItem(WALLPAPER_KEY, 'color:' + hex.toLowerCase()); } catch (_) {}
      applyChatWallpaper();
    }

    function settingsResetWallpaper() {
      try { localStorage.removeItem(WALLPAPER_KEY); } catch (_) {}
      applyChatWallpaper();
    }

    function openSettings() {
      loadSettingsBlocked(); loadLastSeenPrivacySetting();

      document.getElementById('settingsOverlay').classList.remove('hidden');
      setSettingsPanel('privacy');

      const p = currentUserProfile;
      document.getElementById('settingsFullName').textContent = p?.full_name || (currentUserId ? `User ${currentUserId}` : '—');
      document.getElementById('settingsUsername').textContent = `@${p?.username || 'user'}`;
      document.getElementById('settingsUsernameInput').value = p?.username || '';
      document.getElementById('settingsUsernameStatusIcon').textContent = '';
      document.getElementById('settingsUsernameHint').textContent = '3–20 символов: латиница, цифры, «_».';
      document.getElementById('settingsUsernameSaveBtn').disabled = true;
      settingsUsernameCheckedValue = null;

      const avatarBox = document.getElementById('settingsAvatar');
      if (avatarBox) {
        const safe = safeAvatarUrl(p?.avatar_url);
        if (safe) {
          avatarBox.textContent = '';
          const img = document.createElement('img');
          img.src = safe;
          img.className = 'w-full h-full object-cover';
          img.alt = '';
          avatarBox.appendChild(img);
        } else {
          avatarBox.textContent = (p?.username || 'G')[0].toUpperCase();
        }
      }

      settingsLoadSessions();
      settingsLoadToggles();
      settingsUpdateCacheSize();
      lucide.createIcons();
    }

    // Переключатели «Чаты»/«Продвинутые» — реальное состояние в localStorage
    // этого браузера (не на сервере, серверных полей под них пока нет).
    // Хранится плоским объектом под одним ключом, а не по одному на настройку.
    const SETTINGS_TOGGLES_KEY = 'aethra_settings_toggles';
    const SETTINGS_TOGGLE_DEFAULTS = {
      notifications_enabled: true,
      notification_preview: false,
      typing_indicator: true,
      media_autodownload: true,
    };

    function settingsGetToggles() {
      try {
        return { ...SETTINGS_TOGGLE_DEFAULTS, ...JSON.parse(localStorage.getItem(SETTINGS_TOGGLES_KEY) || '{}') };
      } catch (e) {
        return { ...SETTINGS_TOGGLE_DEFAULTS };
      }
    }

    function settingsLoadToggles() {
      const values = settingsGetToggles();
      document.querySelectorAll('.settings-toggle[data-setting]').forEach(el => {
        el.classList.toggle('on', !!values[el.dataset.setting]);
      });
    }

    function settingsToggleClick(el) {
      el.classList.toggle('on');
      const values = settingsGetToggles();
      values[el.dataset.setting] = el.classList.contains('on');
      localStorage.setItem(SETTINGS_TOGGLES_KEY, JSON.stringify(values));
      if (el.dataset.setting === 'notifications_enabled') {
        if (values.notifications_enabled) subscribeWebPush().catch(() => {});
        else unsubscribeWebPush().catch(() => {});
      }
    }

    // notifications_enabled / notification_preview читаются Web Push (subscribeWebPush).
    // В payload на сервер plaintext НЕ уходит — только «Новое сообщение» (+ chat_id).
    function settingsNotificationsEnabled() { return !!settingsGetToggles().notifications_enabled; }
    function settingsNotificationPreviewEnabled() { return !!settingsGetToggles().notification_preview; }
    function settingsTypingIndicatorEnabled() { return !!settingsGetToggles().typing_indicator; }
    function settingsMediaAutodownloadEnabled() { return !!settingsGetToggles().media_autodownload; }

    // Реальный размер и очистка Cache Storage API (если браузер/приложение
    // когда-либо туда что-то клали — сейчас явных service worker кэшей нет,
    // поэтому обычно будет 0 Б, и это честно показывается, а не подделывается).
    // ВАЖНО: это не трогает IndexedDB (см. IDB_NAME выше) — там лежит
    // account recovery key, его эта кнопка удалять не должна.
    async function settingsUpdateCacheSize() {
      const el = document.getElementById('settingsCacheSize');
      if (!el) return;
      if (!navigator.storage?.estimate) { el.textContent = 'Недоступно в этом браузере'; return; }
      try {
        const { usage } = await navigator.storage.estimate();
        el.textContent = `${((usage || 0) / 1024 / 1024).toFixed(1)} МБ занято в этом браузере`;
      } catch (e) {
        el.textContent = '—';
      }
    }

    async function settingsClearCache() {
      const btn = document.getElementById('settingsClearCacheBtn');
      btn.disabled = true;
      btn.textContent = 'Очищаем…';
      try {
        if (window.caches?.keys) {
          const keys = await caches.keys();
          await Promise.all(keys.map(k => caches.delete(k)));
        }
      } catch (e) {
        // Cache Storage может быть недоступен (приватный режим и т.п.) — не блокируем UI из-за этого.
      }
      await settingsUpdateCacheSize();
      btn.disabled = false;
      btn.textContent = 'Очистить';
    }

    function closeSettings() {
      document.getElementById('settingsOverlay').classList.add('hidden');
    }

    function setSettingsPanel(name) {
      document.querySelectorAll('.settings-panel').forEach(p => p.classList.remove('active'));
      document.getElementById('panel-' + name).classList.add('active');
      document.querySelectorAll('.settings-nav-item').forEach(b => {
        const on = b.dataset.nav === name;
        b.classList.toggle('active', on);
        b.classList.toggle('text-slate-400', !on);
      });
      lucide.createIcons();
    }

    // Реальный список сессий (Настройки → Устройства). Раньше здесь была
    // локальная describeCurrentDevice() по navigator.userAgent — теперь то
    // же самое, но по-настоящему на сервере: см. app/core/sessions.py,
    // считается один раз в момент login/register/qr-exchange, а не заново
    // на каждый рендер этой панели.
    async function settingsLoadSessions() {
      const listEl = document.getElementById('settingsSessionsList');
      if (!listEl) return;
      try {
        const res = await fetch(`${API}/users/me/sessions`, {
          headers: { 'Authorization': `Bearer ${token}` }
        });
        if (!res.ok) throw new Error('Не удалось загрузить сессии');
        const sessions = await res.json();

        listEl.textContent = '';
        if (!sessions.length) {
          const empty = document.createElement('div');
          empty.className = 'p-5 text-sm text-slate-500';
          empty.textContent = 'Нет активных сессий';
          listEl.appendChild(empty);
          return;
        }

        for (const s of sessions) {
          const row = document.createElement('div');
          row.className = 'p-5 flex items-center gap-4';

          const icon = document.createElement('i');
          icon.dataset.lucide = 'laptop';
          icon.className = 'w-5 h-5 text-slate-400 shrink-0';
          row.appendChild(icon);

          const info = document.createElement('div');
          info.className = 'flex-1 min-w-0';
          const label = document.createElement('p');
          label.className = 'font-medium text-sm truncate';
          label.textContent = s.device_label || 'Неизвестное устройство';
          const since = document.createElement('p');
          since.className = 'text-slate-500 text-xs';
          since.textContent = 'С ' + new Date(s.created_at).toLocaleDateString();
          info.appendChild(label);
          info.appendChild(since);
          row.appendChild(info);

          if (s.is_current) {
            const badge = document.createElement('span');
            badge.className = 'text-[11px] px-2.5 py-1 rounded-full font-semibold bg-emerald-500/10 text-emerald-400 shrink-0';
            badge.textContent = 'Это устройство';
            row.appendChild(badge);
          } else {
            const btn = document.createElement('button');
            btn.dataset.act = 'settingsRevokeSession';
            btn.dataset.arg = String(s.id);
            btn.dataset.evt = 'click';
            btn.className = 'text-xs font-medium text-red-400 hover:text-red-300 shrink-0';
            btn.textContent = 'Завершить';
            row.appendChild(btn);
          }
          listEl.appendChild(row);
        }
        lucide.createIcons();
      } catch (e) {
        listEl.textContent = '';
        const errEl = document.createElement('div');
        errEl.className = 'p-5 text-sm text-red-400';
        errEl.textContent = 'Не удалось загрузить список сессий';
        listEl.appendChild(errEl);
      }
    }

    async function settingsRevokeSession(sessionId) {
      try {
        const res = await fetch(`${API}/users/me/sessions/${sessionId}/revoke`, {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${token}` }
        });
        if (!res.ok) throw new Error();
        settingsLoadSessions();
      } catch (e) {
        alert('Не удалось завершить сессию');
      }
    }

    async function settingsLogoutEverywhere() {
      const ok = confirm('Все остальные устройства будут разлогинены. Это устройство останется в системе. Продолжить?');
      if (!ok) return;
      const btn = document.getElementById('settingsLogoutAllBtn');
      btn.disabled = true;
      btn.textContent = 'Выходим…';
      try {
        const res = await fetch(`${API}/users/me/sessions/revoke-all`, {
          method: 'POST',
          headers: { 'Authorization': `Bearer ${token}` }
        });
        if (!res.ok) throw new Error();
        settingsLoadSessions();
      } catch (e) {
        alert('Не удалось выйти на других устройствах');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Выйти везде';
      }
    }

    // ---- Удаление аккаунта ----
    function settingsOpenDeleteAccount() {
      document.getElementById('deleteAccountPassword').value = '';
      document.getElementById('deleteAccountError').classList.add('hidden');
      document.getElementById('deleteAccountModal').classList.remove('hidden');
    }

    function settingsCloseDeleteAccount() {
      document.getElementById('deleteAccountModal').classList.add('hidden');
    }

    async function settingsConfirmDeleteAccount() {
      const password = document.getElementById('deleteAccountPassword').value;
      const errEl = document.getElementById('deleteAccountError');
      const btn = document.getElementById('deleteAccountConfirmBtn');
      errEl.classList.add('hidden');

      if (!password) {
        errEl.textContent = 'Введите пароль.';
        errEl.classList.remove('hidden');
        return;
      }

      btn.disabled = true;
      btn.textContent = 'Удаляем…';
      try {
        const res = await fetch(`${API}/users/me`, {
          method: 'DELETE',
          headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
          body: JSON.stringify({ password })
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Не удалось удалить аккаунт');
        }
        // Аккаунта больше нет — тот же путь, что и у обычного logout()
        // (плюс закрываем панель настроек), дёргать DELETE ещё раз не нужно.
        clearToken();
        if (socket) socket.close();
        closeSettings();
        document.getElementById('loginModal').classList.remove('hidden');
      } catch (e) {
        errEl.textContent = e.message || 'Не удалось удалить аккаунт';
        errEl.classList.remove('hidden');
      } finally {
        btn.disabled = false;
        btn.textContent = 'Удалить';
      }
    }

    // Смена username (пункт 4 макета). Живая проверка формата/доступности с
    // debounce, как описано в aethra-design-description.md — те же правила,
    // что и при регистрации (3–32 символа, [a-zA-Z0-9_]).
    let settingsUsernameDebounce = null;
    let settingsUsernameCheckedValue = null; // последнее значение, подтверждённое сервером как свободное

    function onSettingsUsernameInput() {
      const input = document.getElementById('settingsUsernameInput');
      const icon = document.getElementById('settingsUsernameStatusIcon');
      const hint = document.getElementById('settingsUsernameHint');
      const saveBtn = document.getElementById('settingsUsernameSaveBtn');
      const value = input.value.trim();

      saveBtn.disabled = true;
      settingsUsernameCheckedValue = null;
      clearTimeout(settingsUsernameDebounce);

      if (!value || value === currentUserProfile?.username) {
        icon.textContent = '';
        hint.textContent = '3–20 символов: латиница, цифры, «_».';
        hint.className = 'text-xs text-slate-500 mb-3';
        return;
      }

      if (!/^[a-zA-Z0-9_]{3,32}$/.test(value)) {
        setLucideIcon(icon, 'x', 'w-4 h-4 text-red-400');
        hint.textContent = 'Только латиница, цифры и «_», от 3 до 32 символов.';
        hint.className = 'text-xs text-red-400 mb-3';
        lucide.createIcons();
        return;
      }

      setLucideIcon(icon, 'loader-2', 'w-4 h-4 text-slate-500 animate-spin');
      hint.textContent = 'Проверяем доступность…';
      hint.className = 'text-xs text-slate-500 mb-3';
      lucide.createIcons();

      settingsUsernameDebounce = setTimeout(async () => {
        try {
          const res = await fetch(`${API}/users/username-available/${encodeURIComponent(value)}`, {
            headers: { 'Authorization': `Bearer ${token}` }
          });
          const data = await res.json();
          // Пользователь мог продолжить печатать, пока ждали ответ — не
          // применяем устаревший результат к другому значению поля.
          if (input.value.trim() !== value) return;

          if (data.available) {
            setLucideIcon(icon, 'check', 'w-4 h-4 text-emerald-400');
            hint.textContent = 'Username свободен.';
            hint.className = 'text-xs text-emerald-400 mb-3';
            settingsUsernameCheckedValue = value;
            saveBtn.disabled = false;
          } else {
            setLucideIcon(icon, 'x', 'w-4 h-4 text-red-400');
            hint.textContent = data.reason === 'taken' ? 'Этот username уже занят.' : 'Username недоступен.';
            hint.className = 'text-xs text-red-400 mb-3';
          }
        } catch (e) {
          setLucideIcon(icon, 'x', 'w-4 h-4 text-red-400');
          hint.textContent = 'Не удалось проверить доступность. Проверьте соединение.';
          hint.className = 'text-xs text-red-400 mb-3';
        }
        lucide.createIcons();
      }, 400);
    }

    async function settingsSaveUsername() {
      const input = document.getElementById('settingsUsernameInput');
      const value = input.value.trim();
      if (value !== settingsUsernameCheckedValue) return; // защита от гонки: сохраняем только подтверждённое значение

      const saveBtn = document.getElementById('settingsUsernameSaveBtn');
      saveBtn.disabled = true;
      saveBtn.textContent = 'Сохраняем…';
      try {
        const res = await fetch(`${API}/users/me/username`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
          body: JSON.stringify({ username: value })
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Не удалось сохранить username');
        }
        currentUserProfile = await res.json();
        document.getElementById('settingsUsername').textContent = `@${currentUserProfile.username}`;
        document.getElementById('settingsUsernameHint').textContent = 'Username обновлён.';
        document.getElementById('settingsUsernameHint').className = 'text-xs text-emerald-400 mb-3';
        document.getElementById('settingsUsernameStatusIcon').textContent = '';
        settingsUsernameCheckedValue = null;
        // Профиль в шапке/модалках тоже показывает username — обновим и его.
        const profileUsernameEl = document.getElementById('profileUsername');
        if (profileUsernameEl) profileUsernameEl.textContent = `@${currentUserProfile.username}`;
      } catch (e) {
        alert(e.message || 'Не удалось сохранить username');
        saveBtn.disabled = false;
      } finally {
        saveBtn.textContent = 'Сохранить';
      }
    }

    // "Показать recovery-фразу" честно невозможен (сервер не хранит фразу в
    // открытом виде) — единственное реальное действие тут: сбросить и
    // сгенерировать новую, как и в promptRecoveryPhrase() выше.
    async function settingsResetRecovery() {
      const ok = confirm(
        'Вся история переписки на всех устройствах станет недоступна навсегда. ' +
        'Продолжить только если вы уверены. Продолжить?'
      );
      if (!ok) return;
      closeSettings();
      try {
        await resetRecoveryDiscardingHistory();
      } catch (e) {
        alert(e.message || 'Не удалось сбросить recovery-фразу');
      }
    }

    // Показываем кнопку миграции, если нет MLS Group ID
    function updateMigrateButton() {
      const migrateBtn = document.getElementById('migrateBtn');
      if (migrateBtn) {
        migrateBtn.classList.toggle('hidden', !!selectedMlsGroupId);
      }
    }

