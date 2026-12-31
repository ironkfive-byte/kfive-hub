// Cloudflare Pages Function: /api/track
// Real-time click & reaction tracker backed by existing Cloudflare D1 (binding: DB)
// POST (public): increments daily click count for (day_kst, artist, title, tab)
// GET (admin password protected): returns today & 7-day top clicked items and artists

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

function getKstDateStr(offsetDays = 0) {
  const ms = Date.now() + 9 * 3600 * 1000 + offsetDays * 86400 * 1000;
  return new Date(ms).toISOString().slice(0, 10);
}

async function ensureTrackTable(db) {
  await db.prepare(
    'CREATE TABLE IF NOT EXISTS click_stats (' +
    'day TEXT NOT NULL, ' +
    'artist TEXT NOT NULL, ' +
    'title TEXT NOT NULL, ' +
    'tab TEXT NOT NULL, ' +
    'cover TEXT DEFAULT \'\', ' +
    'clicks INTEGER NOT NULL DEFAULT 0, ' +
    'updated_at TEXT NOT NULL, ' +
    'PRIMARY KEY (day, artist, title, tab))'
  ).run();
}

function checkAuth(request, env) {
  const expected = String((env && env.ADMIN_PASSWORD) || '').trim();
  if (!expected) return { ok: false, status: 503, error: 'admin_password_not_set' };
  const provided = String(request.headers.get('X-Admin-Password') || '').trim();
  if (!provided || provided !== expected) return { ok: false, status: 401, error: 'unauthorized' };
  return { ok: true };
}

export async function onRequestPost(context) {
  const { request, env } = context;
  if (!env || !env.DB) {
    return jsonResponse({ ok: false, error: 'db_not_bound' }, 200);
  }
  let body;
  try {
    body = await request.json();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'invalid_json' }, 400);
  }

  if (body && body.action === 'reset') {
    const auth = checkAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);
    try {
      await ensureTrackTable(env.DB);
      await env.DB.prepare('DELETE FROM click_stats').run();
      return jsonResponse({ ok: true, reset: true });
    } catch (err) {
      return jsonResponse({ ok: false, error: 'reset_failed' }, 500);
    }
  }

  const artist = String((body && body.artist) || '').trim().slice(0, 80);
  const title = String((body && body.title) || '').trim().slice(0, 140);
  const tab = String((body && body.tab) || 'POB').trim().slice(0, 24);
  const cover = String((body && body.cover) || '').trim().slice(0, 500);

  if (!artist && !title) {
    return jsonResponse({ ok: false, error: 'empty_payload' }, 400);
  }

  try {
    await ensureTrackTable(env.DB);
    const day = getKstDateStr(0);
    const nowIso = new Date().toISOString();
    await env.DB.prepare(
      'INSERT INTO click_stats (day, artist, title, tab, cover, clicks, updated_at) ' +
      'VALUES (?, ?, ?, ?, ?, 1, ?) ' +
      'ON CONFLICT(day, artist, title, tab) DO UPDATE SET ' +
      'clicks = click_stats.clicks + 1, ' +
      'cover = CASE WHEN excluded.cover != \'\' THEN excluded.cover ELSE click_stats.cover END, ' +
      'updated_at = excluded.updated_at'
    ).bind(day, artist || title, title, tab, cover, nowIso).run();
    return jsonResponse({ ok: true });
  } catch (err) {
    return jsonResponse({ ok: false, error: 'track_failed' }, 500);
  }
}

export async function onRequestGet(context) {
  const { request, env } = context;
  if (!env || !env.DB) {
    return jsonResponse({ ok: true, db_connected: false, today: getKstDateStr(0), today_total: 0, week_total: 0, top_today: [], top_7d: [], top_artists_7d: [] });
  }
  const auth = checkAuth(request, env);
  if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);

  try {
    await ensureTrackTable(env.DB);
    const today = getKstDateStr(0);
    const weekStart = getKstDateStr(-6);

    const todaySumRow = await env.DB.prepare(
      'SELECT COALESCE(SUM(clicks), 0) AS total FROM click_stats WHERE day = ?'
    ).bind(today).first();

    const weekSumRow = await env.DB.prepare(
      'SELECT COALESCE(SUM(clicks), 0) AS total FROM click_stats WHERE day >= ?'
    ).bind(weekStart).first();

    const topTodayRes = await env.DB.prepare(
      'SELECT artist, title, tab, cover, clicks, updated_at ' +
      'FROM click_stats WHERE day = ? ' +
      'ORDER BY clicks DESC, updated_at DESC LIMIT 20'
    ).bind(today).all();

    const top7dRes = await env.DB.prepare(
      'SELECT artist, title, tab, MAX(cover) AS cover, SUM(clicks) AS clicks, MAX(updated_at) AS updated_at ' +
      'FROM click_stats WHERE day >= ? ' +
      'GROUP BY artist, title, tab ' +
      'ORDER BY clicks DESC, updated_at DESC LIMIT 20'
    ).bind(weekStart).all();

    const topArtistsRes = await env.DB.prepare(
      'SELECT artist, MAX(cover) AS cover, SUM(clicks) AS clicks, ' +
      'SUM(CASE WHEN day = ? THEN clicks ELSE 0 END) AS today_clicks ' +
      'FROM click_stats WHERE day >= ? ' +
      'GROUP BY artist ' +
      'ORDER BY clicks DESC, today_clicks DESC LIMIT 15'
    ).bind(today, weekStart).all();

    return jsonResponse({
      ok: true,
      db_connected: true,
      today,
      week_start: weekStart,
      today_total: Number((todaySumRow && todaySumRow.total) || 0),
      week_total: Number((weekSumRow && weekSumRow.total) || 0),
      top_today: topTodayRes.results || [],
      top_7d: top7dRes.results || [],
      top_artists_7d: topArtistsRes.results || [],
    });
  } catch (err) {
    return jsonResponse({ ok: false, error: 'db_error' }, 500);
  }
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
