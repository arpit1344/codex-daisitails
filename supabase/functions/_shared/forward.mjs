// Portable core: Deno Edge Functions in production, Node tests locally.
export class TelegramError extends Error {
  constructor(code) { super('Telegram rejected the request'); this.code = code; }
}

export function extractLinks(message) {
  const text = message.text || message.caption || '';
  const links = text.match(/https?:\/\/[^\s<>]+/g) || [];
  for (const entity of [...(message.entities || []), ...(message.caption_entities || [])]) {
    if (entity.type === 'text_link' && /^https?:\/\//i.test(entity.url || '')) links.push(entity.url);
    // Telegram offsets use UTF-16 code units, exactly like JavaScript slice.
    if (entity.type === 'url' && Number.isInteger(entity.offset) && Number.isInteger(entity.length)) {
      const value = text.slice(entity.offset, entity.offset + entity.length);
      links.push(/^https?:\/\//i.test(value) ? value : 'https://' + value);
    }
  }
  for (const row of message.reply_markup?.inline_keyboard || []) {
    for (const button of row) if (/^https?:\/\//i.test(button.url || '')) links.push(button.url);
  }
  // Pasted bare domains may arrive without Telegram URL entities.
  for (const match of text.matchAll(/(?:^|\s|[([])((?:www\.)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}(?::\d+)?(?:[/?#][^\s<>]*)?)/gi)) {
    links.push('https://' + match[1]);
  }
  return [...new Set(links.map(link => link.replace(/[.,;!]+$/, '')))].sort();
}

export function isForwarded(message) {
  return Boolean(message.forward_origin || message.forward_from || message.forward_from_chat || message.forward_date);
}

async function fingerprintFor(message, links) {
  if (isForwarded(message)) {
    const origin = message.forward_origin;
    if (origin?.type === 'channel' && origin.chat?.id && origin.message_id) {
      return digest(JSON.stringify({ channel: origin.chat.id, message: origin.message_id }));
    }
    const media = message.video || message.document || message.animation || message.photo?.at(-1) || {};
    return digest(JSON.stringify({ text: message.text || message.caption || '',
      media: media.file_unique_id || media.file_id || '', links }));
  }
  if (links.length) return digest(links.join('\n'));
  const media = message.video || message.document || message.animation || message.photo?.at(-1) || {};
  return digest(JSON.stringify({ text: message.text || message.caption || '',
    media: media.file_unique_id || media.file_id || '',
    channel: message.forward_origin?.chat?.id || '', source: message.forward_origin?.message_id || '' }));
}

async function digest(value) {
  const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value)));
  return [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
}

async function matches(value, expected) {
  if (!value || !expected) return false;
  const a = await digest(value), b = await digest(expected);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

const button = (text, action) => ({ text, callback_data: `sf:${action}` });
const timeIST = value => value ? new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata',
}).format(new Date(value)) + ' IST' : 'No tick yet';

export function renderMenu(result) {
  const s = result.setting, posts = result.posts || [], page = result.page || 0;
  let text = result.notice ? result.notice + '\n\n' : '';
  let rows = [];
  switch (result.view) {
    case 'connect':
      text += 'Add @VideoForwarbot as channel admin with Post Messages permission. Forward one channel post here, or send its -100... ID / public @username. Invite links cannot identify a private channel.';
      rows = [[button('Cancel', 'cancel')]]; break;
    case 'interval':
      text += 'Choose an interval or send a number of minutes (1–10080). The next slot resets when changed.';
      rows = [[button('30 minutes', 'minutes:30'), button('1 hour', 'minutes:60'), button('2 hours', 'minutes:120')]]; break;
    case 'batch':
      text += 'How many messages per scheduled batch? Choose below or send a number (1–20). Messages are paced briefly to respect Telegram limits. A running batch keeps its original size.';
      rows = [[button('1 message', 'batchsize:1'), button('5 messages', 'batchsize:5')],
        [button('10 messages', 'batchsize:10'), button('20 messages', 'batchsize:20')]]; break;
    case 'clear':
      text += 'Clear all pending posts? Sent history stays saved.';
      rows = [[button('Yes, clear pending', 'clear_yes'), button('Cancel', 'cancel')]]; break;
    case 'queue': case 'review':
      text += posts.length ? 'Select a post to remove or review.' : 'No posts here.';
      rows = posts.slice(0, 10).map(p => [button(`#${p.id} ${p.summary.slice(0, 30)}`, `post:${p.id}`)]);
      if (page) rows.push([button('Previous', `${result.view}:${page - 1}`)]);
      if (posts.length > 10) rows.push([button('Next', `${result.view}:${page + 1}`)]);
      break;
    case 'post': {
      const p = posts[0];
      text += p ? `#${p.id}: ${p.summary}\nStatus: ${p.status}` : 'Post no longer exists.';
      if (p && ['queued', 'reserved'].includes(p.status)) rows = [[button('Remove', `remove:${p.id}`)]];
      if (p && ['failed', 'uncertain'].includes(p.status)) {
        text += '\nCheck the channel before retrying: an uncertain post may already have arrived.';
        rows = [[button('Checked channel — retry', `retry:${p.id}`), button('Discard', `remove:${p.id}`)]];
      }
      break;
    }
    default:
      text += `VideoForwarbot — Supabase\nChannel: ${s.channel_title || 'Not connected'}\n` +
        `${s.paused ? 'PAUSED' : 'RUNNING'} | Every ${s.interval_minutes} minutes | Up to ${s.batch_size || 1} messages per batch\n` +
        `Pending: ${result.counts.queued} | Sent: ${result.counts.sent} | Needs review: ${result.counts.review}\n` +
        `Next slot: ${timeIST(s.next_due)}\nScheduler last checked: ${timeIST(s.last_tick)}\n\n` +
        'Forward messages or paste links here, then tap Start. The first available batch sends immediately; later batches follow your interval. Photos/captions stay together; album messages are separate posts.';
      rows = [[button('Connect channel', 'connect'), button('Change interval', 'interval')],
        [button('Messages per batch', 'batch')],
        [button('Start / First batch now', 'start'), button('Pause', 'pause')],
        [button('View queue', 'queue:0'), button('Failed / uncertain', 'review:0')],
        [button('Clear queue', 'clear'), button('Disconnect', 'disconnect')]];
  }
  rows.push([button('Main menu', 'menu')]);
  return { text, reply_markup: { inline_keyboard: rows } };
}

export function parseAction(raw) {
  const [action, value, extra] = raw.split(':');
  if (extra !== undefined) throw new Error('Invalid choice');
  if (['minutes', 'batchsize', 'queue', 'review', 'post', 'remove', 'retry'].includes(action)) {
    if (!/^\d{1,15}$/.test(value || '')) throw new Error('Choose a valid number.');
    if (action === 'minutes') {
      const minutes = Number(value);
      if (minutes < 1 || minutes > 10080) throw new Error('Use 1–10080 minutes.');
      return [action, { value: minutes }];
    }
    if (action === 'batchsize') {
      const size = Number(value);
      if (size < 1 || size > 20) throw new Error('Use 1–20 messages per batch.');
      return [action, { value: size }];
    }
    return [action, ['queue', 'review'].includes(action) ? { page: Number(value) } : { id: value }];
  }
  if (!['menu', 'cancel', 'connect', 'interval', 'batch', 'start', 'pause', 'disconnect', 'clear', 'clear_yes'].includes(action)) {
    throw new Error('Open Menu and select a button.');
  }
  return [action, {}];
}

export function createHandlers(env, dependencies = {}) {
  const fetcher = dependencies.fetch || fetch;
  const sleep = dependencies.sleep || (ms => new Promise(resolve => setTimeout(resolve, ms)));
  const now = dependencies.now || Date.now;
  const owner = env.FORWARD_BOT_ADMIN_ID;
  const valid = /^\d+$/.test(owner || '') && env.FORWARD_BOT_TOKEN &&
    env.FORWARD_WEBHOOK_SECRET?.length >= 32 && env.FORWARD_CRON_SECRET?.length >= 32;
  const rpc = dependencies.rpc || (async (name, data) => {
    const response = await fetcher(`${env.SUPABASE_URL}/rest/v1/rpc/${name}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json',
        apikey: env.SUPABASE_SERVICE_ROLE_KEY, Authorization: `Bearer ${env.SUPABASE_SERVICE_ROLE_KEY}` },
      body: JSON.stringify(data), signal: AbortSignal.timeout(12000),
    });
    if (!response.ok) throw new Error('Queue database unavailable');
    return response.json();
  });
  const telegram = dependencies.telegram || (async (method, data) => {
    const response = await fetcher(`https://api.telegram.org/bot${env.FORWARD_BOT_TOKEN}/${method}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data), signal: AbortSignal.timeout(12000),
    });
    let result;
    try { result = await response.json(); } catch { throw new Error('Delivery acknowledgement missing'); }
    if (!result.ok) throw new TelegramError(Number(result.error_code) || response.status);
    return result.result;
  });
  const reply = async result => {
    if (!result.silent) await telegram('sendMessage', {
      chat_id: owner, ...renderMenu(result), link_preview_options: { is_disabled: true },
    });
  };
  const response = (status = 200) => new Response(JSON.stringify({ ok: status === 200 }), {
    status, headers: { 'Content-Type': 'application/json' },
  });
  const commands = [['menu', 'Open scheduling controls'], ['start', 'Open menu'], ['queue', 'View pending posts'],
    ['pause', 'Pause posting'], ['resume', 'Resume posting'], ['cancel', 'Cancel input']]
    .map(([command, description]) => ({ command, description }));
  const registerMenu = async () => {
    await telegram('setMyCommands', { commands, scope: { type: 'chat', chat_id: Number(owner) } });
    await telegram('setChatMenuButton', { chat_id: Number(owner), menu_button: { type: 'commands' } });
  };

  return {
    async webhook(request) {
      if (request.method !== 'POST') return response(405);
      if (!valid) return response(503);
      if (!await matches(request.headers.get('X-Telegram-Bot-Api-Secret-Token'), env.FORWARD_WEBHOOK_SECRET)) return response(403);
      let update;
      try {
        const body = await request.text();
        if (body.length > 1000000) return response(413);
        update = JSON.parse(body);
        if (!Number.isSafeInteger(update?.update_id)) return response(400);
      } catch { return response(400); }
      const q = update.callback_query;
      const message = q?.message || update.message || {};
      const from = q?.from || message.from || {};
      if (String(from.id) !== owner || message.chat?.type !== 'private' || String(message.chat?.id) !== owner) return response();
      try {
        if (q?.id) {
          try { await telegram('answerCallbackQuery', { callback_query_id: q.id }); } catch { /* stale callback: controls still work */ }
        }
        const context = await rpc('fb_context', { p_owner: owner, p_update: update.update_id });
        if (context.replay) return response();
        const s = context.snapshot.setting;
        let action, data = {};
        try {
          const text = (message.text || '').trim();
          const commands = { '/start': 'menu', '/menu': 'menu', '/pause': 'pause', '/resume': 'start', '/queue': 'queue:0', '/cancel': 'cancel' };
          if (q) {
            if (typeof q.data !== 'string' || !q.data.startsWith('sf:')) return response();
            [action, data] = parseAction(q.data.slice(3));
          } else if (commands[text]) [action, data] = parseAction(commands[text]);
          else if (s.pending_action === 'connect') {
            const target = message.forward_origin?.type === 'channel' ? String(message.forward_origin.chat.id) : text;
            if (!/^(-100\d+|@[A-Za-z0-9_]{5,})$/.test(target)) throw new Error('Forward a channel post or send its -100... ID.');
            const chat = await telegram('getChat', { chat_id: target });
            if (chat.type !== 'channel') throw new Error('Select a channel.');
            const me = await telegram('getMe', {});
            const member = await telegram('getChatMember', { chat_id: chat.id, user_id: me.id });
            if (member.status !== 'administrator' || !member.can_post_messages) throw new Error('Give this bot admin and Post Messages permission first.');
            action = 'setchannel'; data = { id: String(chat.id), title: chat.title || String(chat.id) };
          } else if (message.has_protected_content) throw new Error('Protected messages cannot be copied.');
          else if ((extractLinks(message).length || isForwarded(message)) && Number.isSafeInteger(message.message_id)) {
            // Forwarded URLs/photos must not be swallowed by an unfinished numeric settings form.
            const links = extractLinks(message);
            action = 'enqueue'; data = { message_id: message.message_id,
              fingerprint: await fingerprintFor(message, links),
              summary: (message.text || message.caption || links[0] || 'Forwarded media message').slice(0, 160) };
          } else if (s.pending_action === 'interval') [action, data] = parseAction('minutes:' + text);
          else if (s.pending_action === 'batch') [action, data] = parseAction('batchsize:' + text);
          else if (text || message.photo || message.video || message.document) {
            action = 'notice'; data = { text: 'No link/forward detected. Forward the original message, or paste its complete website link.' };
          } else action = 'menu';
        } catch (error) {
          // Only controlled input errors are shown; Telegram/network exceptions may contain secrets.
          action = 'notice';
          data = { text: error instanceof TelegramError ? 'Telegram could not verify the channel. Check its ID and bot permissions.' :
            ['Invalid choice', 'Choose a valid number.', 'Use 1–10080 minutes.', 'Use 1–20 messages per batch.', 'Open Menu and select a button.',
              'Forward a channel post or send its -100... ID.', 'Select a channel.',
              'Give this bot admin and Post Messages permission first.', 'Protected messages cannot be copied.'].includes(error.message)
              ? error.message : 'Could not verify this input. Use Menu and try again.' };
        }
        const result = await rpc('fb_control', { p_owner: owner, p_update: update.update_id, p_action: action, p_data: data });
        if (!q && ['/start', '/menu'].includes((message.text || '').trim())) {
          try { await registerMenu(); } catch { /* Native menu can be retried; inline controls still work. */ }
        }
        try { await reply(result); } catch { /* Input is durable; a failed reply must not repeat mutations. */ }
        return response();
      } catch { return response(503); }
    },

    async configure(request) {
      if (request.method !== 'POST') return response(405);
      if (!valid) return response(503);
      if (!await matches(request.headers.get('X-Forward-Cron-Secret'), env.FORWARD_CRON_SECRET)) return response(403);
      let step = 'getMe';
      const json = (data, status = 200) => new Response(JSON.stringify(data), { status,
        headers: { 'Content-Type': 'application/json' } });
      try {
        const me = await telegram('getMe', {});
        if (me.username?.toLowerCase() !== 'videoforwarbot') return json({ ok: false, step, reason: 'wrong_bot' }, 409);
        if (String(me.id) === owner) return json({ ok: false, step: 'ownerId', reason: 'owner_id_is_bot_id' }, 409);
        step = 'getWebhookInfo';
        const current = await telegram('getWebhookInfo', {});
        const target = env.SUPABASE_URL + '/functions/v1/forward-webhook';
        if (current.url && current.url !== target) return json({ ok: false, step, reason: 'another_webhook_registered' }, 409);
        step = 'setWebhook';
        await telegram('setWebhook', { url: target, secret_token: env.FORWARD_WEBHOOK_SECRET,
          allowed_updates: ['message', 'callback_query'], max_connections: 1, drop_pending_updates: false });
        step = 'nativeMenu';
        let menuPending = false;
        try { await registerMenu(); }
        catch (error) {
          if (error instanceof TelegramError && error.code === 400) menuPending = true;
          else throw error;
        }
        step = 'verifyWebhook';
        const verified = await telegram('getWebhookInfo', {});
        return json({ ok: verified.url === target, step, menu_pending: menuPending,
          pending_updates: verified.pending_update_count || 0,
          instruction: 'Open @VideoForwarbot and send /start. Native menu registers after the first owner message.' });
      } catch (error) {
        return json({ ok: false, step, telegram_code: error instanceof TelegramError ? error.code : null,
          reason: 'request_failed' }, 502);
      }
    },

    async tick(request) {
      if (request.method !== 'POST') return response(405);
      if (!valid) return response(503);
      if (!await matches(request.headers.get('X-Forward-Cron-Secret'), env.FORWARD_CRON_SECRET)) return response(403);
      let batch;
      const started = now();
      try {
        batch = await rpc('fb_claim_batch', { p_owner: owner });
        if (!batch) return response();
        for (let index = 0; index < batch.posts.length; index++) {
          if (index) await sleep(1100);
          if (now() - started > 75000) break; // Leave enough time to persist/release before runtime timeout.
          const post = batch.posts[index];
          const begun = await rpc('fb_begin_post', { p_owner: owner, p_id: post.id, p_claim: batch.claim_token });
          if (!begun) break; // Pause, disconnect, removal or expired lease: no further sends.
          let status = 'uncertain', message = null;
          try {
            const result = await telegram('copyMessage', { chat_id: post.destination_id,
              from_chat_id: post.owner_id, message_id: post.source_message_id });
            if (Number.isSafeInteger(result?.message_id)) { status = 'sent'; message = result.message_id; }
          } catch (error) {
            if (error instanceof TelegramError && error.code >= 400 && error.code < 500) status = 'failed';
          }
          await rpc('fb_finish', { p_owner: owner, p_id: post.id, p_claim: batch.claim_token, p_status: status, p_message: message });
          if (status !== 'sent') break; // Do not flood Telegram after a rejection, rate limit or uncertain response.
        }
        return response();
      } catch { return response(503); }
      finally {
        if (batch?.claim_token) {
          try { await rpc('fb_release_batch', { p_owner: owner, p_claim: batch.claim_token }); }
          catch { /* Unattempted reservations are recovered after lease expiry by the next tick. */ }
        }
      }
    },
  };
}
