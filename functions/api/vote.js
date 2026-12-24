// Cloudflare Pages Function: /api/vote
// Hybrid Weekly Pick Voting API backed by Cloudflare D1 (binding name: DB)
// Auto-creates tables on first request — zero manual SQL setup required.

function getKstNow() {
  return new Date(Date.now() + 9 * 60 * 60 * 1000);
}

function formatDateYmd(d) {
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, '0');
  const day = String(d.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function getIsoWeekKey(kstDate) {
  const d = new Date(Date.UTC(kstDate.getUTCFullYear(), kstDate.getUTCMonth(), kstDate.getUTCDate()));
  const dayNum = d.getUTCDay() || 7;
  d.setUTCDate(d.getUTCDate() + 4 - dayNum);
  const yearStart = new Date(Date.UTC(d.getUTCFullYear(), 0, 1));
  const weekNo = Math.ceil((((d - yearStart) / 86400000) + 1) / 7);
  return `${d.getUTCFullYear()}-W${String(weekNo).padStart(2, '0')}`;
}

async function sha256Hex(str) {
  const data = new TextEncoder().encode(str);
  const hashBuf = await crypto.subtle.digest('SHA-256', data);
  return Array.from(new Uint8Array(hashBuf))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

async function ensureTables(db) {
  await db.batch([
    db.prepare(
      'CREATE TABLE IF NOT EXISTS weekly_votes (' +
      'week_key TEXT NOT NULL, ' +
      'artist_id TEXT NOT NULL, ' +
      'votes INTEGER NOT NULL DEFAULT 0, ' +
      'PRIMARY KEY (week_key, artist_id))'
    ),
    db.prepare(
      'CREATE TABLE IF NOT EXISTS weekly_vote_logs (' +
      'week_key TEXT NOT NULL, ' +
      'vote_date TEXT NOT NULL, ' +
      'voter_hash TEXT NOT NULL, ' +
      'artist_id TEXT NOT NULL, ' +
      'created_at TEXT NOT NULL, ' +
      'PRIMARY KEY (week_key, vote_date, voter_hash))'
    ),
  ]);
}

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

async function fetchStandings(db, weekKey) {
  const res = await db
    .prepare('SELECT artist_id, votes FROM weekly_votes WHERE week_key = ? ORDER BY votes DESC, artist_id ASC')
    .bind(weekKey)
    .all();
  const votes = {};
  let totalVotes = 0;
  let leaderId = '';
  for (const row of (res.results || [])) {
    const cnt = Number(row.votes || 0);
    votes[row.artist_id] = cnt;
    totalVotes += cnt;
    if (!leaderId && cnt > 0) leaderId = row.artist_id;
  }
  return { votes, totalVotes, leaderId };
}

export async function onRequestGet(context) {
  const { request, env } = context;
  const kstNow = getKstNow();
  const weekKey = getIsoWeekKey(kstNow);
  const prevKst = new Date(kstNow.getTime() - 7 * 86400000);
  const prevWeekKey = getIsoWeekKey(prevKst);
  const todayStr = formatDateYmd(kstNow);
  const url = new URL(request.url);

  if (!env || !env.DB) {
    return jsonResponse({
      ok: true,
      db_connected: false,
      week_key: weekKey,
      prev_week_key: prevWeekKey,
      votes: {},
      total_votes: 0,
      prev_winner_id: '',
      voted_today: false,
    });
  }

  try {
    await ensureTables(env.DB);
    const current = await fetchStandings(env.DB, weekKey);
    const prev = await fetchStandings(env.DB, prevWeekKey);

    // Optional CSV export for Google Sheets / Excel tracking
    if (url.searchParams.get('format') === 'csv') {
      const lines = ['rank,artist_id,votes,week_key'];
      const entries = Object.entries(current.votes).sort((a, b) => b[1] - a[1]);
      entries.forEach(([aid, cnt], i) => {
        lines.push(`${i + 1},"${String(aid).replace(/"/g, '""')}",${cnt},${weekKey}`);
      });
      return new Response('\uFEFF' + lines.join('\n') + '\n', {
        status: 200,
        headers: {
          'Content-Type': 'text/csv; charset=utf-8',
          'Content-Disposition': `attachment; filename="weekly_votes_${weekKey}.csv"`,
          'Cache-Control': 'no-store',
        },
      });
    }

    const clientIp = request.headers.get('CF-Connecting-IP') || request.headers.get('X-Forwarded-For') || 'anon';
    const voterHash = await sha256Hex(`${clientIp}|${todayStr}|${weekKey}`);
    const logRow = await env.DB
      .prepare('SELECT artist_id FROM weekly_vote_logs WHERE week_key = ? AND vote_date = ? AND voter_hash = ?')
      .bind(weekKey, todayStr, voterHash)
      .first();

    return jsonResponse({
      ok: true,
      db_connected: true,
      week_key: weekKey,
      prev_week_key: prevWeekKey,
      votes: current.votes,
      total_votes: current.totalVotes,
      leader_id: current.leaderId,
      prev_winner_id: prev.leaderId,
      voted_today: !!logRow,
      voted_artist_id: logRow ? logRow.artist_id : '',
    });
  } catch (err) {
    return jsonResponse({ ok: false, db_connected: false, error: 'db_error', week_key: weekKey }, 500);
  }
}

export async function onRequestPost(context) {
  const { request, env } = context;
  const kstNow = getKstNow();
  const weekKey = getIsoWeekKey(kstNow);
  const todayStr = formatDateYmd(kstNow);

  if (!env || !env.DB) {
    return jsonResponse({ ok: false, db_connected: false, error: 'db_not_bound' }, 503);
  }

  let body;
  try {
    body = await request.json();
  } catch (e) {
    return jsonResponse({ ok: false, error: 'invalid_json' }, 400);
  }

  const artistId = String((body && body.artist_id) || '').trim();
  if (!artistId || artistId.length > 60) {
    return jsonResponse({ ok: false, error: 'invalid_artist' }, 400);
  }

  try {
    await ensureTables(env.DB);
    const clientIp = request.headers.get('CF-Connecting-IP') || request.headers.get('X-Forwarded-For') || 'anon';
    const voterHash = await sha256Hex(`${clientIp}|${todayStr}|${weekKey}`);

    const existing = await env.DB
      .prepare('SELECT artist_id FROM weekly_vote_logs WHERE week_key = ? AND vote_date = ? AND voter_hash = ?')
      .bind(weekKey, todayStr, voterHash)
      .first();

    if (existing) {
      const current = await fetchStandings(env.DB, weekKey);
      return jsonResponse(
        {
          ok: false,
          error: 'already_voted_today',
          week_key: weekKey,
          votes: current.votes,
          total_votes: current.totalVotes,
          voted_today: true,
          voted_artist_id: existing.artist_id,
        },
        429
      );
    }

    await env.DB.batch([
      env.DB
        .prepare('INSERT INTO weekly_vote_logs (week_key, vote_date, voter_hash, artist_id, created_at) VALUES (?, ?, ?, ?, ?)')
        .bind(weekKey, todayStr, voterHash, artistId, kstNow.toISOString()),
      env.DB
        .prepare(
          'INSERT INTO weekly_votes (week_key, artist_id, votes) VALUES (?, ?, 1) ' +
          'ON CONFLICT(week_key, artist_id) DO UPDATE SET votes = votes + 1'
        )
        .bind(weekKey, artistId),
    ]);

    const updated = await fetchStandings(env.DB, weekKey);
    return jsonResponse({
      ok: true,
      db_connected: true,
      week_key: weekKey,
      votes: updated.votes,
      total_votes: updated.totalVotes,
      leader_id: updated.leaderId,
      voted_today: true,
      voted_artist_id: artistId,
    });
  } catch (err) {
    return jsonResponse({ ok: false, error: 'vote_failed' }, 500);
  }
}

export async function onRequestOptions() {
  return new Response(null, {
    status: 204,
    headers: {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
    },
  });
}
