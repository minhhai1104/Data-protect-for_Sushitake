/**
 * DataProtect Cloud Relay v3.1.0 - Cloudflare Worker
 * Zero-Touch Config Sync, 1-Click Fast Pairing & Dynamic Fleet Remote Control (Panic Lock & OTA Updates)
 *
 * Features:
 * - Zero-Touch Config Sync (POST /api/config -> KV key `cfg:telegram`, auto setWebhook + setMyCommands).
 * - Unlimited Dynamic Fleet Registry (KV key `devices:registry` populated via POST /api/heartbeat).
 * - Dynamic Telegram Commands:
 *     /khoa (or /lock, /panic) : Dynamic 2-column inline keyboard for all N devices + Lock All.
 *     /status (or /check)       : Online/Offline status & last active time of all N devices.
 *     /may (or /devices)        : Manage and safely remove decommissioned devices.
 *     /help (or /start)         : Command guide.
 * - Hardened P0 Security:
 *     * Fail-closed authentication (HTTP 503 if RELAY_SECRET is missing; timingSafeEqual on X-Relay-Secret).
 *     * Zero `cmd:all` immortal key (Lock All fans out individual TTL-bound `cmd:<device_id>` keys).
 *     * Telegram Webhook `X-Telegram-Bot-Api-Secret-Token` validation when configured via `cfg:telegram`.
 *     * Strict non-empty ALLOWED_CHAT_ID check.
 *     * Clean /health endpoint with zero device/timestamp leakage.
 *
 * Environment Variables:
 * - RELAY_SECRET (REQUIRED): Shared secret between Desktop app & Worker (`X-Relay-Secret`).
 * - TELEGRAM_BOT_TOKEN (Optional fallback if not pushed via POST /api/config).
 * - ALLOWED_CHAT_ID (Optional fallback if not pushed via POST /api/config).
 *
 * KV Binding:
 * - DATA_PROTECT_KV
 */

// In-memory fallback map if KV is not bound (for local testing/simulation)
const memoryStore = new Map();

const ONLINE_THRESHOLD_MS = 90_000;
const HEARTBEAT_TTL_SECONDS = 120;
const COMMAND_TTL_SECONDS = 86_400;
const REGISTRY_LAST_SEEN_SYNC_MS = 60_000;

async function kvGet(env, key) {
  if (env && env.DATA_PROTECT_KV) {
    return await env.DATA_PROTECT_KV.get(key);
  }
  const entry = memoryStore.get(key);
  if (!entry) {
    return null;
  }
  if (entry.expiresAt && Date.now() > entry.expiresAt) {
    memoryStore.delete(key);
    return null;
  }
  return entry.value;
}

async function kvPut(env, key, value, ttlSeconds = null) {
  if (env && env.DATA_PROTECT_KV) {
    if (typeof ttlSeconds === 'number' && ttlSeconds > 0) {
      return await env.DATA_PROTECT_KV.put(key, value, { expirationTtl: ttlSeconds });
    }
    return await env.DATA_PROTECT_KV.put(key, value);
  }
  const expiresAt = typeof ttlSeconds === 'number' && ttlSeconds > 0
    ? Date.now() + ttlSeconds * 1000
    : null;
  memoryStore.set(key, { value, expiresAt });
}

async function kvDelete(env, key) {
  if (env && env.DATA_PROTECT_KV) {
    return await env.DATA_PROTECT_KV.delete(key);
  }
  memoryStore.delete(key);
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
  await kvPut(env, 'devices:registry', JSON.stringify(registry), null);
}

function isHeartbeatOnline(hbData, nowMs) {
  return Boolean(
    hbData &&
    typeof hbData.last_seen === 'number' &&
    (nowMs - hbData.last_seen) < ONLINE_THRESHOLD_MS
  );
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
  const entries = Object.values(registry);

  const enriched = await Promise.all(
    entries.map(async (dev) => {
      const hbRaw = await kvGet(env, `hb:${dev.device_id}`);
      const hbData = safeJsonParse(hbRaw, null);
      const hbSeen = hbData && typeof hbData.last_seen === 'number' ? hbData.last_seen : 0;
      const regSeen = typeof dev.last_seen === 'number' ? dev.last_seen : 0;
      return {
        device_id: dev.device_id,
        device_name: dev.device_name || dev.device_id,
        online: isHeartbeatOnline(hbData, now),
        registered_at: dev.registered_at || 0,
        last_seen: Math.max(hbSeen, regSeen),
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
  await kvPut(env, 'cfg:telegram', JSON.stringify(cfgPayload), null);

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
    `✅ <b>DATA PROTECT v3.1 — ĐỒNG BỘ CLOUD RELAY THÀNH CÔNG</b>\n\n` +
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
  });
}

async function handleApiPoll(request, env, url) {
  const authErr = await requireRelayAuth(request, env, null, false);
  if (authErr) return authErr;

  const deviceId = (url.searchParams.get('device_id') || '').trim();
  if (!deviceId) {
    return jsonResponse({ ok: false, error: 'Missing device_id' }, 400);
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
  const now = Date.now();

  await kvPut(
    env,
    `hb:${deviceId}`,
    JSON.stringify({
      device_id: deviceId,
      device_name: deviceName,
      last_seen: now,
    }),
    HEARTBEAT_TTL_SECONDS
  );

  const registry = await getDeviceRegistry(env);
  const existing = registry[deviceId];

  if (!existing) {
    registry[deviceId] = {
      device_id: deviceId,
      device_name: deviceName,
      registered_at: now,
      last_seen: now,
    };
    await saveDeviceRegistry(env, registry);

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
    const staleLastSeen = now - (existing.last_seen || 0) >= REGISTRY_LAST_SEEN_SYNC_MS;
    if (nameChanged || staleLastSeen) {
      registry[deviceId] = {
        device_id: deviceId,
        device_name: deviceName,
        registered_at: existing.registered_at || now,
        last_seen: now,
      };
      await saveDeviceRegistry(env, registry);
    }
  }

  return jsonResponse({ ok: true, device_id: deviceId });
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
  if (!deviceId) {
    return jsonResponse({ ok: false, error: 'Missing device_id' }, 400);
  }

  const registry = await getDeviceRegistry(env);
  const existed = Object.prototype.hasOwnProperty.call(registry, deviceId);
  if (existed) {
    delete registry[deviceId];
    await saveDeviceRegistry(env, registry);
  }

  await kvDelete(env, `hb:${deviceId}`);
  await kvDelete(env, `cmd:${deviceId}`);

  return jsonResponse({ ok: true, removed: deviceId, existed });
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
          `🛡️ <b>DATA PROTECT v3.1 — TRUNG TÂM ĐIỀU KHIỂN TỪ XA</b>\n\n` +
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
        const deviceIds = Object.keys(registry);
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
        const dev = registry[targetId];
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
        const devName = (registry[targetId] && registry[targetId].device_name) || targetId;
        if (Object.prototype.hasOwnProperty.call(registry, targetId)) {
          delete registry[targetId];
          await saveDeviceRegistry(env, registry);
        }
        await kvDelete(env, `hb:${targetId}`);
        await kvDelete(env, `cmd:${targetId}`);

        await answerCallbackQuery(cfg.bot_token, cb.id, `🗑️ Đã gỡ ${devName}`);
        if (messageId) {
          await editTelegramMessage(
            cfg.bot_token,
            chatId,
            messageId,
            `🗑️ <b>ĐÃ GỠ THIẾT BỊ: [${escapeHtml(devName)}]</b> (<code>${escapeHtml(targetId)}</code>) khỏi danh sách hệ thống.`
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
        const deviceIds = Object.keys(registry);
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
        version: '3.1.0',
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
