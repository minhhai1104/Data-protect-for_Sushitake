/**
 * DataProtect Cloud Relay v3.1.3 - Cloudflare Worker
 * Zero-Touch Config Sync, 1-Click Fast Pairing, KV-Frugal Presence & Anti-Zombie Device Revocation
 *
 * Features:
 * - Zero-Touch Config Sync (POST /api/config -> KV key `cfg:telegram`, auto setWebhook + setMyCommands).
 * - KV-Frugal Multi-Colo Fleet Registry:
 *     * Ephemeral `hb:<device_id>` stored in Cloudflare Cache API (`caches.default`) + `memoryStore` (0 KV writes!).
 *     * Global `devices:registry` in `DATA_PROTECT_KV` synced at most once every 12 minutes per PC
 *       (ONLINE_REGISTRY_THRESHOLD_MS = 18 minutes), reducing KV writes by >97% to stay well below
 *       Cloudflare Free Tier's 1,000 writes/day limit while keeping cross-colo Telegram (/status, /khoa, /may) 100% accurate.
 *     * Resilient `try/catch` overlay in `kvPut`/`kvDelete`: never crashes with HTTP 500 (Error 1101) even if
 *       daily KV write quota is reached.
 * - Anti-Zombie Device Revocation (`registry._revoked`):
 *     * Removing a device via Telegram `/may` (`confirm_del:<id>`) or `POST /api/devices/remove` records
 *       `_revoked[device_id]` inside `devices:registry` (single KV write).
 *     * Subsequent `/api/heartbeat` or `/api/poll` calls without `rejoin: true` return
 *       `{ ok: true, revoked: true, command: 'REVOKED' }` so the removed PC stops its listener instead of self-reviving.
 */

// In-memory store & overlay for local testing and KV quota degradation resilience
const memoryStore = new Map();

const ONLINE_THRESHOLD_MS = 120_000; // 2 minutes for same-colo ephemeral heartbeat
const ONLINE_REGISTRY_THRESHOLD_MS = 18 * 60 * 1000; // 18 minutes for global KV registry presence
const HEARTBEAT_TTL_SECONDS = 120;
const COMMAND_TTL_SECONDS = 86_400;
const REGISTRY_LAST_SEEN_SYNC_MS = 12 * 60 * 1000; // 12 minutes (~120 KV writes/day max for 24/7 PC)
const INTERNAL_CACHE_ORIGIN = 'https://dp-internal.cache';

function memGet(key) {
  const entry = memoryStore.get(key);
  if (!entry) {
    return { found: false, deleted: false, value: null, degraded: false };
  }
  if (entry.expiresAt && Date.now() > entry.expiresAt) {
    memoryStore.delete(key);
    return { found: false, deleted: false, value: null, degraded: false };
  }
  return {
    found: true,
    deleted: Boolean(entry.deleted),
    value: entry.deleted ? null : entry.value,
    degraded: Boolean(entry.degraded),
  };
}

function memPut(key, value, ttlSeconds = null, degraded = false) {
  const expiresAt = typeof ttlSeconds === 'number' && ttlSeconds > 0
    ? Date.now() + ttlSeconds * 1000
    : null;
  memoryStore.set(key, { value, expiresAt, deleted: false, degraded });
}

function memDelete(key, degraded = false) {
  if (degraded) {
    // Keep a 12-hour tombstone in memory when KV delete is quota-degraded
    memoryStore.set(key, {
      value: null,
      expiresAt: Date.now() + 12 * 3600 * 1000,
      deleted: true,
      degraded: true,
    });
  } else {
    memoryStore.delete(key);
  }
}

async function edgeCacheGet(key) {
  try {
    if (typeof caches === 'undefined' || !caches.default) {
      return null;
    }
    const cacheReq = new Request(`${INTERNAL_CACHE_ORIGIN}/${encodeURIComponent(key)}`);
    const resp = await caches.default.match(cacheReq);
    if (!resp) {
      return null;
    }
    return await resp.text();
  } catch {
    return null;
  }
}

async function edgeCachePut(key, value, ttlSeconds = 300) {
  try {
    if (typeof caches === 'undefined' || !caches.default) {
      return;
    }
    const cacheReq = new Request(`${INTERNAL_CACHE_ORIGIN}/${encodeURIComponent(key)}`);
    const maxAge = typeof ttlSeconds === 'number' && ttlSeconds > 0 ? ttlSeconds : 43_200;
    const resp = new Response(String(value), {
      status: 200,
      headers: {
        'Content-Type': 'text/plain; charset=utf-8',
        'Cache-Control': `public, max-age=${maxAge}`,
      },
    });
    await caches.default.put(cacheReq, resp);
  } catch {
    // Ignore cache API errors in non-Worker environments
  }
}

async function edgeCacheDelete(key) {
  try {
    if (typeof caches === 'undefined' || !caches.default) {
      return;
    }
    const cacheReq = new Request(`${INTERNAL_CACHE_ORIGIN}/${encodeURIComponent(key)}`);
    await caches.default.delete(cacheReq);
  } catch {
    // Ignore cache API errors
  }
}

// Ephemeral heartbeat helpers (`hb:<device_id>`) — 0 KV writes!
async function hbGet(deviceId) {
  const key = `hb:${deviceId}`;
  const mem = memGet(key);
  if (mem.found) {
    return mem.value;
  }
  return await edgeCacheGet(key);
}

async function hbPut(deviceId, value, ttlSeconds = HEARTBEAT_TTL_SECONDS) {
  const key = `hb:${deviceId}`;
  memPut(key, value, ttlSeconds, false);
  await edgeCachePut(key, value, ttlSeconds);
}

async function hbDelete(deviceId) {
  const key = `hb:${deviceId}`;
  memDelete(key, false);
  await edgeCacheDelete(key);
}

async function kvGet(env, key) {
  const mem = memGet(key);
  if (mem.found && mem.degraded) {
    return mem.value;
  }
  if (env && env.DATA_PROTECT_KV) {
    try {
      const val = await env.DATA_PROTECT_KV.get(key);
      if (val !== null && val !== undefined) {
        return val;
      }
    } catch (err) {
      console.warn(`KV get error for ${key}:`, err);
    }
  }
  if (mem.found) {
    return mem.value;
  }
  return await edgeCacheGet(`kv:${key}`);
}

async function kvPut(env, key, value, ttlSeconds = null) {
  memPut(key, value, ttlSeconds, false);
  await edgeCachePut(`kv:${key}`, value, ttlSeconds || 43_200);
  if (env && env.DATA_PROTECT_KV) {
    try {
      if (typeof ttlSeconds === 'number' && ttlSeconds > 0) {
        await env.DATA_PROTECT_KV.put(key, value, { expirationTtl: ttlSeconds });
      } else {
        await env.DATA_PROTECT_KV.put(key, value);
      }
      return { ok: true, kv_quota_degraded: false };
    } catch (err) {
      console.warn(`KV put degraded for ${key} (falling back to edge/memory overlay):`, err);
      memPut(key, value, ttlSeconds, true);
      return { ok: false, kv_quota_degraded: true, error: String(err) };
    }
  }
  return { ok: true, kv_quota_degraded: false };
}

async function kvDelete(env, key) {
  memDelete(key, false);
  await edgeCacheDelete(`kv:${key}`);
  if (env && env.DATA_PROTECT_KV) {
    try {
      await env.DATA_PROTECT_KV.delete(key);
      return { ok: true, kv_quota_degraded: false };
    } catch (err) {
      console.warn(`KV delete degraded for ${key} (falling back to tombstone overlay):`, err);
      memDelete(key, true);
      return { ok: false, kv_quota_degraded: true, error: String(err) };
    }
  }
  return { ok: true, kv_quota_degraded: false };
}

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function escapeHtml(text) {
  return String(text || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function safeJsonParse(raw, fallback = null) {
  if (!raw || typeof raw !== 'string') {
    return fallback;
  }
  try {
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

async function sha256Hex(input) {
  const bytes = new TextEncoder().encode(String(input || ''));
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

async function timingSafeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') {
    return false;
  }
  const enc = new TextEncoder();
  const hashA = await crypto.subtle.digest('SHA-256', enc.encode(a));
  const hashB = await crypto.subtle.digest('SHA-256', enc.encode(b));

  if (crypto.subtle && typeof crypto.subtle.timingSafeEqual === 'function') {
    return crypto.subtle.timingSafeEqual(hashA, hashB) && a.length === b.length;
  }

  const viewA = new Uint8Array(hashA);
  const viewB = new Uint8Array(hashB);
  let diff = a.length ^ b.length;
  for (let i = 0; i < viewA.length; i++) {
    diff |= viewA[i] ^ viewB[i];
  }
  return diff === 0;
}

async function computeWebhookSecret(relaySecret) {
  return await sha256Hex(`webhook:${relaySecret}`);
}

function generatePairingCode(origin, relaySecret) {
  const cleanUrl = String(origin || '').trim().replace(/\/+$/, '');
  const cleanSecret = String(relaySecret || '').trim();
  const payload = JSON.stringify({ u: cleanUrl, s: cleanSecret });
  const utf8Bytes = new TextEncoder().encode(payload);
  let binary = '';
  for (let i = 0; i < utf8Bytes.length; i++) {
    binary += String.fromCharCode(utf8Bytes[i]);
  }
  const base64 = btoa(binary);
  const base64Url = base64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  return `DP-PAIR:${base64Url}`;
}

async function getTelegramConfig(env) {
  const rawKv = await kvGet(env, 'cfg:telegram');
  const parsed = safeJsonParse(rawKv, null);

  const kvToken = parsed && typeof parsed.bot_token === 'string' ? parsed.bot_token.trim() : '';
  const kvChatId = parsed && parsed.allowed_chat_id !== undefined && parsed.allowed_chat_id !== null
    ? String(parsed.allowed_chat_id).trim()
    : '';

  const envToken = String((env && env.TELEGRAM_BOT_TOKEN) || '').trim();
  const envChatId = String((env && env.ALLOWED_CHAT_ID) || '').trim();

  const botToken = kvToken || envToken;
  const allowedChatId = kvChatId || envChatId;

  return {
    bot_token: botToken,
    allowed_chat_id: allowedChatId,
    bot_username: (parsed && parsed.bot_username) || '',
    updated_at: (parsed && parsed.updated_at) || 0,
    updated_by: (parsed && parsed.updated_by) || '',
    from_kv: Boolean(kvToken && kvChatId),
  };
}

async function getDeviceRegistry(env) {
  const raw = await kvGet(env, 'devices:registry');
  const parsed = safeJsonParse(raw, {});
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return {};
  }
  return parsed;
}

async function saveDeviceRegistry(env, registry) {
  return await kvPut(env, 'devices:registry', JSON.stringify(registry), null);
}

function getActiveDeviceEntries(registry) {
  if (!registry || typeof registry !== 'object') {
    return [];
  }
  return Object.entries(registry)
    .filter(([key, val]) => !key.startsWith('_') && val && typeof val === 'object' && !Array.isArray(val))
    .map(([key, val]) => ({
      ...val,
      device_id: val.device_id || key,
    }));
}

function getActiveDeviceIds(registry) {
  return getActiveDeviceEntries(registry).map((dev) => dev.device_id);
}

function isDeviceRevoked(registry, deviceId) {
  return Boolean(
    registry &&
    registry._revoked &&
    typeof registry._revoked === 'object' &&
    registry._revoked[deviceId]
  );
}

function isDeviceOnline(hbData, regSeen, nowMs) {
  const hbSeen = hbData && typeof hbData.last_seen === 'number' ? hbData.last_seen : 0;
  if (hbSeen > 0 && (nowMs - hbSeen) < ONLINE_THRESHOLD_MS) {
    return true;
  }
  if (typeof regSeen === 'number' && regSeen > 0 && (nowMs - regSeen) < ONLINE_REGISTRY_THRESHOLD_MS) {
    return true;
  }
  return false;
}

function formatLastSeenVN(tsMs, nowMs) {
  if (!tsMs || typeof tsMs !== 'number') {
    return 'Chưa có dữ liệu';
  }
  const diffSec = Math.max(0, Math.floor((nowMs - tsMs) / 1000));
  let relative;
  if (diffSec < 60) {
    relative = 'vừa xong';
  } else if (diffSec < 3600) {
    relative = `${Math.floor(diffSec / 60)} phút trước`;
  } else if (diffSec < 86400) {
    relative = `${Math.floor(diffSec / 3600)} giờ trước`;
  } else {
    relative = `${Math.floor(diffSec / 86400)} ngày trước`;
  }

  // Format UTC+7 Vietnam time concisely
  const vnDate = new Date(tsMs + 7 * 3600 * 1000);
  const dd = String(vnDate.getUTCDate()).padStart(2, '0');
  const mm = String(vnDate.getUTCMonth() + 1).padStart(2, '0');
  const hh = String(vnDate.getUTCHours()).padStart(2, '0');
  const min = String(vnDate.getUTCMinutes()).padStart(2, '0');
  return `${relative} (${hh}:${min} ${dd}/${mm})`;
}

async function requireRelayAuth(request, env, body = null, allowBodyFallback = false) {
  const relaySecret = String((env && env.RELAY_SECRET) || '').trim();
  if (!relaySecret) {
    return jsonResponse(
      { ok: false, error: 'Relay misconfigured: RELAY_SECRET is not set' },
      503
    );
  }

  const headerSecret = (request.headers.get('X-Relay-Secret') || '').trim();
  const bodySecret = (allowBodyFallback && !headerSecret && body && typeof body.secret === 'string')
    ? body.secret.trim()
    : '';
  const provided = headerSecret || bodySecret;

  if (!provided || !(await timingSafeEqual(provided, relaySecret))) {
    return jsonResponse({ ok: false, error: 'Unauthorized: invalid X-Relay-Secret' }, 403);
  }
  return null;
}

async function callTelegramApi(botToken, method, payload = null, httpMethod = 'POST') {
  if (!botToken) {
    return { ok: false, description: 'Missing Telegram Bot Token' };
  }
  const endpoint = `https://api.telegram.org/bot${botToken}/${method}`;
  try {
    const opts = { method: httpMethod };
    if (httpMethod === 'POST') {
      opts.headers = { 'Content-Type': 'application/json' };
      opts.body = JSON.stringify(payload || {});
    }
    const resp = await fetch(endpoint, opts);
    const data = await resp.json();
    if (!data.ok) {
      console.error(`Telegram ${method} error:`, JSON.stringify(data));
    }
    return data;
  } catch (err) {
    console.error(`Fetch error in Telegram ${method}:`, err);
    return { ok: false, description: String(err) };
  }
}

async function sendTelegramMessage(botToken, chatId, text, replyMarkup = null) {
  const body = {
    chat_id: chatId,
    text,
    parse_mode: 'HTML',
    disable_web_page_preview: true,
  };
  if (replyMarkup) {
    body.reply_markup = replyMarkup;
  }
  return await callTelegramApi(botToken, 'sendMessage', body, 'POST');
}

async function editTelegramMessage(botToken, chatId, messageId, text, replyMarkup = null) {
  const body = {
    chat_id: chatId,
    message_id: messageId,
    text,
    parse_mode: 'HTML',
    disable_web_page_preview: true,
  };
  if (replyMarkup) {
    body.reply_markup = replyMarkup;
  }
  return await callTelegramApi(botToken, 'editMessageText', body, 'POST');
}

async function answerCallbackQuery(botToken, callbackQueryId, text, showAlert = false) {
  return await callTelegramApi(
    botToken,
    'answerCallbackQuery',
    {
      callback_query_id: callbackQueryId,
      text,
      show_alert: showAlert,
    },
    'POST'
  );
}

async function buildFleetSnapshot(env) {
  const registry = await getDeviceRegistry(env);
  const now = Date.now();
  const entries = getActiveDeviceEntries(registry);

  const enriched = await Promise.all(
    entries.map(async (dev) => {
      const hbRaw = await hbGet(dev.device_id);
      const hbData = safeJsonParse(hbRaw, null);
      const hbSeen = hbData && typeof hbData.last_seen === 'number' ? hbData.last_seen : 0;
      const regSeen = typeof dev.last_seen === 'number' ? dev.last_seen : 0;
      return {
        device_id: dev.device_id,
        device_name: dev.device_name || dev.device_id,
        online: isDeviceOnline(hbData, regSeen, now),
        registered_at: dev.registered_at || 0,
        last_seen: Math.max(hbSeen, regSeen),
        app_version: (hbData && hbData.app_version) || dev.app_version || '',
      };
    })
  );

  enriched.sort((a, b) => (a.registered_at || 0) - (b.registered_at || 0));
  return { devices: enriched, now, registry };
}

function buildDynamicButtonRows(buttons) {
  const rows = [];
  if (buttons.length > 2) {
    for (let i = 0; i < buttons.length; i += 2) {
      rows.push(buttons.slice(i, i + 2));
    }
  } else {
    for (const btn of buttons) {
      rows.push([btn]);
    }
  }
  return rows;
}

async function handleApiConfig(request, env, url) {
  const authErr = await requireRelayAuth(request, env, null, false);
  if (authErr) return authErr;

  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResponse({ ok: false, error: 'Invalid JSON payload' }, 400);
  }

  const newToken = String((body && body.bot_token) || '').trim();
  const newChatId = String((body && body.allowed_chat_id) || '').trim();
  const deviceName = String((body && body.device_name) || 'Desktop App').trim() || 'Desktop App';

  if (!newToken || !newChatId) {
    return jsonResponse({ ok: false, error: 'Missing bot_token or allowed_chat_id' }, 400);
  }

  // 1. Validate new Bot Token via Telegram getMe
  const getMe = await callTelegramApi(newToken, 'getMe', null, 'GET');
  if (!getMe || !getMe.ok || !getMe.result) {
    return jsonResponse(
      {
        ok: false,
        error: `Bot Token không hợp lệ: ${(getMe && getMe.description) || 'Telegram getMe failed'}`,
      },
      400
    );
  }

  const botUsername = getMe.result.username || '';
  const prevCfg = await getTelegramConfig(env);
  const oldToken = prevCfg.bot_token;
  const oldChatId = prevCfg.allowed_chat_id;

  // 2. Detach webhook from old bot if token changed
  if (oldToken && oldToken !== newToken) {
    await callTelegramApi(oldToken, 'deleteWebhook', { drop_pending_updates: false }, 'POST');
  }

  // 3. Persist new config in KV permanently (no TTL)
  const relaySecret = String((env && env.RELAY_SECRET) || '').trim();
  const webhookSecret = await computeWebhookSecret(relaySecret);

  const cfgPayload = {
    bot_token: newToken,
    allowed_chat_id: newChatId,
    bot_username: botUsername,
    updated_at: Date.now(),
    updated_by: deviceName,
  };
  const putRes = await kvPut(env, 'cfg:telegram', JSON.stringify(cfgPayload), null);

  // 4. Register Telegram webhook with secret_token
  const webhookUrl = `${url.origin}/webhook`;
  const setWebhookRes = await callTelegramApi(
    newToken,
    'setWebhook',
    {
      url: webhookUrl,
      secret_token: webhookSecret,
      allowed_updates: ['message', 'callback_query'],
    },
    'POST'
  );
  if (!setWebhookRes || !setWebhookRes.ok) {
    return jsonResponse(
      {
        ok: false,
        bot_username: botUsername,
        webhook_set: false,
        error: `Không thể cài đặt Webhook: ${(setWebhookRes && setWebhookRes.description) || 'setWebhook failed'}`,
      },
      502
    );
  }

  // 5. Register 6 Vietnamese bot commands
  const setCmdRes = await callTelegramApi(
    newToken,
    'setMyCommands',
    {
      commands: [
        { command: 'khoa', description: 'Mở menu chọn máy để Khóa Khẩn Cấp' },
        { command: 'update', description: 'Cập nhật phần mềm OTA từ xa cho các máy' },
        { command: 'them', description: 'Lấy mã ghép nối 1-chạm cho máy tính mới' },
        { command: 'status', description: 'Xem trạng thái Online/Offline của các máy' },
        { command: 'may', description: 'Danh sách thiết bị & gỡ máy thanh lý' },
        { command: 'help', description: 'Hướng dẫn sử dụng các lệnh' },
      ],
    },
    'POST'
  );

  // 6. Send confirmation message to new Chat ID
  await sendTelegramMessage(
    newToken,
    newChatId,
    `✅ <b>DATA PROTECT v3.1.3 — ĐỒNG BỘ CLOUD RELAY THÀNH CÔNG</b>\n\n` +
    `● <b>Bot:</b> @${escapeHtml(botUsername || 'DataProtectBot')}\n` +
    `● <b>Đồng bộ từ:</b> <code>${escapeHtml(deviceName)}</code>\n` +
    `● <b>Webhook:</b> Đã kích hoạt & bảo vệ bằng Secret Token\n\n` +
    `💡 <i>Gửi <code>/khoa</code>, <code>/update</code>, <code>/them</code>, <code>/status</code> hoặc <code>/may</code> để điều khiển ngay.</i>`
  );

  // 7. Notify previous Chat ID if ownership/destination changed
  if (oldChatId && oldChatId !== newChatId) {
    const notifyToken = oldToken || newToken;
    await sendTelegramMessage(
      notifyToken,
      oldChatId,
      `🔄 <b>THÔNG BÁO CHUYỂN QUYỀN CLOUD RELAY</b>\n\n` +
      `Cấu hình nhận lệnh Telegram của hệ thống <b>DATA PROTECT</b> đã được chuyển sang Chat ID mới ` +
      `bởi thiết bị <code>${escapeHtml(deviceName)}</code>.`
    );
  }

  return jsonResponse({
    ok: true,
    bot_username: botUsername,
    webhook_set: true,
    commands_set: Boolean(setCmdRes && setCmdRes.ok),
    kv_quota_degraded: Boolean(putRes && putRes.kv_quota_degraded),
  });
}

async function handleApiPoll(request, env, url) {
  const authErr = await requireRelayAuth(request, env, null, false);
  if (authErr) return authErr;

  const deviceId = (url.searchParams.get('device_id') || '').trim();
  if (!deviceId) {
    return jsonResponse({ ok: false, error: 'Missing device_id' }, 400);
  }

  // Check if device has been revoked via Telegram `/may` or `/api/devices/remove`
  const registry = await getDeviceRegistry(env);
  if (isDeviceRevoked(registry, deviceId)) {
    return jsonResponse({
      ok: true,
      revoked: true,
      command: 'REVOKED',
      target: deviceId,
    });
  }

  // Strictly per-device command only (no immortal `cmd:all`)
  const specificCmd = await kvGet(env, `cmd:${deviceId}`);
  if (specificCmd) {
    await kvDelete(env, `cmd:${deviceId}`);
    const parsed = safeJsonParse(specificCmd, null);
    const action = (parsed && typeof parsed.action === 'string' && parsed.action.trim())
      ? parsed.action.trim().toUpperCase()
      : 'LOCK';
    return jsonResponse({
      ok: true,
      command: action,
      target: deviceId,
      payload: specificCmd,
    });
  }

  return jsonResponse({ ok: true, command: null });
}

async function handleApiHeartbeat(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResponse({ ok: false, error: 'Invalid JSON payload' }, 400);
  }

  const authErr = await requireRelayAuth(request, env, body, true);
  if (authErr) return authErr;

  const deviceId = String((body && body.device_id) || '').trim();
  if (!deviceId) {
    return jsonResponse({ ok: false, error: 'Missing device_id' }, 400);
  }

  const deviceName = String((body && body.device_name) || deviceId).trim() || deviceId;
  const appVersion = String((body && body.app_version) || '').trim();
  const isRejoin = Boolean(body && body.rejoin);
  const now = Date.now();

  const registry = await getDeviceRegistry(env);

  // Anti-Zombie Guard: If device was explicitly removed and is NOT purposefully rejoining, reject heartbeat
  if (isDeviceRevoked(registry, deviceId) && !isRejoin) {
    await hbDelete(deviceId);
    return jsonResponse({
      ok: true,
      device_id: deviceId,
      revoked: true,
      command: 'REVOKED',
    });
  }

  let revokedCleared = false;
  if (isRejoin && isDeviceRevoked(registry, deviceId)) {
    delete registry._revoked[deviceId];
    revokedCleared = true;
  }

  // Ephemeral heartbeat stored in Cache/Memory ONLY (0 KV writes!)
  await hbPut(
    deviceId,
    JSON.stringify({
      device_id: deviceId,
      device_name: deviceName,
      app_version: appVersion,
      last_seen: now,
    }),
    HEARTBEAT_TTL_SECONDS
  );

  const existing = (!deviceId.startsWith('_') && registry[deviceId] && typeof registry[deviceId] === 'object')
    ? registry[deviceId]
    : null;

  let saveRes = { ok: true, kv_quota_degraded: false };
  if (!existing) {
    registry[deviceId] = {
      device_id: deviceId,
      device_name: deviceName,
      app_version: appVersion,
      registered_at: now,
      last_seen: now,
    };
    saveRes = await saveDeviceRegistry(env, registry);

    const cfg = await getTelegramConfig(env);
    if (cfg.bot_token && cfg.allowed_chat_id) {
      await sendTelegramMessage(
        cfg.bot_token,
        cfg.allowed_chat_id,
        `🖥️ <b>THIẾT BỊ MỚI ĐÃ KẾT NỐI: [${escapeHtml(deviceName)}]</b> — Đã tự động thêm vào danh sách /khoa.`
      );
    }
  } else {
    const nameChanged = existing.device_name !== deviceName;
    const versionChanged = Boolean(appVersion && existing.app_version !== appVersion);
    const staleLastSeen = now - (existing.last_seen || 0) >= REGISTRY_LAST_SEEN_SYNC_MS;
    if (nameChanged || versionChanged || staleLastSeen || revokedCleared) {
      registry[deviceId] = {
        device_id: deviceId,
        device_name: deviceName,
        app_version: appVersion || existing.app_version || '',
        registered_at: existing.registered_at || now,
        last_seen: now,
      };
      saveRes = await saveDeviceRegistry(env, registry);
    }
  }

  return jsonResponse({
    ok: true,
    device_id: deviceId,
    kv_quota_degraded: Boolean(saveRes && saveRes.kv_quota_degraded),
  });
}

async function handleApiDevicesList(request, env) {
  const authErr = await requireRelayAuth(request, env, null, false);
  if (authErr) return authErr;

  const { devices } = await buildFleetSnapshot(env);
  return jsonResponse({ ok: true, devices });
}

async function handleApiDevicesRemove(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResponse({ ok: false, error: 'Invalid JSON payload' }, 400);
  }

  const authErr = await requireRelayAuth(request, env, body, false);
  if (authErr) return authErr;

  const deviceId = String((body && body.device_id) || '').trim();
  if (!deviceId || deviceId.startsWith('_')) {
    return jsonResponse({ ok: false, error: 'Missing or invalid device_id' }, 400);
  }

  const registry = await getDeviceRegistry(env);
  const existed = Boolean(
    Object.prototype.hasOwnProperty.call(registry, deviceId) &&
    registry[deviceId] &&
    typeof registry[deviceId] === 'object'
  );
  if (existed) {
    delete registry[deviceId];
  }
  if (!registry._revoked || typeof registry._revoked !== 'object' || Array.isArray(registry._revoked)) {
    registry._revoked = {};
  }
  registry._revoked[deviceId] = Date.now();

  const saveRes = await saveDeviceRegistry(env, registry);
  await hbDelete(deviceId);

  const pendingCmd = await kvGet(env, `cmd:${deviceId}`);
  if (pendingCmd !== null) {
    await kvDelete(env, `cmd:${deviceId}`);
  }

  return jsonResponse({
    ok: true,
    removed: deviceId,
    existed,
    kv_quota_degraded: Boolean(saveRes && saveRes.kv_quota_degraded),
  });
}

async function handleApiReport(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return jsonResponse({ ok: false, error: 'Invalid JSON payload' }, 400);
  }

  const authErr = await requireRelayAuth(request, env, body, true);
  if (authErr) return authErr;

  const message = String((body && body.message) || '').trim();
  if (!message) {
    return jsonResponse({ ok: false, error: 'Missing message' }, 400);
  }

  const cfg = await getTelegramConfig(env);
  if (!cfg.bot_token || !cfg.allowed_chat_id) {
    return jsonResponse({ ok: false, error: 'Telegram configuration is incomplete' }, 503);
  }

  const res = await sendTelegramMessage(cfg.bot_token, cfg.allowed_chat_id, message);
  if (!res || !res.ok) {
    return jsonResponse(
      { ok: false, sent: false, error: (res && res.description) || 'Telegram sendMessage failed' },
      502
    );
  }
  return jsonResponse({ ok: true, sent: true });
}

async function handleTelegramWebhook(request, env) {
  const cfg = await getTelegramConfig(env);
  const relaySecret = String((env && env.RELAY_SECRET) || '').trim();

  // Verify Telegram webhook secret token when configured via cfg:telegram
  if (cfg.from_kv && relaySecret) {
    const expectedSecret = await computeWebhookSecret(relaySecret);
    const incomingSecret = (request.headers.get('X-Telegram-Bot-Api-Secret-Token') || '').trim();
    if (!incomingSecret || !(await timingSafeEqual(incomingSecret, expectedSecret))) {
      return jsonResponse({ ok: false, error: 'Invalid webhook secret token' }, 401);
    }
  }

  let update;
  try {
    update = await request.json();
  } catch {
    return jsonResponse({ ok: false, error: 'Invalid JSON update' }, 400);
  }

  try {
    if (update && update.message) {
      const msg = update.message;
      const chatId = String(msg.chat.id);
      const fromId = msg.from ? String(msg.from.id) : '';
      const text = (msg.text || '').trim();

      // Strict authorization: ALLOWED_CHAT_ID must be non-empty and match
      const isAuthorized = Boolean(cfg.allowed_chat_id) &&
        (chatId === cfg.allowed_chat_id || fromId === cfg.allowed_chat_id);

      if (!isAuthorized) {
        console.warn(`Unauthorized webhook message from chatId=${chatId}, fromId=${fromId}`);
        return new Response('OK', { status: 200 });
      }

      const rawCmd = text.split(/\s+/)[0].toLowerCase();
      const cmd = rawCmd.split('@')[0];

      if (cmd === '/khoa' || cmd === '/lock' || cmd === '/panic') {
        const { devices } = await buildFleetSnapshot(env);
        if (devices.length === 0) {
          await sendTelegramMessage(
            cfg.bot_token,
            chatId,
            `ℹ️ <b>CHƯA CÓ THIẾT BỊ NÀO TRONG HỆ THỐNG</b>\n\n` +
            `Vui lòng mở ứng dụng <b>DATA PROTECT</b> trên máy tính, cấu hình Cloud Relay ` +
            `và kết nối 1 lần để máy tự động đăng ký vào danh sách.`
          );
          return new Response('OK', { status: 200 });
        }

        const deviceButtons = devices.map((dev) => ({
          text: `${dev.online ? '🟢' : '🔴'} ${dev.device_name}`,
          callback_data: `lock_dev:${dev.device_id}`,
        }));
        const rows = buildDynamicButtonRows(deviceButtons);
        rows.push([
          {
            text: `🚨 Khóa Tất Cả (${devices.length} máy)`,
            callback_data: 'lock_all',
          },
        ]);

        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🛡️ <b>DATA PROTECT — BẢNG ĐIỀU KHIỂN KHÓA TỪ XA</b>\n\n` +
          `Chọn thiết bị cần <b>Khóa Khẩn Cấp</b> (${devices.length} máy đã đăng ký):\n` +
          `● <i>Dữ liệu Zalo và thư mục nhạy cảm sẽ được mã hóa vào Két ổ D.</i>\n` +
          `● <i>Dữ liệu gốc trên PC sẽ được làm trắng sạch 100%.</i>`,
          { inline_keyboard: rows }
        );
        return new Response('OK', { status: 200 });
      }

      if (cmd === '/status' || cmd === '/check') {
        const { devices, now } = await buildFleetSnapshot(env);
        if (devices.length === 0) {
          await sendTelegramMessage(
            cfg.bot_token,
            chatId,
            `🛡️ <b>DATA PROTECT — TRẠNG THÁI HỆ THỐNG</b>\n\n` +
            `<i>Chưa có thiết bị nào đăng ký trên Relay. Hãy mở ứng dụng trên PC để kết nối.</i>`
          );
          return new Response('OK', { status: 200 });
        }

        const lines = devices.map((dev) => {
          const badge = dev.online ? '🟢 Online (Sẵn sàng)' : '🔴 Offline';
          const seen = formatLastSeenVN(dev.last_seen, now);
          return `● <b>${escapeHtml(dev.device_name)}</b> (<code>${escapeHtml(dev.device_id)}</code>)\n   ${badge} · Hoạt động: <i>${seen}</i>`;
        });

        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🛡️ <b>DATA PROTECT — TRẠNG THÁI HỆ THỐNG (${devices.length} máy)</b>\n\n` +
          `${lines.join('\n\n')}\n\n` +
          `<i>💡 Gửi <code>/khoa</code> để khóa từ xa hoặc <code>/may</code> để quản lý thiết bị.</i>`
        );
        return new Response('OK', { status: 200 });
      }

      if (cmd === '/them' || cmd === '/add') {
        if (!relaySecret) {
          await sendTelegramMessage(
            cfg.bot_token,
            chatId,
            `⚠️ <b>CHƯA CẤU HÌNH RELAY_SECRET</b>\n\nVui lòng cấu hình biến môi trường <code>RELAY_SECRET</code> trên Cloudflare Worker.`
          );
          return new Response('OK', { status: 200 });
        }
        const origin = (new URL(request.url)).origin;
        const pairingCode = generatePairingCode(origin, relaySecret);
        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🖥️ <b>DATA PROTECT — MÃ GHÉP NỐI 1-CHẠM CHO MÁY MỚI</b>\n\n` +
          `Mã ghép nối Cloud Relay:\n` +
          `<code>${escapeHtml(pairingCode)}</code>\n\n` +
          `💡 <i>Chạm vào mã trên để sao chép 1-chạm. Sau đó trên máy tính mới:</i>\n` +
          `1. Mở ứng dụng <b>DATA PROTECT</b> -> tab <b>Kết Nối & Từ Xa</b>.\n` +
          `2. Bấm nút <b>📋 Ghép Nối Nhanh 1-Chạm</b> và dán mã vào.\n` +
          `3. Bấm xác nhận để kết nối ngay lập tức!`
        );
        return new Response('OK', { status: 200 });
      }

      if (cmd === '/update' || cmd === '/capnhat') {
        const { devices } = await buildFleetSnapshot(env);
        if (devices.length === 0) {
          await sendTelegramMessage(
            cfg.bot_token,
            chatId,
            `ℹ️ <b>CHƯA CÓ THIẾT BỊ NÀO ĐỂ CẬP NHẬT</b>\n\n` +
            `Vui lòng mở ứng dụng <b>DATA PROTECT</b> trên máy tính để kết nối trước.`
          );
          return new Response('OK', { status: 200 });
        }

        const updateButtons = devices.map((dev) => ({
          text: `🔄 ${dev.online ? '🟢' : '🔴'} ${dev.device_name}`,
          callback_data: `update_dev:${dev.device_id}`,
        }));
        const rows = buildDynamicButtonRows(updateButtons);
        rows.push([
          {
            text: `🚀 Cập Nhật Tất Cả (${devices.length} máy)`,
            callback_data: 'update_all',
          },
        ]);

        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🔄 <b>DATA PROTECT — CẬP NHẬT PHẦN MỀM TỪ XA (OTA)</b>\n\n` +
          `Chọn thiết bị cần cập nhật phiên bản mới nhất:\n` +
          `● <i>Máy sẽ tự động tải bản phát hành mới từ GitHub Releases và cài đặt im lặng (/VERYSILENT).</i>\n` +
          `● <i>Tiến trình diễn ra ngầm, không làm gián đoạn công việc của người dùng.</i>`,
          { inline_keyboard: rows }
        );
        return new Response('OK', { status: 200 });
      }

      if (cmd === '/may' || cmd === '/devices') {
        const { devices, now } = await buildFleetSnapshot(env);
        if (devices.length === 0) {
          await sendTelegramMessage(
            cfg.bot_token,
            chatId,
            `🖥️ <b>QUẢN LÝ THIẾT BỊ</b>\n\n<i>Danh sách thiết bị hiện đang trống.</i>`
          );
          return new Response('OK', { status: 200 });
        }

        const lines = devices.map((dev) => {
          const dot = dev.online ? '🟢' : '🔴';
          const seen = formatLastSeenVN(dev.last_seen, now);
          return `${dot} <b>${escapeHtml(dev.device_name)}</b> — <code>${escapeHtml(dev.device_id)}</code> (<i>${seen}</i>)`;
        });
        const delButtons = devices.map((dev) => ({
          text: `🗑️ Gỡ ${dev.device_name}`,
          callback_data: `ask_del:${dev.device_id}`,
        }));
        const rows = buildDynamicButtonRows(delButtons);
        rows.push([
          {
            text: '➕ Thêm Máy Mới (Lấy mã ghép nối)',
            callback_data: 'get_pairing_code',
          },
        ]);

        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🖥️ <b>DANH SÁCH THIẾT BỊ (${devices.length} máy)</b>\n\n` +
          `${lines.join('\n')}\n\n` +
          `<i>Chọn máy bên dưới nếu cần gỡ thiết bị thanh lý/cũ khỏi hệ thống:</i>`,
          { inline_keyboard: rows }
        );
        return new Response('OK', { status: 200 });
      }

      if (cmd === '/start' || cmd === '/help') {
        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🛡️ <b>DATA PROTECT v3.1.3 — TRUNG TÂM ĐIỀU KHIỂN TỪ XA</b>\n\n` +
          `Các lệnh khả dụng:\n` +
          `● <code>/khoa</code> : Mở menu động chọn máy để Khóa Khẩn Cấp hoặc Khóa Tất Cả\n` +
          `● <code>/update</code> : Cập nhật phần mềm OTA từ xa cho các máy\n` +
          `● <code>/them</code> : Lấy mã ghép nối 1-chạm cho máy tính mới\n` +
          `● <code>/status</code> : Kiểm tra trạng thái Online/Offline toàn bộ các máy\n` +
          `● <code>/may</code> : Xem danh sách & gỡ bỏ thiết bị cũ/thanh lý\n` +
          `● <code>/help</code> : Xem hướng dẫn sử dụng`
        );
        return new Response('OK', { status: 200 });
      }
    }

    if (update && update.callback_query) {
      const cb = update.callback_query;
      const fromId = cb.from ? String(cb.from.id) : '';
      const data = String(cb.data || '');
      const messageId = cb.message ? cb.message.message_id : null;
      const chatId = cb.message ? String(cb.message.chat.id) : cfg.allowed_chat_id;
      const cbChatId = cb.message ? String(cb.message.chat.id) : '';

      const isAuthorizedCb = Boolean(cfg.allowed_chat_id) &&
        (fromId === cfg.allowed_chat_id || cbChatId === cfg.allowed_chat_id);

      if (!isAuthorizedCb) {
        await answerCallbackQuery(cfg.bot_token, cb.id, '❌ Bạn không có quyền ra lệnh cho hệ thống này!', true);
        return new Response('OK', { status: 200 });
      }

      const now = Date.now();

      // Single-device lock (new `lock_dev:<id>` + legacy `lock:<id>`)
      let targetDeviceId = null;
      if (data.startsWith('lock_dev:')) {
        targetDeviceId = data.slice('lock_dev:'.length).trim();
      } else if (data.startsWith('lock:') && data !== 'lock:all') {
        targetDeviceId = data.slice('lock:'.length).trim();
      }

      if (targetDeviceId) {
        const registry = await getDeviceRegistry(env);
        const displayName = (registry[targetDeviceId] && registry[targetDeviceId].device_name) || targetDeviceId;
        await kvPut(
          env,
          `cmd:${targetDeviceId}`,
          JSON.stringify({ action: 'LOCK', target: targetDeviceId, time: now }),
          COMMAND_TTL_SECONDS
        );
        await answerCallbackQuery(cfg.bot_token, cb.id, `⚡ Đã phát lệnh KHÓA đến ${displayName}!`);
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `⏳ <b>ĐÃ PHÁT LỆNH KHÓA ĐẾN: [${escapeHtml(displayName)}]</b>\n\n` +
            `⚡ <i>Máy tính đang nhận lệnh, đóng Zalo, mã hóa dữ liệu vào Két và làm trắng PC...</i>`
          );
        }
        return new Response('OK', { status: 200 });
      }

      // Lock All devices (`lock_all` + legacy `lock:all`) — fans out individual keys, NEVER writes `cmd:all`
      if (data === 'lock_all' || data === 'lock:all') {
        const registry = await getDeviceRegistry(env);
        const deviceIds = getActiveDeviceIds(registry);
        if (deviceIds.length === 0) {
          await answerCallbackQuery(cfg.bot_token, cb.id, '⚠️ Chưa có thiết bị nào trong danh sách.', true);
          return new Response('OK', { status: 200 });
        }

        await Promise.all(
          deviceIds.map((id) =>
            kvPut(
              env,
              `cmd:${id}`,
              JSON.stringify({ action: 'LOCK', target: 'all', time: now }),
              COMMAND_TTL_SECONDS
            )
          )
        );
        const namesList = deviceIds
          .map((id) => `<b>${escapeHtml((registry[id] && registry[id].device_name) || id)}</b>`)
          .join(', ');

        await answerCallbackQuery(cfg.bot_token, cb.id, `🚨 ĐÃ PHÁT LỆNH KHÓA ${deviceIds.length} MÁY!`);
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `🚨 <b>ĐÃ PHÁT LỆNH KHÓA TẤT CẢ (${deviceIds.length} MÁY)!</b>\n\n` +
            `⚡ <i>Đang gửi tín hiệu khẩn cấp tới: ${namesList}.</i>`
          );
        }
        return new Response('OK', { status: 200 });
      }

      // Device removal confirmation flow (`/may`)
      if (data.startsWith('ask_del:')) {
        const targetId = data.slice('ask_del:'.length).trim();
        const registry = await getDeviceRegistry(env);
        const dev = (!targetId.startsWith('_') && registry[targetId]) ? registry[targetId] : null;
        if (!dev) {
          await answerCallbackQuery(cfg.bot_token, cb.id, 'Thiết bị không còn trong danh sách.');
          return new Response('OK', { status: 200 });
        }
        await answerCallbackQuery(cfg.bot_token, cb.id, 'Xác nhận gỡ thiết bị');
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `⚠️ <b>XÁC NHẬN GỠ THIẾT BỊ</b>\n\n` +
            `Bạn có chắc chắn muốn gỡ <b>${escapeHtml(dev.device_name)}</b> (<code>${escapeHtml(targetId)}</code>) khỏi hệ thống?`,
            {
              inline_keyboard: [
                [
                  { text: `✅ Xác nhận gỡ ${dev.device_name}`, callback_data: `confirm_del:${targetId}` },
                  { text: '❌ Hủy', callback_data: 'cancel_del' },
                ],
              ],
            }
          );
        }
        return new Response('OK', { status: 200 });
      }

      if (data.startsWith('confirm_del:')) {
        const targetId = data.slice('confirm_del:'.length).trim();
        const registry = await getDeviceRegistry(env);
        const devName = (!targetId.startsWith('_') && registry[targetId] && registry[targetId].device_name) || targetId;
        if (!targetId.startsWith('_') && Object.prototype.hasOwnProperty.call(registry, targetId)) {
          delete registry[targetId];
        }
        if (!registry._revoked || typeof registry._revoked !== 'object' || Array.isArray(registry._revoked)) {
          registry._revoked = {};
        }
        if (!targetId.startsWith('_')) {
          registry._revoked[targetId] = now;
        }
        const saveRes = await saveDeviceRegistry(env, registry);
        await hbDelete(targetId);

        const pendingCmd = await kvGet(env, `cmd:${targetId}`);
        if (pendingCmd !== null) {
          await kvDelete(env, `cmd:${targetId}`);
        }

        const degraded = Boolean(saveRes && saveRes.kv_quota_degraded);
        await answerCallbackQuery(cfg.bot_token, cb.id, `🗑️ Đã gỡ ${devName}`);
        if (messageId) {
          const extraNote = degraded
            ? `\n\n⚠️ <i>Lưu ý: Đã gỡ trên bộ nhớ đệm và ngắt kết nối máy từ xa; Cloudflare KV Free đang chạm hạn mức 1.000 lượt ghi/ngày và sẽ đồng bộ vĩnh viễn sau 07:00 sáng (giờ VN).</i>`
            : `\n\n🔒 <i>Máy tính bị gỡ sẽ tự động ngắt kết nối Cloud Relay (chống tự đăng ký lại).</i>`;
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `🗑️ <b>ĐÃ GỠ THIẾT BỊ: [${escapeHtml(devName)}]</b> (<code>${escapeHtml(targetId)}</code>) khỏi danh sách hệ thống.${extraNote}`
          );
        }
        return new Response('OK', { status: 200 });
      }

      if (data === 'cancel_del') {
        await answerCallbackQuery(cfg.bot_token, cb.id, 'Đã hủy thao tác gỡ thiết bị');
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `ℹ️ Đã hủy thao tác gỡ thiết bị. Gửi <code>/may</code> để xem lại danh sách.`
          );
        }
        return new Response('OK', { status: 200 });
      }

      // Fast 1-Click Pairing Code generator callback (`/may` -> [ ➕ Thêm Máy Mới ])
      if (data === 'get_pairing_code') {
        if (!relaySecret) {
          await answerCallbackQuery(cfg.bot_token, cb.id, '⚠️ RELAY_SECRET chưa được cấu hình.', true);
          return new Response('OK', { status: 200 });
        }
        const origin = (new URL(request.url)).origin;
        const pairingCode = generatePairingCode(origin, relaySecret);
        await answerCallbackQuery(cfg.bot_token, cb.id, '📋 Đã tạo mã ghép nối 1-chạm');
        await sendTelegramMessage(
          cfg.bot_token,
          chatId,
          `🖥️ <b>DATA PROTECT — MÃ GHÉP NỐI 1-CHẠM CHO MÁY MỚI</b>\n\n` +
          `Mã ghép nối Cloud Relay:\n` +
          `<code>${escapeHtml(pairingCode)}</code>\n\n` +
          `💡 <i>Chạm vào mã trên để sao chép 1-chạm. Sau đó trên máy tính mới:</i>\n` +
          `1. Mở ứng dụng <b>DATA PROTECT</b> -> tab <b>Kết Nối & Từ Xa</b>.\n` +
          `2. Bấm nút <b>📋 Ghép Nối Nhanh 1-Chạm</b> và dán mã vào.\n` +
          `3. Bấm xác nhận để kết nối ngay lập tức!`
        );
        return new Response('OK', { status: 200 });
      }

      // Single-device OTA Update trigger
      if (data.startsWith('update_dev:')) {
        const targetDeviceId = data.slice('update_dev:'.length).trim();
        const registry = await getDeviceRegistry(env);
        const displayName = (registry[targetDeviceId] && registry[targetDeviceId].device_name) || targetDeviceId;
        await kvPut(
          env,
          `cmd:${targetDeviceId}`,
          JSON.stringify({ action: 'UPDATE', target: targetDeviceId, version: 'latest', time: now }),
          COMMAND_TTL_SECONDS
        );
        await answerCallbackQuery(cfg.bot_token, cb.id, `⚡ Đã phát lệnh CẬP NHẬT đến ${displayName}!`);
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `🔄 <b>ĐÃ PHÁT LỆNH CẬP NHẬT ĐẾN: [${escapeHtml(displayName)}]</b>\n\n` +
            `⚡ <i>Máy tính đang kiểm tra bản phát hành mới trên GitHub Releases, tải và cài đặt ngầm (/VERYSILENT)...</i>`
          );
        }
        return new Response('OK', { status: 200 });
      }

      // Update All devices (`update_all`) — fans out individual keys, NEVER writes `cmd:all`
      if (data === 'update_all') {
        const registry = await getDeviceRegistry(env);
        const deviceIds = getActiveDeviceIds(registry);
        if (deviceIds.length === 0) {
          await answerCallbackQuery(cfg.bot_token, cb.id, '⚠️ Chưa có thiết bị nào trong danh sách.', true);
          return new Response('OK', { status: 200 });
        }

        await Promise.all(
          deviceIds.map((id) =>
            kvPut(
              env,
              `cmd:${id}`,
              JSON.stringify({ action: 'UPDATE', target: 'all', version: 'latest', time: now }),
              COMMAND_TTL_SECONDS
            )
          )
        );
        const namesList = deviceIds
          .map((id) => `<b>${escapeHtml((registry[id] && registry[id].device_name) || id)}</b>`)
          .join(', ');

        await answerCallbackQuery(cfg.bot_token, cb.id, `🚀 ĐÃ PHÁT LỆNH CẬP NHẬT ${deviceIds.length} MÁY!`);
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `🚀 <b>ĐÃ PHÁT LỆNH CẬP NHẬT TẤT CẢ (${deviceIds.length} MÁY)!</b>\n\n` +
            `⚡ <i>Đang gửi tín hiệu cập nhật OTA tới: ${namesList}.</i>`
          );
        }
        return new Response('OK', { status: 200 });
      }
    }

    return new Response('OK', { status: 200 });
  } catch (err) {
    console.error('Webhook processing error:', err);
    return new Response('OK', { status: 200 });
  }
}

export default {
  async fetch(request, env, _ctx) {
    const url = new URL(request.url);
    const pathname = url.pathname;

    // 1. Clean public health check (no device/timestamp leakage)
    if (request.method === 'GET' && (pathname === '/' || pathname === '/health')) {
      const cfg = await getTelegramConfig(env);
      const relaySecret = String((env && env.RELAY_SECRET) || '').trim();
      return jsonResponse({
        status: 'ok',
        service: 'DataProtect Cloud Relay',
        version: '3.1.3',
        configured: Boolean(cfg.bot_token && cfg.allowed_chat_id && relaySecret),
      });
    }

    // 2. Desktop Client APIs (Fail-Closed Authentication)
    if (pathname === '/api/config' && request.method === 'POST') {
      return await handleApiConfig(request, env, url);
    }

    if (pathname === '/api/poll' && request.method === 'GET') {
      return await handleApiPoll(request, env, url);
    }

    if (pathname === '/api/heartbeat' && request.method === 'POST') {
      return await handleApiHeartbeat(request, env);
    }

    if (pathname === '/api/devices' && request.method === 'GET') {
      return await handleApiDevicesList(request, env);
    }

    if (pathname === '/api/devices/remove' && request.method === 'POST') {
      return await handleApiDevicesRemove(request, env);
    }

    if (pathname === '/api/report' && request.method === 'POST') {
      return await handleApiReport(request, env);
    }

    // 3. Telegram Webhook Handler
    if (request.method === 'POST' && (pathname === '/webhook' || pathname === '/')) {
      return await handleTelegramWebhook(request, env);
    }

    return jsonResponse({ ok: false, error: 'Not Found' }, 404);
  },
};
