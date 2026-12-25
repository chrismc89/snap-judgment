'use strict';

// Shows the newest locked calls and the last two weeks of results from data/scorecard.json.
// Python made and graded every call in it; this page only picks weeks, filters rows and adds
// them up. Labels and helpers from shared.js are loaded first.

let data;
let blocks; // One week and one record each, so no total can mix records.
let block;
let version;
let filter = 'all';

// Reading rows

// A "no call" player without a result yet is pending, so each player is in one group only.
const resultOf = (row) => (hasResult(row) ? row[version].grade : 'pending');
const inBlock = (item, b) => item.week === b.week && item.record === b.record;
const rowsIn = (b) => data.calls.filter((row) => inBlock(row, b));
const recentWeeks = () => [...new Set(blocks.map((b) => b.week))];

const newestLockedWeek = () =>
  data.locked_games.length ? Math.max(...data.locked_games.map((g) => g.week)) : null;

// The two newest weeks with a result, newest first, and in each week locked before backtest.
function buildBlocks() {
  const graded = new Set(data.calls.filter(hasResult).map((row) => row.week));
  const weeks = [...graded].sort((a, b) => b - a).slice(0, 2);
  const locked = data.locked_games.map((game) => ({ ...game, record: 'locked' }));
  const items = [...data.calls, ...data.left_out, ...locked];
  return weeks
    .flatMap((week) => ['locked', 'backtest'].map((record) => ({ week, record })))
    .filter((b) => items.some((item) => inBlock(item, b)))
    .map((b) => ({
      ...b,
      id: `${b.record}-${b.week}`,
      label: `Week ${b.week} · ${RECORDS[b.record]}`,
    }));
}

function callsFirst(rows) {
  const noCall = (row) => Number(row[version].call === 'no_call');
  return [...rows].sort((a, b) => noCall(a) - noCall(b) || a.team.localeCompare(b.team));
}

// Text

const timeZone = 'America/New_York';
// Swedish dates are written like the data date, 2026-12-23, so the two can be compared.
const easternDate = (iso) => new Date(iso).toLocaleDateString('sv-SE', { timeZone });

function kickoffText(iso) {
  const time = new Date(iso);
  const day = { weekday: 'long', month: 'long', day: 'numeric', timeZone };
  const hour = { hour: 'numeric', minute: '2-digit', timeZone };
  return `${time.toLocaleDateString('en-US', day)}, ${time.toLocaleTimeString('en-US', hour)} ET`;
}

const notGraded = (players) =>
  `${plural(players.length, 'player')} not graded: ` +
  `${players.map((p) => `${p.name}, ${p.team} (${p.reason})`).join('; ')}.`;

function personHtml(row) {
  const { call } = row[version];
  const result = resultOf(row);
  const position = row.position ? `${esc(row.position)}, ` : '';
  const evidence = [
    esc(row.status),
    `Last practice: ${PRACTICE[row.practice] ?? NOT_LISTED}`,
    ...(row.injury ? [esc(row.injury)] : []),
  ].join(' · ');
  // A player who changes teams midweek can have two rows, so the game is part of the key.
  return `<li data-key="${esc(row.game_id)} ${esc(row.gsis_id)}">
    <div>
      <p><strong class="name">${esc(row.name)}</strong> <span class="small">${position}${esc(row.team)}</span></p>
      <p class="small evidence">${evidence}</p>
      <p class="small actual">Actual: ${actualLines(row).join(', ')}</p>
    </div>
    <div class="outcome">
      <strong class="call">${CALLS[call]}</strong>
      <span class="tag t-${result}"${result === call ? ' hidden' : ''}>${RESULTS[result]}</span>
    </div>
  </li>`;
}

// Locked calls

function gameHtml(game) {
  const [, , away, home] = game.game_id.split('_');
  const rows = data.calls.filter((r) => r.record === 'locked' && r.game_id === game.game_id);
  const lost = data.left_out.filter((p) => p.record === 'locked' && p.game_id === game.game_id);
  const kickoff = rows[0]?.kickoff;
  return `<article class="card game" data-game="${esc(game.game_id)}">
    <div class="ph">
      <h3>${esc(away)} at ${esc(home)}</h3>
      <span class="tag t-locked">${RECORDS.locked}</span>
    </div>
    ${kickoff ? `<p class="small kickoff">${kickoffText(kickoff)}</p>` : ''}
    ${
      rows.length
        ? `<ul class="people">${callsFirst(rows).map(personHtml).join('')}</ul>`
        : '<p class="empty">This game has no calls to show.</p>'
    }
    ${lost.length ? `<p class="small after">${esc(notGraded(lost))}</p>` : ''}
  </article>`;
}

// The file has no kickoff for a game with no players, so that game can't be compared.
function showDataAge(games) {
  const later = games.filter((game) =>
    data.calls.some(
      (r) =>
        r.record === 'locked' &&
        r.game_id === game.game_id &&
        r.kickoff &&
        easternDate(r.kickoff) > data.data_date,
    ),
  );
  let which = later.length === games.length ? 'these games' : 'some of these games';
  if (games.length === 1) which = 'this game';
  $('dataAge').hidden = !later.length;
  $('dataAge').textContent =
    `Snap counts and results are as of ${dateText(data.data_date)}, before ${which}.`;
}

function showLocked() {
  const week = newestLockedWeek();
  const games = data.locked_games.filter((game) => game.week === week);
  $('lockedTitle').textContent = week === null ? 'Locked calls' : `Week ${week} locked calls`;
  $('lockedEmpty').hidden = games.length > 0;
  $('games').innerHTML = games.map(gameHtml).join('');

  const other = { week, record: 'backtest' };
  // A game whose only players were left out is in `left_out` but not in `calls`.
  const others = [...rowsIn(other), ...data.left_out.filter((p) => inBlock(p, other))];
  const n = new Set(others.map((item) => item.game_id)).size;
  const [verb, whose] = n === 1 ? ["doesn't", 'Its'] : ["don't", 'Their'];
  $('notLocked').hidden = !n;
  $('notLocked').textContent =
    `${plural(n, 'other game')} from week ${week} with listed players ${verb} count as locked. ` +
    `${whose} players are ` +
    `${recentWeeks().includes(week) ? 'listed below' : 'on the full scorecard'}, under Backtest.`;

  showDataAge(games);
}

// Results

function barHtml(label, n, total) {
  return `<p class="bar"><span>${label}</span><span>${pct(n, total)}${total ? ` (${ratio(n, total)})` : ''}</span></p>
    <div class="meter"><i style="width:${total ? (n / total) * 100 : 0}%"></i></div>`;
}

function blockHtml(b) {
  const t = totals(rowsIn(b), version);
  const [first, last] = data.tuned_weeks;
  const tuned = b.record === 'backtest' && b.week >= first && b.week <= last;
  const lines = [
    t.players
      ? `No call on ${num(t.players - t.calls)} of ${plural(t.players, 'player')}`
      : 'No players with results',
    ...(t.pending ? [`${num(t.pending)} pending, not counted`] : []),
  ];
  return `<article class="block" data-block="${esc(b.id)}">
    <h3>${esc(b.label)}</h3>
    <p class="big">${pct(t.correct, t.calls)}</p>
    <p class="score">${t.calls ? `${ratio(t.correct, t.calls)} ${version} calls correct` : 'No graded calls'}</p>
    ${barHtml(`${version} calls`, t.correct, t.calls)}
    ${barHtml('"Always plays" on the same players', t.baseline, t.calls)}
    ${lines.map((line) => `<p class="small line">${line}</p>`).join('')}
    ${tuned ? `<p class="small line tuned">v2 was chosen on ${weeksText(first, last)}, so its score on those weeks is flattering.</p>` : ''}
  </article>`;
}

function showWeeks() {
  $('weeks').innerHTML = recentWeeks()
    .map((week) => `<div>${blocks.filter((b) => b.week === week).map(blockHtml).join('')}</div>`)
    .join('');
}

// Player list

// Suggests only a step that would bring players back.
function wayOut(clearingHelps, allHelps) {
  if (clearingHelps && allHelps) return 'Clear the search or choose All.';
  if (clearingHelps) return 'Clear the search.';
  return allHelps ? 'Choose All.' : 'Clear the search and choose All.';
}

function showList() {
  const rows = rowsIn(block);
  const query = $('search').value.trim().toLowerCase();
  const matches = (row) =>
    row.name.toLowerCase().includes(query) || row.team.toLowerCase() === query;
  const inFilter = rows.filter((r) => filter === 'all' || resultOf(r) === filter);
  const found = inFilter.filter(matches);

  for (const button of $('filters').children) {
    const name = button.dataset.filter;
    const n = name === 'all' ? rows.length : rows.filter((r) => resultOf(r) === name).length;
    button.querySelector('span').textContent = num(n);
    button.setAttribute('aria-pressed', name === filter);
  }
  $('listRecord').textContent = `${block.label} · ${version}`;
  $('matchCount').textContent = `Showing ${num(found.length)} of ${plural(rows.length, 'player')}`;
  $('list').innerHTML = callsFirst(found).map(personHtml).join('');
  $('listEmpty').hidden = found.length > 0;
  $('listEmpty').textContent = rows.length
    ? `No players match. ${wayOut(inFilter.length > 0, rows.some(matches))}`
    : 'There are no calls to show for these games.';

  const lost = data.left_out.filter((p) => inBlock(p, block));
  $('leftOut').hidden = !lost.length;
  $('leftOut').textContent = notGraded(lost);
}

// Everything that depends on the version. Buttons are updated in place, never rebuilt, so
// they keep keyboard focus.

function showVersion() {
  for (const button of $('versions').children) {
    button.setAttribute('aria-pressed', button.dataset.version === version);
  }
  showLocked();
  showWeeks();
  if (block) showList();
}

function showFixedParts() {
  const date = dateText(data.data_date);
  $('badge').textContent = `Real ${data.season} data · as of ${date}`;
  $('footerDate').textContent = `, data as of ${date}`;
  const weeks = recentWeeks().reverse();
  const names = `${weeks.length === 1 ? 'week' : 'weeks'} ${weeks.join(' and ')}`;
  $('resultsTitle').textContent = weeks.length ? `Results for ${names}` : 'No results yet';
  $('playersTitle').textContent = weeks.length ? `Players in ${names}` : 'No results yet';
  $('block').innerHTML = blocks
    .map((b) => `<option value="${esc(b.id)}">${esc(b.label)}</option>`)
    .join('');
}

function announceVersion() {
  const scores = blocks.map((b) => {
    const t = totals(rowsIn(b), version);
    const score = t.calls
      ? `${num(t.correct)} of ${plural(t.calls, 'call')} correct, ${pct(t.correct, t.calls)}`
      : 'No graded calls';
    return `${b.label}: ${score}.`;
  });
  $('announce').textContent = [`Showing ${version}.`, ...scores].join(' ');
}

function announceList(what) {
  $('announce').textContent = `${what}. ${$('matchCount').textContent}.`;
}

function connectControls() {
  $('versions').addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    version = button.dataset.version;
    showVersion();
    announceVersion();
  });
  $('block').addEventListener('change', (event) => {
    block = blocks.find((b) => b.id === event.target.value);
    showList();
    announceList(block.label);
  });
  $('filters').addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    filter = button.dataset.filter;
    showList();
    announceList(button.textContent);
  });
  $('search').addEventListener('input', () => {
    showList();
    announceList('Search');
  });
}

// Start

async function start() {
  try {
    const response = await fetch('data/scorecard.json');
    if (!response.ok) throw new Error(`data/scorecard.json: HTTP ${response.status}`);
    data = await response.json();
    if (data?.schema !== SCHEMA) throw new Error(`unknown schema: ${data?.schema}`);
    version = data.rule_version;
    blocks = buildBlocks();
    block = blocks[0];
    showFixedParts();
    showVersion();
  } catch (error) {
    console.error(error);
    $('footerDate').textContent = '';
    $('status').textContent =
      "The scorecard data didn't load, so there are no calls to show. Try reloading the page.";
    return;
  }
  connectControls();
  $('status').hidden = true;
  for (const element of document.querySelectorAll('.needs-data')) {
    // With no results there are no players to list.
    element.hidden = !block && ['#players', 'players'].includes(element.hash || element.id);
  }
}

start();
