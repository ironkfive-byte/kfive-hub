// Cloudflare Pages Function: /api/talk
// Live Fan Cheer, POB Review & Photocard Trade 1-Line Talk backed by Cloudflare D1 (binding: DB)

const ALLOWED_TAGS = ['응원', '특전후기', '포카교환'];
const SPAM_RE = /(https?:\/\/|www\.|bit\.ly|t\.me\/|open\.kakao\.com\/o\/|카지노|토토|바카라|성인|대출|도박)/i;
const BAD_WORDS_RE = /(시발|씨발|병신|개새끼|지랄|존나|fuck|shit|bitch)/i;

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      'Access-Control-Allow-Origin': '*',
    },
  });
}

function normArtistKey(s) {
  return String(s || '')
    .toLowerCase()
    .replace(/[`'"]/g, '')
    .replace(/[\s\(\)\[\]\-_·•.,:/&×+~!*＜＞<>]+/g, '');
}

async function hashIp(ip) {
  const data = new TextEncoder().encode('kfive-talk:' + String(ip || 'unknown'));
  const buf = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(buf)).slice(0, 12).map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function ensureTalkTable(db) {
  await db.prepare(
    'CREATE TABLE IF NOT EXISTS fan_talks (' +
    'id INTEGER PRIMARY KEY AUTOINCREMENT, ' +
    'tag TEXT NOT NULL, ' +
    'artist TEXT NOT NULL, ' +
    'artist_key TEXT NOT NULL, ' +
    'nickname TEXT NOT NULL, ' +
    'message TEXT NOT NULL, ' +
    'likes INTEGER NOT NULL DEFAULT 0, ' +
    'is_pinned INTEGER NOT NULL DEFAULT 0, ' +
    'ip_hash TEXT NOT NULL, ' +
    'created_at TEXT NOT NULL)'
  ).run();
}

function checkAdminAuth(request, env) {
  const expected = String((env && env.ADMIN_PASSWORD) || '').trim();
  if (!expected) return { ok: false, status: 503, error: 'admin_password_not_set' };
  const provided = String(request.headers.get('X-Admin-Password') || '').trim();
  if (!provided || provided !== expected) return { ok: false, status: 401, error: 'unauthorized' };
  return { ok: true };
}

export async function onRequestGet(context) {
  const { request, env } = context;
  if (!env || !env.DB) {
    return jsonResponse({ ok: true, db_connected: false, items: [] });
  }
  try {
    await ensureTalkTable(env.DB);
    const url = new URL(request.url);
    const artist = String(url.searchParams.get('artist') || '').trim();
    const tag = String(url.searchParams.get('tag') || '').trim();
    const limit = Math.min(Math.max(Number(url.searchParams.get('limit') || 40), 1), 100);

    const where = [];
    const binds = [];
    if (artist) {
      const ak = normArtistKey(artist);
      if (ak) {
        where.push('(artist_key = ? OR artist_key LIKE ?)');
        binds.push(ak, '%' + ak + '%');
      }
    }
    if (tag && ALLOWED_TAGS.includes(tag)) {
      where.push('tag = ?');
      binds.push(tag);
    }

    const sql =
      'SELECT id, tag, artist, nickname, message, likes, is_pinned, created_at FROM fan_talks ' +
      (where.length ? 'WHERE ' + where.join(' AND ') + ' ' : '') +
      'ORDER BY is_pinned DESC, id DESC LIMIT ?';
    binds.push(limit);

    const res = await env.DB.prepare(sql).bind(...binds).all();
    return jsonResponse({ ok: true, db_connected: true, items: res.results || [] });
  } catch (err) {
    return jsonResponse({ ok: false, error: 'db_error', items: [] }, 500);
  }
}

export async function onRequestPost(context) {
  const { request, env } = context;
  if (!env || !env.DB) {
    return jsonResponse({ ok: false, error: 'db_not_bound' }, 503);
  }
  let body;
  try {
    body = await request.json();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'invalid_json' }, 400);
  }

  const action = String((body && body.action) || 'post').trim();
  await ensureTalkTable(env.DB);

  if (action === 'delete') {
    const auth = checkAdminAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);
    const id = Number(body.id || 0);
    if (!id) return jsonResponse({ ok: false, error: 'invalid_id' }, 400);
    await env.DB.prepare('DELETE FROM fan_talks WHERE id = ?').bind(id).run();
    return jsonResponse({ ok: true, deleted: id });
  }

  if (action === 'pin') {
    const auth = checkAdminAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);
    const id = Number(body.id || 0);
    const pinned = body.is_pinned ? 1 : 0;
    if (!id) return jsonResponse({ ok: false, error: 'invalid_id' }, 400);
    await env.DB.prepare('UPDATE fan_talks SET is_pinned = ? WHERE id = ?').bind(pinned, id).run();
    return jsonResponse({ ok: true, id, is_pinned: pinned });
  }

  if (action === 'like') {
    const id = Number(body.id || 0);
    if (!id) return jsonResponse({ ok: false, error: 'invalid_id' }, 400);
    await env.DB.prepare('UPDATE fan_talks SET likes = likes + 1 WHERE id = ?').bind(id).run();
    const row = await env.DB.prepare('SELECT id, likes FROM fan_talks WHERE id = ?').bind(id).first();
    return jsonResponse({ ok: true, id, likes: row ? row.likes : 0 });
  }

  // Default: create new fan talk message
  const tag = ALLOWED_TAGS.includes(String(body.tag || '').trim()) ? String(body.tag).trim() : '응원';
  const artist = String(body.artist || '').trim().slice(0, 40) || 'ALL K-POP';
  const nickname = String(body.nickname || '').trim().slice(0, 20) || 'K-POP FAN';
  const message = String(body.message || '').replace(/\s+/g, ' ').trim().slice(0, 120);

  if (!message || message.length < 2) {
    return jsonResponse({ ok: false, error: 'empty_message' }, 400);
  }
  if (SPAM_RE.test(message) || SPAM_RE.test(nickname)) {
    return jsonResponse({ ok: false, error: 'spam_blocked' }, 400);
  }
  if (BAD_WORDS_RE.test(message) || BAD_WORDS_RE.test(nickname)) {
    return jsonResponse({ ok: false, error: 'profanity_blocked' }, 400);
  }

  const clientIp = request.headers.get('CF-Connecting-IP') || request.headers.get('X-Forwarded-For') || 'local';
  const ipHash = await hashIp(clientIp);

  // 30-second anti-flood cooldown per IP
  const recent = await env.DB.prepare(
    'SELECT created_at FROM fan_talks WHERE ip_hash = ? ORDER BY id DESC LIMIT 1'
  ).bind(ipHash).first();
  if (recent && recent.created_at) {
    const diffMs = Date.now() - Date.parse(recent.created_at);
    if (Number.isFinite(diffMs) && diffMs >= 0 && diffMs < 30000) {
      return jsonResponse({ ok: false, error: 'rate_limited', retry_after_sec: Math.ceil((30000 - diffMs) / 1000) }, 429);
    }
  }

  const nowIso = new Date().toISOString();
  const artistKey = normArtistKey(artist) || 'allkpop';
  const info = await env.DB.prepare(
    'INSERT INTO fan_talks (tag, artist, artist_key, nickname, message, likes, is_pinned, ip_hash, created_at) ' +
    'VALUES (?, ?, ?, ?, ?, 0, 0, ?, ?)'
  ).bind(tag, artist, artistKey, nickname, message, ipHash, nowIso).run();

  return jsonResponse({
    ok: true,
    item: {
      id: info && info.meta ? info.meta.last_row_id : Date.now(),
      tag,
      artist,
      nickname,
      message,
      likes: 0,
      is_pinned: 0,
      created_at: nowIso,
    },
  });
}

export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type, X-Admin-Password',
    },
  });
}
