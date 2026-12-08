/**
 * Browser E2E smoke for Aethra (manual/local harness, not CI).
 *
 * Requires: running server on BASE, Redis for rate limits, Chromium.
 * Covers: 3-user group, F5, encrypted image, reactions, pins, TTL badge,
 * second device via recovery phrase, live MLS message on device 2, forward
 * with media re-upload, empty-bubble guard, kick/leave and group state after F5.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const BASE = process.env.AETHRA_E2E_BASE || 'http://127.0.0.1:8011';
const SUFFIX = Date.now().toString(36).slice(-6);
const PASSWORD = `E2e-Strong-${SUFFIX}-Aa1!`;
const MEDIA_PATH = path.join(os.tmpdir(), 'aethra-e2e', `tiny-${SUFFIX}.png`);

const results = [];
function step(name, ok = true, detail = '') {
  results.push({ name, ok, detail });
  console.log(`${ok ? '✅' : '❌'} ${name}${detail ? ` — ${detail}` : ''}`);
}

const pageErrors = [];
const consoleLogs = [];
const mediaGets = {}; // tag -> number of GET /api/media/* requests
function wire(page, tag) {
  page.on('pageerror', (e) => {
    pageErrors.push(`[${tag}] ${e.message}`);
    console.log(`[${tag}] pageerror:`, e.message);
  });
  page.on('console', (m) => consoleLogs.push(`[${tag}] ${m.text()}`));
  page.on('request', (req) => {
    if (req.method() === 'GET' && /\/api\/media\//.test(req.url())) {
      mediaGets[tag] = (mediaGets[tag] || 0) + 1;
    }
  });
}

async function register(page, username) {
  await page.goto(BASE + '/');
  await page.waitForSelector('#loginModal', { state: 'visible' });
  await page.click('#tabRegisterBtn');
  await page.fill('#username', username);
  await page.fill('#password', PASSWORD);
  await page.fill('#passwordConfirm', PASSWORD);
  await page.click('#authSubmitBtn');
  const recovery = page.locator('#recoveryPhraseModal');
  await recovery.waitFor({ state: 'visible', timeout: 30000 }).catch(() => {});
  let mnemonic = '';
  if (await recovery.isVisible()) {
    mnemonic = await page.$$eval('#recoveryPhraseWords > div', (els) =>
      els.map((e) => e.textContent.replace(/^\s*\d+\.\s*/, '').trim()).join(' ')
    );
    await page.check('#recoveryPhraseSavedCheckbox');
    await page.click('#recoveryPhraseConfirmBtn');
  }
  await page.waitForSelector('#loginModal', { state: 'hidden' });
  await page.waitForSelector('#cryptoBootOverlay', { state: 'hidden' });
  await page.waitForTimeout(800);
  return mnemonic;
}

async function login(page, username, mnemonic) {
  await page.goto(BASE + '/');
  await page.waitForSelector('#loginModal', { state: 'visible' });
  await page.fill('#username', username);
  await page.fill('#password', PASSWORD);
  await page.click('#authSubmitBtn');
  const recInput = page.locator('#recoveryInputModal');
  await recInput.waitFor({ state: 'visible', timeout: 30000 }).catch(() => {});
  if (await recInput.isVisible()) {
    await page.fill('#recoveryInputPhrase', mnemonic);
    await page.click('#recoveryInputSubmitBtn');
  }
  await page.waitForSelector('#loginModal', { state: 'hidden' });
  await page.waitForSelector('#cryptoBootOverlay', { state: 'hidden' }).catch(() => {});
  await page.waitForTimeout(800);
}

async function waitForChat(page, name) {
  await page.waitForFunction(
    (n) => [...document.querySelectorAll('#chatList .chat-item')].some((el) => el.textContent.includes(n)),
    name,
    { timeout: 30000 }
  );
}

async function openChat(page, name) {
  await waitForChat(page, name);
  await page.locator('#chatList .chat-item', { hasText: name }).first().click();
  await page.waitForFunction(() => !document.getElementById('chatActivePanel').classList.contains('hidden'));
  await page.waitForTimeout(300);
}

// Быстрые переключения чатов могут гоняться: дождаться, что открыт нужный чат
// и async-рендер истории стабилизировался.
async function settleChat(page, name) {
  await openChat(page, name);
  await page.waitForFunction(
    (n) => (document.getElementById('chatName')?.textContent || '').trim() === n,
    name,
    { timeout: 20000 }
  );
  await page.waitForTimeout(1200);
}

async function sendText(page, text) {
  await page.fill('#messageInput', text);
  await page.click('[data-act="sendMessage"][data-evt="click"]');
}

async function waitForText(page, text) {
  await page.waitForFunction(
    (t) => document.getElementById('messagesContainer').textContent.includes(t),
    text,
    { timeout: 25000 }
  );
}

async function createChat(page, username) {
  await page.click('#sidebar [data-act="showNewChatModal"]');
  await page.fill('#newParticipantUsername', username);
  await page.waitForFunction(() => {
    const b = document.getElementById('newChatCreateBtn');
    return b && !b.disabled;
  }, { timeout: 20000 });
  await page.click('#newChatCreateBtn');
  await page.waitForSelector('#newChatModal', { state: 'hidden', timeout: 30000 });
}

async function openContextMenu(page, locator) {
  await locator.click({ button: 'right' });
  await page.waitForFunction(() => {
    const m = document.getElementById('contextMenu');
    return m && getComputedStyle(m).display !== 'none';
  });
}

async function waitForHydratedMedia(page, timeout = 30000) {
  await page.waitForFunction(() => {
    const el = document.querySelector('.media-frame [data-media-full]');
    return !!el && el.src.startsWith('blob:') && !el.classList.contains('opacity-0');
  }, null, { timeout });
}

(async () => {
  fs.mkdirSync(path.dirname(MEDIA_PATH), { recursive: true });
  fs.writeFileSync(
    MEDIA_PATH,
    Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
      'base64'
    )
  );

  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_PATH || '/usr/bin/chromium',
    args: ['--no-sandbox'],
  });
  const viewport = { width: 1280, height: 900 };
  const makeUser = async (tag) => {
    const ctx = await browser.newContext({ viewport });
    const page = await ctx.newPage();
    wire(page, tag);
    const username = `${tag}_${SUFFIX}`;
    const mnemonic = await register(page, username);
    return { ctx, page, username, mnemonic };
  };

  try {
    // ---- accounts ----
    const alice = await makeUser('alice');
    const bob = await makeUser('bob');
    const carol = await makeUser('carol');
    step('register 3 users');

    // ---- group of 3 ----
    const groupName = `E2E Team ${SUFFIX}`;
    await alice.page.click('#sidebar [data-act="showNewChatModal"]');
    await alice.page.click('#ncTabGroup');
    for (const u of [bob.username, carol.username]) {
      await alice.page.fill('#newParticipantUsername', u);
      const add = alice.page.locator('[data-act="addResolvedToGroup"]');
      await add.waitFor({ state: 'visible', timeout: 15000 });
      await add.click();
    }
    await alice.page.fill('#newGroupName', groupName);
    await alice.page.click('#newChatCreateBtn');
    await alice.page.waitForSelector('#newChatModal', { state: 'hidden', timeout: 30000 });
    await waitForChat(alice.page, groupName);
    step('create 3-member group');

    await waitForChat(bob.page, groupName);
    await waitForChat(carol.page, groupName);
    step('group delivered to both members');

    await openChat(alice.page, groupName);
    await openChat(bob.page, groupName);
    await openChat(carol.page, groupName);

    // ---- text message ----
    const hello = `hello group ${SUFFIX}`;
    await sendText(alice.page, hello);
    await waitForText(bob.page, hello);
    await waitForText(carol.page, hello);
    step('group message decrypted on both peers');

    // ---- F5 ----
    await bob.page.reload();
    await bob.page.waitForSelector('#loginModal', { state: 'hidden' });
    await bob.page.waitForSelector('#cryptoBootOverlay', { state: 'hidden' }).catch(() => {});
    await openChat(bob.page, groupName);
    await waitForText(bob.page, hello);
    step('group history after F5');

    // ---- media ----
    await alice.page.setInputFiles('#attachFileInput', MEDIA_PATH);
    await alice.page.waitForSelector('#attachPreviewStrip:not(.hidden)');
    await alice.page.click('[data-act="sendMessage"][data-evt="click"]');
    await waitForHydratedMedia(bob.page);
    step('encrypted image uploaded, downloaded and decrypted by peer');

    // Full re-render (same chat re-opened) must not re-download/re-decrypt media.
    const oldMediaFrame = await alice.page.$('.media-frame');
    const getsBefore = mediaGets.alice || 0;
    await alice.page.locator('#chatList .chat-item', { hasText: groupName }).first().click();
    await alice.page.waitForFunction((el) => el && !el.isConnected, oldMediaFrame, { timeout: 15000 });
    await waitForHydratedMedia(alice.page);
    await alice.page.waitForTimeout(500);
    const getsAfter = mediaGets.alice || 0;
    step('decrypted media cached across re-render', getsAfter === getsBefore, `media GET ${getsBefore}→${getsAfter}`);

    // After F5 the in-memory cache is gone: media must re-download and decrypt.
    await bob.page.reload();
    await bob.page.waitForSelector('#loginModal', { state: 'hidden' });
    await bob.page.waitForSelector('#cryptoBootOverlay', { state: 'hidden' }).catch(() => {});
    await openChat(bob.page, groupName);
    await waitForHydratedMedia(bob.page);
    step('media re-hydrates after F5');

    // ---- reaction ----
    const mediaBubble = alice.page.locator('[data-message-id]').filter({ has: alice.page.locator('.media-frame') }).last();
    await openContextMenu(alice.page, mediaBubble.locator('.media-frame'));
    await alice.page.click('.reaction-emoji-btn[data-arg="👍"]');
    for (const [tag, page] of [['alice', alice.page], ['bob', bob.page]]) {
      await page.waitForFunction(() => !!document.querySelector('.msg-reactions .msg-reaction-chip'), null, { timeout: 15000 });
      step(`reaction rendered for ${tag}`);
    }
    const meFlags = await Promise.all(
      [alice.page, bob.page].map((p) => p.$$eval('.msg-reaction-chip.me', (els) => els.length))
    );
    step('reaction me-flag is per viewer', meFlags[0] === 1 && meFlags[1] === 0, `alice=${meFlags[0]} bob=${meFlags[1]}`);

    // Picker highlights the emoji I already reacted with.
    await openContextMenu(alice.page, mediaBubble.locator('.media-frame'));
    await alice.page.waitForSelector('.reaction-emoji-btn.active[data-arg="👍"]', { timeout: 10000 });
    step('picker highlights my existing reaction');
    await alice.page.keyboard.press('Escape');

    // Removing via the chip must disappear for the peer over WS.
    await alice.page.locator('.msg-reactions .msg-reaction-chip').first().click();
    await bob.page.waitForFunction(() => !document.querySelector('.msg-reactions .msg-reaction-chip'), null, { timeout: 15000 });
    step('reaction removal WS-synced to peer');

    // ---- pin / unpin ----
    const textBubble = alice.page.locator('[data-message-id]', { hasText: hello }).first();
    await openContextMenu(alice.page, textBubble.locator('.bubble-me, .bubble-other').first());
    await alice.page.click('#pinBtn');
    await alice.page.waitForSelector('#pinsBar:not(.hidden) .pin-chip');
    const pinText = await alice.page.textContent('#pinsBar .pin-chip');
    step('pin appears in pins bar with preview', pinText.includes(hello.slice(0, 10)), pinText.trim());
    await alice.page.click('[data-act="unpinMessageFromBar"]');
    await alice.page.waitForFunction(() => document.getElementById('pinsBar').classList.contains('hidden'));
    step('unpin via pins bar');

    // ---- disappearing TTL badge ----
    await alice.page.selectOption('#disappearSelect', '30');
    await sendText(alice.page, `ttl message ${SUFFIX}`);
    await alice.page.waitForSelector('[data-expires-at]', { timeout: 10000 });
    step('disappearing message shows TTL badge');
    await alice.page.selectOption('#disappearSelect', '0');

    // ---- second device for Bob (recovery phrase) ----
    const bob2ctx = await browser.newContext({ viewport });
    const bob2 = await bob2ctx.newPage();
    wire(bob2, 'bob2');
    assert.ok(bob.mnemonic, 'bob recovery mnemonic captured');
    await login(bob2, bob.username, bob.mnemonic);
    await openChat(bob2, groupName);
    await waitForText(bob2, hello);
    step('second device: history readable after recovery login');

    const live = `live two devices ${SUFFIX}`;
    await sendText(alice.page, live);
    await waitForText(bob.page, live);
    await waitForText(bob2, live);
    step('second device: live message decrypted');

    // ---- DM + forward (media re-upload) ----
    await createChat(alice.page, carol.username);
    await openChat(alice.page, carol.username);
    await openChat(carol.page, alice.username);

    await openChat(alice.page, groupName);
    const mediaBubble2 = alice.page.locator('[data-message-id]').filter({ has: alice.page.locator('.media-frame') }).last();
    await openContextMenu(alice.page, mediaBubble2.locator('.media-frame'));
    await alice.page.click('[data-act="forwardMessage"]');
    await alice.page.waitForSelector('#forwardModal:not(.hidden)');
    await alice.page.locator('#forwardChatList [data-act="forwardToChat"]', { hasText: carol.username }).first().click();
    await alice.page.waitForFunction(() => document.getElementById('forwardModal').classList.contains('hidden'), null, { timeout: 30000 });

    await openChat(carol.page, alice.username);
    await waitForHydratedMedia(carol.page);
    const forwardedLabel = await carol.page.locator('.forwarded-label').count();
    step('forwarded media re-encrypted, re-uploaded and decrypted in target chat', forwardedLabel > 0);

    // ---- forward to channel ----
    const channelName = `E2E Channel ${SUFFIX}`;
    await alice.page.click('#sidebar [data-act="showNewChatModal"]');
    await alice.page.click('#ncTabChannel');
    await alice.page.fill('#newChannelName', channelName);
    await alice.page.click('#newChatCreateBtn');
    await alice.page.waitForSelector('#newChatModal', { state: 'hidden', timeout: 30000 });
    await waitForChat(alice.page, channelName);
    await settleChat(alice.page, channelName);
    step('create channel');

    await settleChat(alice.page, groupName);
    await waitForText(alice.page, hello);
    const helloBubble = alice.page.locator('[data-message-id]', { hasText: hello }).first();
    await openContextMenu(alice.page, helloBubble.locator('.bubble-me, .bubble-other').first());
    await alice.page.click('[data-act="forwardMessage"]');
    await alice.page.waitForSelector('#forwardModal:not(.hidden)');
    await alice.page
      .locator('#forwardChatList [data-act="forwardToChat"]', { hasText: channelName })
      .first()
      .click();
    await alice.page.waitForFunction(
      () => document.getElementById('forwardModal').classList.contains('hidden'),
      null,
      { timeout: 30000 }
    );

    await openChat(alice.page, channelName);
    await waitForText(alice.page, hello);
    const chanFwdLabel = await alice.page.locator('.forwarded-label').count();
    step('forward to channel delivered and readable', chanFwdLabel > 0);

    // ---- empty bubbles ----
    const emptyBubbles = await alice.page.$$eval('#messagesContainer [data-message-id] .bubble-me, #messagesContainer [data-message-id] .bubble-other', (els) =>
      els.filter((e) => {
        const clone = e.cloneNode(true);
        clone.querySelectorAll('.bubble-time, .msg-reactions, .pin-badge').forEach((x) => x.remove());
        return !clone.textContent.trim() && !clone.querySelector('img, video, audio');
      }).length
    );
    step('no empty bubbles in rendered chat', emptyBubbles === 0, `count=${emptyBubbles}`);

    // ---- kick from a second device (leaf registry) / leave / F5 ----
    for (const p of [alice.page, bob.page, carol.page, bob2]) {
      p.on('dialog', (d) => d.accept().catch(() => {}));
    }

    // Alice promotes Bob so Bob's second device (never added Carol) can kick.
    await openChat(alice.page, groupName);
    await alice.page.click('#chatActivePanel [data-act="openCurrentChatPeerProfile"]');
    await alice.page.waitForSelector('#groupInfoModal:not(.hidden)', { timeout: 15000 });
    const bobRow = alice.page.locator('#groupInfoMembers > div', { hasText: bob.username }).first();
    await bobRow.locator('[data-act="setGroupMemberRole"][data-arg2="admin"]').click();
    await bobRow.locator('[data-act="setGroupMemberRole"][data-arg2="member"]').waitFor({ timeout: 15000 });
    await alice.page.click('#groupInfoModal [data-act="hideGroupInfoModal"]');

    await bob2.reload();
    await bob2.waitForSelector('#loginModal', { state: 'hidden' });
    await bob2.waitForSelector('#cryptoBootOverlay', { state: 'hidden' }).catch(() => {});
    await openChat(bob2, groupName);
    await bob2.click('#chatActivePanel [data-act="openCurrentChatPeerProfile"]');
    await bob2.waitForSelector('#groupInfoModal:not(.hidden)', { timeout: 15000 });
    await bob2
      .locator('#groupInfoMembers > div', { hasText: carol.username })
      .first()
      .locator('[data-act="kickGroupMember"]')
      .click();
    await carol.page.waitForFunction(
      (n) => ![...document.querySelectorAll('#chatList .chat-item')].some((el) => el.textContent.includes(n)),
      groupName,
      { timeout: 30000 }
    );
    step('kick from second device: removed member loses the group');
    step(
      'kick from second device: MLS Remove commit relayed (server leaf registry)',
      consoleLogs.some((l) => l.startsWith('[bob2]') && l.includes('MLS Remove commit'))
    );

    await bob2.click('#groupInfoModal [data-act="hideGroupInfoModal"]');
    const afterKick = `after kick ${SUFFIX}`;
    await sendText(alice.page, afterKick);
    await waitForText(bob2, afterKick);
    await waitForText(bob.page, afterKick);
    step('kick: remaining members decrypt in the new MLS epoch');

    // Leave from the second device too: self-Remove uses the same registry.
    await bob2.click('#chatActivePanel [data-act="openCurrentChatPeerProfile"]');
    await bob2.waitForSelector('#groupInfoModal:not(.hidden)', { timeout: 15000 });
    await bob2.click('#groupLeaveBtn');
    await bob2.waitForFunction(
      (n) => ![...document.querySelectorAll('#chatList .chat-item')].some((el) => el.textContent.includes(n)),
      groupName,
      { timeout: 30000 }
    );
    step('leave from second device');

    const afterLeave = `after leave ${SUFFIX}`;
    await sendText(alice.page, afterLeave);
    await waitForText(alice.page, afterLeave);

    await alice.page.reload();
    await alice.page.waitForSelector('#loginModal', { state: 'hidden' });
    await alice.page.waitForSelector('#cryptoBootOverlay', { state: 'hidden' }).catch(() => {});
    await openChat(alice.page, groupName);
    await waitForText(alice.page, afterLeave);
    step('group state consistent after kick, leave and F5');
  } finally {
    await browser.close();
  }

  const unexpected = pageErrors.filter((e) => !/favicon/i.test(e));
  step('no uncaught page errors', unexpected.length === 0, unexpected.join(' | '));
  const failed = results.filter((r) => !r.ok);
  console.log(`\n${results.length - failed.length}/${results.length} steps passed`);
  process.exit(failed.length ? 1 : 0);
})().catch((e) => {
  console.error('FATAL', e);
  process.exit(1);
});
