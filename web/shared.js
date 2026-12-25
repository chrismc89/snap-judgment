'use strict';

// Labels and helpers used by both pages. Nothing here depends on a page's chosen view or version.

const SCHEMA = 1;
const RECORDS = { backtest: 'Backtest', locked: 'Locked before kickoff' };
const CALLS = { plays: 'Plays', sits: 'Sits', no_call: 'No call' };
const RESULTS = { correct: 'Correct', miss: 'Missed', no_call: 'No call', pending: 'Pending' };
const PRACTICE = { Full: 'Full', Limited: 'Limited', DNP: 'Did not practice' };
const NOT_LISTED = 'None listed';

// Text helpers

const $ = (id) => document.getElementById(id);
const ENTITIES = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const esc = (text) => String(text).replace(/[&<>"']/g, (c) => ENTITIES[c]);
const num = (n) => n.toLocaleString('en-US');
const pct = (n, total) => (total ? `${Math.round((n / total) * 100)}%` : '–');
// Non-breaking spaces keep a ratio on one line.
const ratio = (n, total) => `${num(n)}\u00a0/\u00a0${num(total)}`;
const plural = (n, noun) => `${num(n)} ${noun}${n === 1 ? '' : 's'}`;
const range = (first, last) => (first === last ? `${first}` : `${first}–${last}`);
const weeksText = (first, last) => `${first === last ? 'week' : 'weeks'} ${range(first, last)}`;

function dateText(isoDate) {
  const options = { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' };
  return new Date(`${isoDate}T00:00:00Z`).toLocaleDateString('en-US', options);
}

// Reading rows

const hasResult = (row) => row.played !== null;

function totals(rows, ver) {
  const done = rows.filter(hasResult);
  const called = done.filter((r) => r[ver].grade === 'correct' || r[ver].grade === 'miss');
  return {
    players: done.length,
    pending: rows.length - done.length,
    calls: called.length,
    correct: called.filter((r) => r[ver].grade === 'correct').length,
    baseline: called.filter((r) => r.played).length,
  };
}

function actualLines(row) {
  if (!hasResult(row)) return ['Pending'];
  if (!row.played) return ['Did not play'];
  const share = (percent) => (percent ? `${percent}%` : 'under 1%');
  const lines = [];
  if (row.offense_snaps) lines.push(`Offense ${share(row.offense_pct)}`);
  if (row.defense_snaps) lines.push(`Defense ${share(row.defense_pct)}`);
  if (row.st_snaps) lines.push(`Special teams ${plural(row.st_snaps, 'snap')}`);
  return lines;
}
