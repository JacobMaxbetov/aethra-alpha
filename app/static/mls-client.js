// ==================== GenixMLS — реальный E2EE через OpenMLS (WASM) ====================
//
// Сервер НИКОГДА не видит plaintext и не держит ключевой материал. Всё, что
// уходит на backend — это непрозрачные base64-блобы (KeyPackage, Welcome,
// RatchetTree, Commit, зашифрованные application-сообщения). Вся криптография
// (создание группы, добавление участников, шифрование/расшифровка) выполняется
// здесь, в браузере, через app/static/openmls_wasm.js + openmls_wasm_bg.wasm.
//
// WASM persist (Sprint D+): Provider.export_storage / import_storage +
// Identity.export_keypair / Identity.import + Group.load.
// Если app.js передал wrap/unwrap (AES из account ECDH) — snapshot в IndexedDB
// (DB aethra_mls). После F5: restore → Group.load → liveReady=true.
// Epoch/ratchet сдвигаются на каждом encrypt/process/commit — schedulePersist
// (debounce ~400ms) пишет storage, иначе после F5 live-эпоха рассинхронизируется.
// Fallback без API или без wrap: history-key + envelopes (как a0.2.1).
//
// Отдельно: новый участник группы математически НЕ может расшифровать сообщения,
// отправленные до того, как он был добавлен (forward secrecy) — это осознанное
// свойство протокола MLS, а не баг.

import init, { Provider, Identity, Group, KeyPackage, RatchetTree } from '/static/openmls_wasm.js';

// Security fix (issue C, audit): раньше WASM-бинарник, от которого зависит вся
// E2EE-криптография, отдавался статикой вообще без проверки целостности —
// обычный <script integrity="sha384-..."> (SRI) тут неприменим, потому что файл
// грузится через fetch()/instantiateStreaming(), а не через <script>/<link>.
// Поэтому считаем SHA-256 полученных байт вручную и сверяем с зафиксированным
// хешем именно того билда, что был проверен/задеплоен. Если прокси/CDN/скомпрометированный
// static-хост подменит .wasm (например, чтобы утечь приватные ключи через
// модифицированный OpenMLS), инициализация упадёт вместо того, чтобы молча
// исполнить чужой код.
//
// ВАЖНО: при каждом обновлении openmls_wasm_bg.wasm (новый wasm-pack build)
// нужно пересчитать и обновить этот хеш:
//   sha256sum app/static/openmls_wasm_bg.wasm
const EXPECTED_WASM_SHA256 =
    "690c9c588a8c7db6a91bb3227ede3b38c48b22fcff19f2fb09d039a97b3f18f0";

async function _verifyWasmIntegrity(response) {
    const buf = await response.clone().arrayBuffer();
    const digest = await crypto.subtle.digest("SHA-256", buf);
    const hex = Array.from(new Uint8Array(digest))
        .map((b) => b.toString(16).padStart(2, "0"))
        .join("");
    if (hex !== EXPECTED_WASM_SHA256) {
        throw new Error(
            "WASM integrity check failed: openmls_wasm_bg.wasm не совпадает с " +
            "ожидаемым SHA-256. Файл мог быть подменён или устарел (пересобери " +
            "и обнови EXPECTED_WASM_SHA256 в mls-client.js). Инициализация MLS остановлена."
        );
    }
}

class GenixMLS {
    constructor() {
        this.provider = null;
        this.identity = null;
        this.groups = new Map();   // mls_group_id -> живой Group (в памяти текущей сессии)
        // true только если Group создана/вступлена в ЭТОЙ сессии (не «пустой» re-found после F5)
        // После WASM persist: true если Group.load из restored storage успешен
        this.liveReady = new Map();
        this.initialized = false;
        this._initPromise = null;
        // Sprint D+ persist (docs/WASM_PERSIST_PLAN.md)
        this._persistUserId = null;
        this._persistWrap = null;    // async (Uint8Array) => Uint8Array
        this._persistUnwrap = null;  // async (Uint8Array) => Uint8Array
        this._persistSupported = false;
        this._knownGroupIds = new Set();
        this._persistTimer = null;   // debounce schedulePersist
        this._persistPending = false;
        // mlsGroupId -> Map(userIdStr -> leafIndex) for propose_and_commit_remove
        this._leafByUser = new Map();
        // Serialize all Group mutations (encrypt/process/commit). Parallel
        // process_message on the same WASM Group → "recursive use / unsafe aliasing".
        this._groupLocks = new Map(); // mlsGroupId -> Promise chain
    }

    /** Run fn exclusively for this group (no concurrent WASM Group access). */
    async withGroupLock(mlsGroupId, fn) {
        const prev = this._groupLocks.get(mlsGroupId) || Promise.resolve();
        let release = () => {};
        const gate = new Promise((resolve) => { release = () => resolve(); });
        const next = prev.then(() => gate, () => gate);
        this._groupLocks.set(mlsGroupId, next);
        await prev.catch(() => {});
        try {
            return await fn();
        } finally {
            release();
            if (this._groupLocks.get(mlsGroupId) === next) {
                this._groupLocks.delete(mlsGroupId);
            }
        }
    }

    // ---------------- base64 <-> Uint8Array ----------------
    static toB64(bytes) {
        let binary = '';
        for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
        return btoa(binary);
    }

    static fromB64(b64) {
        const binary = atob(b64);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        return bytes;
    }

    // ---------------- инициализация ----------------
    /**
     * @param {string} displayName
     * @param {object} [opts]
     * @param {number|string} [opts.userId]
     * @param {(u8: Uint8Array) => Promise<Uint8Array>} [opts.wrap] encrypt before IDB
     * @param {(u8: Uint8Array) => Promise<Uint8Array>} [opts.unwrap] decrypt after IDB
     * @param {string[]} [opts.knownGroupIds] try Group.load after restore
     */
    async init(displayName, opts = {}) {
        if (this.initialized) return;
        if (this._initPromise) return this._initPromise;

        this._persistUserId = opts.userId != null ? String(opts.userId) : null;
        this._persistWrap = typeof opts.wrap === 'function' ? opts.wrap : null;
        this._persistUnwrap = typeof opts.unwrap === 'function' ? opts.unwrap : null;
        if (Array.isArray(opts.knownGroupIds)) {
            for (const id of opts.knownGroupIds) {
                if (id) this._knownGroupIds.add(String(id));
            }
        }

        this._initPromise = (async () => {
            // Делаем явный preflight за WASM-файлом и проверяем HTTP-статус ДО передачи
            // в WebAssembly.instantiateStreaming(). Без этого браузер получает
            // Content-Type: application/json от нашего 503/404 и кидает
            // «TypeError: unsupported MIME type application/json expected application/wasm»
            // — вместо понятного «файл не найден». init() из openmls_wasm.js принимает
            // Response напрямую и не делает повторный fetch, так что тело запроса
            // не тратится дважды.
            const wasmUrl = '/static/openmls_wasm_bg.wasm';
            const wasmResp = await fetch(wasmUrl);
            if (!wasmResp.ok) {
                let detail = `HTTP ${wasmResp.status}`;
                try { detail = (await wasmResp.json()).detail ?? detail; } catch (_) {}
                throw new Error(
                    `WASM binary недоступен (${detail}). ` +
                    `Собери бинарник: wasm-pack build --target web && ` +
                    `cp pkg/openmls_wasm_bg.wasm app/static/`
                );
            }
            await _verifyWasmIntegrity(wasmResp);
            await init(wasmResp); // Response с Content-Type: application/wasm уже загружен
            this.provider = new Provider();
            this._persistSupported = GenixMLS._detectPersistApi(this.provider);
            if (this._persistSupported) {
                console.log("💾 WASM persist API detected");
                const restored = await this._restoreFromIdb(displayName);
                if (!restored) {
                    this.identity = new Identity(this.provider, displayName || `user-${Date.now()}`);
                    await this._persistToIdb();
                }
            } else {
                this.identity = new Identity(this.provider, displayName || `user-${Date.now()}`);
            }
            this.initialized = true;
            console.log(
                "✅ GenixMLS: OpenMLS-WASM ready, Identity ok",
                `(persistApi=${this._persistSupported}, encryptedIdb=${!!(this._persistWrap && this._persistUnwrap)})`
            );
        })().catch(err => {
            // Сбрасываем промис, чтобы следующий вызов init() мог сделать новую попытку.
            // Без этого _initPromise навсегда остаётся реджекнутым промисом и любой retry
            // немедленно получает то же исключение, не доходя до fetch WASM-файла.
            this._initPromise = null;
            throw err;
        });

        return this._initPromise;
    }

    _assertReady() {
        if (!this.initialized) throw new Error("GenixMLS ещё не инициализирован — вызовите init()");
    }

    // ---------- Sprint D+ : WASM provider persist (feature-detect) ----------
    static _detectPersistApi(provider) {
        try {
            return typeof provider.export_storage === 'function'
                && typeof provider.import_storage === 'function';
        } catch (_) {
            return false;
        }
    }

    static _detectIdentityPersist() {
        try {
            return typeof Identity.import === 'function'
                && Identity.prototype
                && typeof Identity.prototype.export_keypair === 'function';
        } catch (_) {
            return false;
        }
    }

    static _detectGroupLoad() {
        try {
            return typeof Group.load === 'function';
        } catch (_) {
            return false;
        }
    }

    _idbKey(kind) {
        const uid = this._persistUserId || 'anon';
        return `mls_${kind}_u${uid}_v2`;
    }

    async _idbOpenMls() {
        return new Promise((resolve, reject) => {
            const req = indexedDB.open('aethra_mls', 1);
            req.onupgradeneeded = () => {
                const db = req.result;
                if (!db.objectStoreNames.contains('kv')) {
                    db.createObjectStore('kv');
                }
            };
            req.onsuccess = () => resolve(req.result);
            req.onerror = () => reject(req.error);
        });
    }

    async _idbGet(key) {
        const db = await this._idbOpenMls();
        return new Promise((resolve, reject) => {
            const tx = db.transaction('kv', 'readonly');
            const r = tx.objectStore('kv').get(key);
            r.onsuccess = () => resolve(r.result || null);
            r.onerror = () => reject(r.error);
        });
    }

    async _idbPut(key, value) {
        const db = await this._idbOpenMls();
        return new Promise((resolve, reject) => {
            const tx = db.transaction('kv', 'readwrite');
            tx.objectStore('kv').put(value, key);
            tx.oncomplete = () => resolve();
            tx.onerror = () => reject(tx.error);
        });
    }

    /**
     * Сохранить provider storage (+ identity export) в IndexedDB.
     * Без wrap — не пишем секреты на диск (только no-op + warn).
     */
    async _persistToIdb() {
        if (!this._persistSupported || !this.provider) return false;
        if (!this._persistWrap) {
            console.warn('GenixMLS persist: нет opts.wrap — blob не пишем (нужен account-key wrap из app.js)');
            return false;
        }
        try {
            const raw = this.provider.export_storage();
            const bytes = raw instanceof Uint8Array ? raw : new Uint8Array(raw);
            const wrapped = await this._persistWrap(bytes);
            await this._idbPut(this._idbKey('provider'), wrapped);

            if (GenixMLS._detectIdentityPersist() && this.identity) {
                const exp = this.identity.export_keypair();
                try {
                    const pub = exp.public_key instanceof Uint8Array ? exp.public_key : new Uint8Array(exp.public_key);
                    const priv = exp.private_key instanceof Uint8Array ? exp.private_key : new Uint8Array(exp.private_key);
                    const name = typeof exp.name === 'string' ? exp.name : 'user';
                    const payload = {
                        name,
                        public_key: GenixMLS.toB64(pub),
                        private_key: GenixMLS.toB64(priv),
                    };
                    const enc = new TextEncoder().encode(JSON.stringify(payload));
                    const wrappedId = await this._persistWrap(enc);
                    await this._idbPut(this._idbKey('identity'), wrappedId);
                } finally {
                    try { exp.free?.(); } catch (_) {}
                }
            }

            // всегда пишем список (в т.ч. пустой после dropGroup всех)
            await this._idbPut(
                this._idbKey('groups'),
                JSON.stringify([...this._knownGroupIds])
            );
            const leafObj = {};
            for (const [gid, m] of this._leafByUser) {
                leafObj[gid] = Object.fromEntries(m);
            }
            await this._idbPut(this._idbKey('leaves'), JSON.stringify(leafObj));
            console.log('💾 MLS provider state persisted', `(groups=${this._knownGroupIds.size})`);
            return true;
        } catch (e) {
            console.warn('GenixMLS _persistToIdb failed:', e);
            return false;
        }
    }

    /**
     * Debounced persist после encrypt / process / commit.
     * Без этого после F5 ratchet/epoch в IDB устаревает → live decrypt ломается.
     * flush=true — немедленная запись (logout, beforeunload).
     */
    schedulePersist({ flush = false } = {}) {
        if (!this._persistSupported || !this._persistWrap) return;
        this._persistPending = true;
        if (this._persistTimer) {
            clearTimeout(this._persistTimer);
            this._persistTimer = null;
        }
        const run = () => {
            this._persistTimer = null;
            if (!this._persistPending) return;
            this._persistPending = false;
            this._persistToIdb().catch(() => {});
        };
        if (flush) {
            run();
        } else {
            this._persistTimer = setTimeout(run, 400);
        }
    }

    /**
     * Восстановить storage + identity + live groups.
     * @returns {Promise<boolean>} true если identity восстановлена
     */
    async _restoreFromIdb(displayName) {
        if (!this._persistSupported || !this._persistUnwrap) return false;
        try {
            const wrapped = await this._idbGet(this._idbKey('provider'));
            if (!wrapped) return false;

            const raw = await this._persistUnwrap(
                wrapped instanceof Uint8Array ? wrapped : new Uint8Array(wrapped)
            );
            this.provider.import_storage(raw);

            if (GenixMLS._detectIdentityPersist()) {
                const wrappedId = await this._idbGet(this._idbKey('identity'));
                if (wrappedId) {
                    const plain = await this._persistUnwrap(
                        wrappedId instanceof Uint8Array ? wrappedId : new Uint8Array(wrappedId)
                    );
                    const payload = JSON.parse(new TextDecoder().decode(plain));
                    // Identity.import(provider, name, public_key, private_key) — см. openmls-wasm-patch
                    this.identity = Identity.import(
                        this.provider,
                        payload.name || displayName || 'user',
                        GenixMLS.fromB64(payload.public_key),
                        GenixMLS.fromB64(payload.private_key)
                    );
                }
            }
            if (!this.identity) {
                // storage мог восстановить signature keys, но без Identity.import
                // безопаснее новая identity (live groups всё равно через Group.load)
                this.identity = new Identity(this.provider, displayName || `user-${Date.now()}`);
            }

            // known groups list
            try {
                const graw = await this._idbGet(this._idbKey('groups'));
                if (typeof graw === 'string') {
                    for (const id of JSON.parse(graw)) this._knownGroupIds.add(String(id));
                }
            } catch (_) {}
            try {
                const lraw = await this._idbGet(this._idbKey('leaves'));
                if (typeof lraw === 'string') {
                    const obj = JSON.parse(lraw);
                    for (const [gid, m] of Object.entries(obj || {})) {
                        const map = new Map();
                        for (const [uid, leaf] of Object.entries(m || {})) {
                            map.set(String(uid), Number(leaf));
                        }
                        this._leafByUser.set(String(gid), map);
                    }
                }
            } catch (_) {}

            if (GenixMLS._detectGroupLoad()) {
                for (const gid of [...this._knownGroupIds]) {
                    try {
                        const g = Group.load(this.provider, gid);
                        this.groups.set(gid, g);
                        this.liveReady.set(gid, true);
                        console.log(`💾 Restored live MLS group ${gid}`);
                    } catch (e) {
                        console.warn(`Group.load(${gid}) failed — history-only until re-Welcome`, e);
                    }
                }
            }
            console.log('💾 MLS state restored from IndexedDB');
            return true;
        } catch (e) {
            console.warn('GenixMLS _restoreFromIdb failed, fresh identity:', e);
            return false;
        }
    }

    /** Запомнить group id и сбросить snapshot на диск (после create/join/add/…). */
    async rememberGroup(mlsGroupId) {
        if (!mlsGroupId) return;
        this._knownGroupIds.add(String(mlsGroupId));
        await this._persistToIdb();
    }

    /** Собственный KeyPackage для публикации на сервере (чтобы другие могли добавить вас в группу) */
    generateKeyPackage() {
        this._assertReady();
        const kp = this.identity.key_package(this.provider);
        const b64 = GenixMLS.toB64(kp.to_bytes());
        kp.free?.();
        return b64;
    }

    hasGroup(mlsGroupId) {
        return this.groups.has(mlsGroupId);
    }

    /** Основатель: завести MLS-группу локально.
     *  liveReady=true — только при создании чата в этой сессии.
     *  После F5 re-found без liveReady: Group есть, но live encrypt запрещён. */
    foundGroup(mlsGroupId, { liveReady = false } = {}) {
        this._assertReady();
        if (this.groups.has(mlsGroupId)) {
            if (liveReady) this.liveReady.set(mlsGroupId, true);
            return this.groups.get(mlsGroupId);
        }
        const group = Group.create_new(this.provider, this.identity, mlsGroupId);
        this.groups.set(mlsGroupId, group);
        this.liveReady.set(mlsGroupId, !!liveReady);
        const founderUid = this._persistUserId || 'self';
        this._setLeaf(mlsGroupId, founderUid, 0);
        console.log(`🌱 MLS-группа основана локально: ${mlsGroupId} (liveReady=${!!liveReady})`);
        if (liveReady) this.rememberGroup(mlsGroupId).catch(() => {});
        return group;
    }

    isLiveReady(mlsGroupId) {
        return !!(mlsGroupId && this.liveReady.get(mlsGroupId) && this.groups.has(mlsGroupId));
    }

    /** Новый участник: вступить в группу по присланным Welcome + RatchetTree */
    joinGroup(mlsGroupId, welcomeB64, ratchetTreeB64, { force = false } = {}) {
        this._assertReady();
        if (this.groups.has(mlsGroupId) && !force) return this.groups.get(mlsGroupId);

        // force: старый Group из прошлой сессии/неудачного join — выкидываем и вступаем заново.
        if (this.groups.has(mlsGroupId) && force) {
            try { this.groups.get(mlsGroupId).free?.(); } catch (_) {}
            this.groups.delete(mlsGroupId);
            this.liveReady.delete(mlsGroupId);
        }

        const welcomeBytes = GenixMLS.fromB64(welcomeB64);
        const treeBytes = GenixMLS.fromB64(ratchetTreeB64);
        const ratchetTree = RatchetTree.from_bytes(treeBytes);

        // ВАЖНО: Group.join(provider, welcome, ratchet_tree) принимает RatchetTree ПО ЗНАЧЕНИЮ
        // (см. сигнатуру в openmls_wasm.d.ts) — wasm-bindgen передаёт владение объектом внутрь
        // и обнуляет его внутренний указатель на стороне JS. Если после этого вызвать
        // ratchetTree.free() самим (как было раньше), это попытка освободить уже обнулённый
        // указатель — Rust кидает "null pointer passed to rust", и из-за этого УСПЕШНЫЙ join
        // ошибочно считался проваленным выше по стеку. Поэтому здесь НЕЛЬЗЯ звать free() сами —
        // владение уже передано, и wasm-bindgen освободит память сам.
        const group = Group.join(this.provider, welcomeBytes, ratchetTree);
        this.groups.set(mlsGroupId, group);
        this.liveReady.set(mlsGroupId, true);
        console.log(`🤝 Вступили в MLS-группу через Welcome: ${mlsGroupId}`);
        this.rememberGroup(mlsGroupId).catch(() => {});
        return group;
    }

    /** Убрать локальное состояние группы (перед re-Welcome / сменой Identity). */
    dropGroup(mlsGroupId) {
        const g = this.groups.get(mlsGroupId);
        if (g) {
            try { g.free?.(); } catch (_) {}
            this.groups.delete(mlsGroupId);
        }
        this.liveReady.delete(mlsGroupId);
        if (mlsGroupId) {
            this._knownGroupIds.delete(String(mlsGroupId));
            this._leafByUser.delete(String(mlsGroupId));
        }
        this.schedulePersist({ flush: true });
    }

    /**
     * Основатель/любой текущий член: добавить нового участника по его KeyPackage.
     * Возвращает {commit, welcome, ratchetTree} (все — base64), которые надо:
     *   - welcome+ratchetTree -> отправить НОВОМУ участнику через POST /mls/welcome
     *   - commit              -> разослать ОСТАЛЬНЫМ текущим участникам как message_type="commit"
     */

    _leafMap(mlsGroupId) {
        const gid = String(mlsGroupId);
        if (!this._leafByUser.has(gid)) this._leafByUser.set(gid, new Map());
        return this._leafByUser.get(gid);
    }

    _setLeaf(mlsGroupId, userId, leafIndex) {
        if (userId == null || leafIndex == null) return;
        this._leafMap(mlsGroupId).set(String(userId), Number(leafIndex));
    }

    getLeafIndex(mlsGroupId, userId) {
        if (!mlsGroupId || userId == null) return null;
        const v = this._leafMap(mlsGroupId).get(String(userId));
        return v == null || Number.isNaN(Number(v)) ? null : Number(v);
    }

    _nextLeafIndex(mlsGroupId) {
        // OpenMLS заполняет ПЕРВЫЙ свободный leaf (проверено эмпирически:
        // после Remove добавление переиспользует освободившийся индекс),
        // поэтому max+1 после кика дал бы неверный (чужой) leaf.
        const used = new Set();
        for (const v of this._leafMap(mlsGroupId).values()) {
            const n = Number(v);
            if (Number.isFinite(n) && n >= 0) used.add(n);
        }
        let i = 0;
        while (used.has(i)) i++;
        return i;
    }

    /** Заменить локальную карту leaf'ов (из серверного реестра после F5/на 2-м устройстве). */
    applyLeafMap(mlsGroupId, entries) {
        if (!mlsGroupId || !Array.isArray(entries)) return;
        const map = new Map();
        for (const e of entries) {
            const uid = Array.isArray(e) ? e[0] : e?.user_id;
            const leaf = Array.isArray(e) ? e[1] : e?.leaf_index;
            if (uid == null || leaf == null) continue;
            const n = Number(leaf);
            if (Number.isFinite(n) && n >= 0) map.set(String(uid), n);
        }
        this._leafByUser.set(String(mlsGroupId), map);
        this.schedulePersist();
    }

    /** Текущая карта leaf'ов (для отладки/слияния). */
    getLeafEntries(mlsGroupId) {
        return [...this._leafMap(mlsGroupId).entries()].map(([uid, leaf]) => ({
            user_id: Number(uid),
            leaf_index: Number(leaf),
        }));
    }

    /** Удалить участника из карты (после kick/leave, когда сервер уже почистил реестр). */
    forgetLeaf(mlsGroupId, userId) {
        if (!mlsGroupId || userId == null) return;
        const changed = this._leafMap(mlsGroupId).delete(String(userId));
        if (changed) this.schedulePersist();
    }

    /**
     * Безопасно ли делать Remove по этой карте? Все участники чата должны
     * иметь известный и уникальный leaf. Иначе propose_and_commit_remove
     * может удалить ЧУЖОГО участника (leaf переиспользуется после Remove).
     */
    canSafelyRemove(mlsGroupId, memberIds) {
        if (!mlsGroupId || !Array.isArray(memberIds) || !memberIds.length) return false;
        const m = this._leafMap(mlsGroupId);
        const seen = new Set();
        for (const uid of memberIds) {
            const v = m.get(String(uid));
            if (v == null || !Number.isFinite(Number(v))) return false;
            const n = Number(v);
            if (seen.has(n)) return false;
            seen.add(n);
        }
        return true;
    }

    /**
     * MLS Remove: userId (leaf from map) or explicit leaf index.
     * Returns { commit } base64 or null. Server ACL remains relay source of truth.
     */
    removeMember(mlsGroupId, userIdOrLeaf) {
        this._assertReady();
        if (typeof Group.prototype.propose_and_commit_remove !== 'function') {
            console.warn(
                "GenixMLS.removeMember: no propose_and_commit_remove in WASM — ACL kick only."
            );
            return null;
        }
        const group = this.groups.get(mlsGroupId);
        if (!group) throw new Error(`Группа ${mlsGroupId} не инициализирована локально`);

        let idx = this.getLeafIndex(mlsGroupId, userIdOrLeaf);
        let uid = userIdOrLeaf;
        if (idx == null && typeof userIdOrLeaf === 'number') {
            idx = userIdOrLeaf;
            uid = null;
        }
        if (idx == null || !Number.isFinite(idx) || idx < 0) {
            console.warn(`removeMember: нет leaf_index для ${userIdOrLeaf} в ${mlsGroupId}`);
            return null;
        }

        const msgs = group.propose_and_commit_remove(this.provider, this.identity, idx);
        group.merge_pending_commit(this.provider);

        if (uid != null) this._leafMap(mlsGroupId).delete(String(uid));
        else {
            const m = this._leafMap(mlsGroupId);
            for (const [k, v] of [...m.entries()]) {
                if (Number(v) === idx) m.delete(k);
            }
        }
        this.schedulePersist({ flush: true });

        let commitB64 = null;
        try {
            const c = msgs.commit;
            commitB64 = GenixMLS.toB64(c instanceof Uint8Array ? c : new Uint8Array(c));
        } catch (e) {
            console.warn("removeMember: read commit failed", e);
        }
        try { msgs.free?.(); } catch (_) {}
        return commitB64 ? { commit: commitB64 } : null;
    }


    /**
     * @param {string} mlsGroupId
     * @param {string} keyPackageB64
     * @param {string|number} [targetUserId] for leaf-map (Remove/kick)
     */
    addMember(mlsGroupId, keyPackageB64, targetUserId = null) {
        this._assertReady();
        const group = this.groups.get(mlsGroupId);
        if (!group) throw new Error(`Группа ${mlsGroupId} не инициализирована локально`);

        const kpBytes = GenixMLS.fromB64(keyPackageB64);
        const keyPackage = KeyPackage.from_bytes(kpBytes);

        const addMsgs = group.propose_and_commit_add(this.provider, this.identity, keyPackage);
        group.merge_pending_commit(this.provider);

        let leaf = null;
        if (targetUserId != null) {
            leaf = this._nextLeafIndex(mlsGroupId);
            this._setLeaf(mlsGroupId, targetUserId, leaf);
        }
        this.schedulePersist({ flush: true });

        const ratchetTree = group.export_ratchet_tree();

        const result = {
            commit: GenixMLS.toB64(addMsgs.commit),
            welcome: GenixMLS.toB64(addMsgs.welcome),
            ratchetTree: GenixMLS.toB64(ratchetTree.to_bytes()),
            leafIndex: leaf,
        };

        keyPackage.free?.();
        addMsgs.free?.();
        ratchetTree.free?.();

        return result;
    }


    /**
     * Экспортировать симметричный AES-ключ из текущего состояния MLS-группы.
     * Все участники с одинаковой эпохой группы получат ОДИНАКОВЫЙ ключ.
     * Используется для шифрования/расшифровки персистентной истории на сервере.
     * Возвращает CryptoKey (AES-GCM 256-bit), готовый для WebCrypto API.
     */
    async exportHistoryKey(mlsGroupId) {
        this._assertReady();
        const group = this.groups.get(mlsGroupId);
        if (!group) throw new Error(`Группа ${mlsGroupId} не инициализирована локально`);

        // export_key(provider, label, context, key_length_bytes)
        // label и context — произвольные строки/байты для domain separation
        const keyBytes = group.export_key(
            this.provider,
            "aethra-history-v1",
            new TextEncoder().encode("history"),
            32  // 256 бит
        );

        // extractable: true — чтобы можно было сохранить raw-байты в IndexedDB
        // и после reload страницы расшифровать history_payload тем же ключом
        // (MLS-эпоха после re-found/re-join другая, export_key дал бы другой материал).
        return crypto.subtle.importKey(
            "raw",
            keyBytes,
            { name: "AES-GCM" },
            true,
            ["encrypt", "decrypt"]
        );
    }

    /** Зашифровать application-сообщение для группы (async: group lock). */
    async encryptMessage(mlsGroupId, plaintext) {
        this._assertReady();
        return this.withGroupLock(mlsGroupId, async () => {
            const group = this.groups.get(mlsGroupId);
            if (!group) throw new Error(`Группа ${mlsGroupId} не инициализирована локально`);

            const bytes = new TextEncoder().encode(plaintext);
            const ciphertext = group.create_message(this.provider, this.identity, bytes);
            // ratchet step — без persist после F5 peer ciphertext не расшифруется live-путём
            this.schedulePersist();
            return GenixMLS.toB64(ciphertext);
        });
    }

    /**
     * Обработать входящее MLS-сообщение от другого участника — application ИЛИ commit.
     * Для "application" возвращает расшифрованный текст; для "commit"/"proposal" применяет
     * изменение к дереву группы и возвращает null (отображать нечего).
     * Никогда не вызывайте это для СВОИХ собственных сообщений — вы уже знаете их plaintext
     * и уже применили свой собственный commit через merge_pending_commit().
     * Async: serialized via withGroupLock (WASM Group is not re-entrant).
     */
    async processMessage(mlsGroupId, payloadB64, messageType) {
        this._assertReady();
        return this.withGroupLock(mlsGroupId, async () => {
            const group = this.groups.get(mlsGroupId);
            if (!group) throw new Error(`Группа ${mlsGroupId} не инициализирована локально`);

            const bytes = GenixMLS.fromB64(payloadB64);
            const result = group.process_message(this.provider, bytes);

            // application → ratchet; commit → epoch. Оба требуют durable snapshot.
            this.schedulePersist({ flush: messageType === 'commit' || messageType === 'proposal' });

            if (messageType === 'application') {
                return new TextDecoder().decode(result);
            }
            return null; // commit/proposal — текста для отображения нет
        });
    }

    /** Немедленный flush (beforeunload / logout). */
    async flushPersist() {
        if (this._persistTimer) {
            clearTimeout(this._persistTimer);
            this._persistTimer = null;
        }
        this._persistPending = false;
        return this._persistToIdb();
    }
}

/** @type {any} */ (window).aethraMLS = new GenixMLS();
