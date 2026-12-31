// Cloudflare Pages Function: /api/admin
// Password-protected Admin Overrides API backed by existing Cloudflare D1 (binding: DB)
// Stores: covers, manual_events, weekly_candidates, manual_mvs, calendar_events

const ALLOWED_KEYS = ['covers', 'manual_events', 'weekly_candidates', 'manual_mvs', 'calendar_events', 'site_settings', 'custom_artists', 'hidden_events', 'event_deadlines', 'custom_pob_events'];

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

async function ensureAdminTable(db) {
  await db.prepare(
    'CREATE TABLE IF NOT EXISTS admin_overrides (' +
    'key TEXT PRIMARY KEY, ' +
    'value TEXT NOT NULL, ' +
    'updated_at TEXT NOT NULL)'
  ).run();
}

async function readAllOverrides(db) {
  await ensureAdminTable(db);
  const res = await db.prepare('SELECT key, value, updated_at FROM admin_overrides').all();
  const out = {
    covers: { artists: {}, albums: {} },
    manual_events: [],
    weekly_candidates: [],
    manual_mvs: { videos: [], jpop_videos: [] },
    calendar_events: [],
    site_settings: { show_reorder_tab: false },
    custom_artists: [],
    hidden_events: [],
    event_deadlines: {},
    custom_pob_events: [],
  };
  for (const row of (res.results || [])) {
    if (!ALLOWED_KEYS.includes(row.key)) continue;
    try {
      out[row.key] = JSON.parse(row.value);
    } catch (e) {}
  }
  return out;
}

function checkAuth(request, env) {
  const expected = String((env && env.ADMIN_PASSWORD) || '').trim();
  if (!expected) return { ok: false, status: 503, error: 'admin_password_not_set' };
  const provided = String(request.headers.get('X-Admin-Password') || '').trim();
  if (!provided || provided !== expected) return { ok: false, status: 401, error: 'unauthorized' };
  return { ok: true };
}

export async function onRequestGet(context) {
  const { request, env } = context;
  if (!env || !env.DB) {
    return jsonResponse({ ok: true, db_connected: false, overrides: { covers: { artists: {}, albums: {} }, manual_events: [], weekly_candidates: [], manual_mvs: { videos: [], jpop_videos: [] }, calendar_events: [], site_settings: { show_reorder_tab: false }, custom_artists: [], hidden_events: [], event_deadlines: {}, custom_pob_events: [] } });
  }
  const url = new URL(request.url);
  const isPublic = url.searchParams.get('public') === '1';
  if (!isPublic) {
    const auth = checkAuth(request, env);
    if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);
  }
  try {
    const overrides = await readAllOverrides(env.DB);
    return jsonResponse({ ok: true, db_connected: true, overrides });
  } catch (err) {
    return jsonResponse({ ok: false, error: 'db_error' }, 500);
  }
}

export async function onRequestPost(context) {
  const { request, env } = context;
  if (!env || !env.DB) {
    return jsonResponse({ ok: false, error: 'db_not_bound' }, 503);
  }
  const auth = checkAuth(request, env);
  if (!auth.ok) return jsonResponse({ ok: false, error: auth.error }, auth.status);

  let body;
  try {
    body = await request.json();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'invalid_json' }, 400);
  }

  if (body && body.action === 'verify') {
    const overrides = await readAllOverrides(env.DB);
    return jsonResponse({ ok: true, verified: true, overrides });
  }

  const key = String((body && body.key) || '').trim();
  if (!ALLOWED_KEYS.includes(key)) {
    return jsonResponse({ ok: false, error: 'invalid_key' }, 400);
  }
  if (typeof body.value === 'undefined') {
    return jsonResponse({ ok: false, error: 'missing_value' }, 400);
  }

  try {
    await ensureAdminTable(env.DB);
    const nowIso = new Date().toISOString();
    await env.DB.prepare(
      'INSERT INTO admin_overrides (key, value, updated_at) VALUES (?, ?, ?) ' +
      'ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at'
    ).bind(key, JSON.stringify(body.value), nowIso).run();

    const overrides = await readAllOverrides(env.DB);
    return jsonResponse({ ok: true, saved: key, updated_at: nowIso, overrides });
  } catch (err) {
    return jsonResponse({ ok: false, error: 'save_failed' }, 500);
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
