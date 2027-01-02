'use strict';

// Shows data/scorecard.json. Python made and graded every call in it; this page only
// filters the rows and adds them up.

const SCHEMA = 1;
const PAGE_SIZE = 24;
const RECORDS = { backtest: 'Backtest', locked: 'Locked before kickoff' };
const CALLS = { plays: 'Plays', sits: 'Sits', no_call: 'No call' };
const RESULTS = { correct: 'Correct', miss: 'Missed', no_call: 'No call', pending: 'Pending' };
const PRACTICE = { Full: 'Full', Limited: 'Limited', DNP: 'Did not practice' };
const NOT_LISTED = 'None listed';
// The View dropdown is in the headline and again in the call sheet. Both are one setting.
const VIEW_SELECTS = ['view', 'sheetView'];
const NOTHING_FOUND = {
  correct: 'No correct calls in this view.',
  miss: 'No missed calls in this view.',
  no_call: 'No players without a call in this view.',
  pending: 'No pending players in this view.',
};
// A practice of undefined means any practice status.
const SIGNAL_ROWS = [
  ['Questionable', 'Full'],
  ['Questionable', 'Limited'],
  ['Questionable', 'DNP'],
  ['Questionable', null],
  ['Doubtful', undefined],
];
// City and nickname for each abbreviation in the data. Names only: the data says who plays.
const TEAMS = {
  ARI: ['Arizona', 'Cardinals'],
  ATL: ['Atlanta', 'Falcons'],
  BAL: ['Baltimore', 'Ravens'],
  BUF: ['Buffalo', 'Bills'],
  CAR: ['Carolina', 'Panthers'],
  CHI: ['Chicago', 'Bears'],
  CIN: ['Cincinnati', 'Bengals'],
  CLE: ['Cleveland', 'Browns'],
  DAL: ['Dallas', 'Cowboys'],
  DEN: ['Denver', 'Broncos'],
  DET: ['Detroit', 'Lions'],
  GB: ['Green Bay', 'Packers'],
  HOU: ['Houston', 'Texans'],
  IND: ['Indianapolis', 'Colts'],
  JAX: ['Jacksonville', 'Jaguars'],
  KC: ['Kansas City', 'Chiefs'],
  LA: ['Los Angeles', 'Rams'],
  LAC: ['Los Angeles', 'Chargers'],
  LV: ['Las Vegas', 'Raiders'],
  MIA: ['Miami', 'Dolphins'],
  MIN: ['Minnesota', 'Vikings'],
  NE: ['New England', 'Patriots'],
  NO: ['New Orleans', 'Saints'],
  NYG: ['New York', 'Giants'],
  NYJ: ['New York', 'Jets'],
  PHI: ['Philadelphia', 'Eagles'],
  PIT: ['Pittsburgh', 'Steelers'],
  SEA: ['Seattle', 'Seahawks'],
  SF: ['San Francisco', '49ers'],
  TB: ['Tampa Bay', 'Buccaneers'],
  TEN: ['Tennessee', 'Titans'],
  WAS: ['Washington', 'Commanders'],
};

let data;
let views; // One record and one period each, so no total can mix records.
let view;
let version;
let filter = 'all';
// The team and game chosen for the call sheet. Empty means all, and at most one is set.
let team = '';
let game = '';
let shown = PAGE_SIZE;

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
// A "no call" player without a result yet is pending, so each player is in one group only.
const resultOf = (row) => (hasResult(row) ? row[version].grade : 'pending');
const isTuned = (row) => row.week >= data.tuned_weeks[0] && row.week <= data.tuned_weeks[1];
const inView = (item, v = view) =>
  item.record === v.record && (v.week === null || item.week === v.week);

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

// Everything in a view that names a game, including locked games with no listed players.
function itemsIn(v) {
  const locked = data.locked_games.map((item) => ({ ...item, record: 'locked' }));
  return [...data.calls, ...data.left_out, ...locked].filter((item) => inView(item, v));
}

const weeksIn = (record) => new Set(itemsIn({ record, week: null }).map((item) => item.week));

// A game ID ends with the away team, then the home team.
const teamsOf = (gameId) => gameId.split('_').slice(-2);
// A team missing from the list shows its abbreviation.
const teamName = (team) => TEAMS[team]?.join(' ') ?? team;
const nickname = (team) => TEAMS[team]?.[1] ?? team;
const gameText = (gameId) => teamsOf(gameId).map(nickname).join(' @ ');

function buildViews() {
  const weeks = { backtest: weeksIn('backtest'), locked: weeksIn('locked') };
  const make = (record, week) => ({
    id: `${record}-${week ?? 'season'}`,
    record,
    week,
    label: `${week === null ? 'Season to date' : `Week ${week}`} · ${RECORDS[record]}`,
    disabled: !weeks[record].size,
  });
  const newestFirst = [...new Set([...weeks.backtest, ...weeks.locked])].sort((a, b) => b - a);
  const list = [make('backtest', null), make('locked', null)];
  for (const week of newestFirst) {
    for (const record of ['backtest', 'locked']) {
      if (weeks[record].has(week)) list.push(make(record, week));
    }
  }
  return list;
}

// Parts that don't change with the controls

function showFixedParts() {
  const weeks = [...weeksIn('backtest'), ...weeksIn('locked')];
  const date = dateText(data.data_date);
  $('badge').textContent = [
    `Real ${data.season} data`,
    ...(weeks.length ? [weeksText(Math.min(...weeks), Math.max(...weeks))] : []),
    `as of ${date}`,
  ].join(' · ');
  $('footerDate').textContent = `, data as of ${date}`;

  const { v1, v2, seasons } = data.past;
  $('pastLabel').textContent = `${range(...seasons)} · Backtest on final injury reports`;
  $('pastPct').textContent = pct(v2.correct, v2.calls);
  $('pastText').textContent =
    `of v2 calls correct (${ratio(v2.correct, v2.calls)}), against ` +
    `${pct(v2.baseline_correct, v2.calls)} for always saying "plays"`;
  $('pastV1').textContent =
    `v1: ${pct(v1.correct, v1.calls)} (${ratio(v1.correct, v1.calls)}), ` +
    `against ${pct(v1.baseline_correct, v1.calls)}`;

  const options = views
    .map((v) => {
      const note = v.disabled ? ' (no games yet)' : '';
      return `<option value="${esc(v.id)}"${v.disabled ? ' disabled' : ''}>${esc(v.label)}${note}</option>`;
    })
    .join('');
  for (const id of VIEW_SELECTS) $(id).innerHTML = options;

  const missedPractice = data.calls.filter(
    (r) =>
      r.record === 'backtest' && isTuned(r) && r.status === 'Questionable' && r.practice === 'DNP',
  );
  const t = totals(missedPractice, 'v1');
  $('whyV2Card').hidden = !t.calls;
  $('whyV2').textContent =
    `v1 said "sits" for Questionable players who did not practice. In the backtest of ` +
    `${weeksText(...data.tuned_weeks)}, ${num(t.baseline)} of ${num(t.calls)} ` +
    `(${pct(t.baseline, t.calls)}) played, so v1 was right on ${pct(t.correct, t.calls)}. ` +
    (t.correct < t.baseline
      ? 'It did worse than the baseline on that group, so v2 makes no call there.'
      : 'v2 makes no call there.');
}

// Headline

function showHeadline(rows) {
  const t = totals(rows, version);
  $('headlineRecord').textContent = `${view.label} · ${version}`;
  $('correctPct').textContent = pct(t.correct, t.calls);
  $('correctCount').textContent = t.calls
    ? `${ratio(t.correct, t.calls)} calls`
    : 'No graded calls yet';
  $('basePct').textContent = pct(t.baseline, t.calls);
  $('baseCount').textContent = t.calls ? ratio(t.baseline, t.calls) : '';
  $('calledPct').textContent = pct(t.calls, t.players);
  $('calledCount').textContent = t.players
    ? `${ratio(t.calls, t.players)} players`
    : 'No results yet';
  $('pendingCount').textContent = t.pending ? `${num(t.pending)} pending, not counted` : '';
  const notes = headlineNotes(rows, t);
  $('notes').hidden = !notes.length;
  $('notes').innerHTML = notes.map((note) => `<p>${note}</p>`).join('');
}

function headlineNotes(rows, t) {
  const notes = [];
  if (t.calls) {
    const lift = (100 * (t.correct - t.baseline)) / t.calls;
    notes.push(
      `<strong>${lift > 0 ? '+' : ''}${lift.toFixed(1)} percentage points</strong> ` +
        `compared with always saying "plays".`,
    );
  }

  const q = totals(rows.filter((r) => r.status === 'Questionable'), version);
  const scores = `${pct(q.correct, q.calls)}, against ${pct(q.baseline, q.calls)} for "always plays"`;
  if (version === 'v2' && t.calls) {
    notes.push(
      `v2 always ties "always plays" on Questionable players` +
        `${q.calls ? ` (${pct(q.correct, q.calls)} each here)` : ''}, because "plays" is the only ` +
        `call it makes on them. Any difference from the baseline comes from Doubtful tags.`,
    );
  } else if (q.calls) {
    notes.push(`On Questionable players alone, v1 got ${scores}.`);
  }

  if (view.record === 'backtest' && t.calls && rows.some(isTuned)) {
    notes.push(
      `v2 was chosen on ${esc(weeksText(...data.tuned_weeks))}, so its score on those weeks is flattering.`,
    );
  }

  const other = views.find((v) => v.record !== view.record && v.week === view.week && !v.disabled);
  if (other) {
    const n = data.calls.filter((r) => inView(r, other)).length;
    if (n) {
      notes.push(
        `${plural(n, 'player')} in the ${other.record} record ` +
          `${n === 1 ? 'is' : 'are'} counted separately.`,
      );
    }
  }
  return notes;
}

// Signal table

function showSignal(rows) {
  const { pending } = totals(rows, version);
  const about = [view.label];
  if (view.week !== null) about.push('One week is a small sample');
  if (pending) about.push(`${plural(pending, 'pending player')} not counted`);
  $('signalRecord').textContent = about.join('. ') + (about.length > 1 ? '.' : '');

  $('signalRows').innerHTML = SIGNAL_ROWS.map(([status, practice]) => {
    const group = rows.filter(
      (r) => r.status === status && (practice === undefined || r.practice === practice),
    );
    if (!group.length) return '';
    const { players } = totals(group, version);
    const played = group.filter((r) => r.played).length;
    const practiceText = practice === undefined ? 'Any' : (PRACTICE[practice] ?? NOT_LISTED);
    const under = practice === undefined ? 'Any practice' : practiceText;
    const tag = ({ call }) => `<span class="tag t-${esc(call)}">${esc(CALLS[call])}</span>`;
    return `<tr>
      <th scope="row">${status}<span class="narrow">${under}</span></th>
      <td class="wide">${practiceText}</td>
      <td>${num(players)}</td>
      <td><strong>${pct(played, players)}</strong></td>
      <td class="wide"><div class="meter"><i data-width="${players ? (played / players) * 100 : 0}"></i></div></td>
      <td>${tag(group[0].v1)}</td>
      <td>${tag(group[0].v2)}</td>
    </tr>`;
  }).join('');
  // Set here, because the page's security policy blocks inline styles.
  for (const bar of $('signalRows').querySelectorAll('.meter i')) {
    bar.style.width = `${bar.dataset.width}%`;
  }
  $('signal').hidden = !rows.length;
  $('signalEmpty').hidden = rows.length > 0;
}

// Call sheet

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

function why(row) {
  const { call } = row[version];
  const practice = {
    Full: 'with a full practice',
    Limited: 'with a limited practice',
    DNP: 'and did not practice',
  }[row.practice];
  const evidence =
    row.status === 'Doubtful'
      ? 'He was Doubtful'
      : `He was Questionable ${practice ?? 'with no practice status listed'}`;
  const decision = call === 'no_call' ? `${version} made no call` : `${version} said "${call}"`;
  const result = !hasResult(row) ? 'No result yet.' : row.played ? 'He played.' : 'He did not play.';
  return `${evidence}, so ${decision}. ${result}`;
}

function cardHtml(row) {
  const result = resultOf(row);
  const actual = actualLines(row).map((line) => `<dd>${esc(line)}</dd>`).join('');
  const injury = row.injury ? ` (${esc(row.injury)})` : '';
  const position = row.position ? `${esc(row.position)} · ` : '';
  // Older data has no play_rate, and calls locked before the rates were published have null.
  const rate = row.play_rate == null ? '' : `<p class="small">Past play rate: ${esc(row.play_rate)}%</p>`;
  // Likewise, a locked call has a forecast only if one was saved with its lock.
  const forecast = row.forecast == null ? '' : `<p class="small">Forecast: ${esc(row.forecast)}% chance he plays</p>`;
  // A player who changes teams midweek can have two rows, so the game is part of the key.
  return `<article class="player" data-key="${esc(row.game_id)} ${esc(row.gsis_id)}">
    <div class="ph">
      <div>
        <h3>${esc(row.name)}</h3>
        <p>${position}${esc(nickname(row.team))} ${row.home ? 'vs' : '@'} ${esc(nickname(row.opponent))} · Week ${esc(row.week)}</p>
      </div>
      <span class="tag t-${esc(result)}">${RESULTS[result]}</span>
    </div>
    <dl class="pd num">
      <div><dt>Called</dt><dd>${CALLS[row[version].call]}</dd></div>
      <div><dt>Actual</dt>${actual}</div>
    </dl>
    ${rate}
    ${forecast}
    <details>
      <summary aria-label="Evidence for ${esc(row.name)}">Evidence</summary>
      <div class="det">
        <p><strong>Designation:</strong> ${esc(row.status)}${injury}</p>
        <p><strong>Last practice:</strong> ${PRACTICE[row.practice] ?? NOT_LISTED}</p>
        <p><strong>Last game:</strong> Week ${esc(row.last_week)}, ${esc(plural(row.last_snaps, 'snap'))}</p>
        <p><strong>Why:</strong> ${esc(why(row))}</p>
      </div>
    </details>
  </article>`;
}

const choiceText = () => (game ? gameText(game) : nickname(team));
const inChoice = (item) => (!team || item.team === team) && (!game || item.game_id === game);
const sheetRows = () => data.calls.filter((r) => inView(r) && inChoice(r));

// Lists the view's teams and games. Keeps the team if the new view has it, but never the game.
function showChoices() {
  const games = [...new Set(itemsIn(view).map((item) => item.game_id))];
  const teams = [...new Set(games.flatMap(teamsOf))];
  teams.sort((a, b) => teamName(a).localeCompare(teamName(b)));
  const option = (value, text) => `<option value="${esc(value)}">${esc(text)}</option>`;
  if (!teams.includes(team)) team = '';
  game = '';
  $('team').innerHTML = option('', 'All teams') + teams.map((t) => option(t, teamName(t))).join('');
  $('team').value = team;

  const season = view.week === null;
  games.sort((a, b) => gameText(a).localeCompare(gameText(b)));
  $('game').disabled = season;
  $('game').innerHTML = season
    ? option('', 'Pick a week first')
    : option('', 'All games') + games.map((id) => option(id, gameText(id))).join('');
}

// Newest week first, and within a week the players with a call before those without one.
function filteredRows() {
  const noCall = (row) => Number(row[version].call === 'no_call');
  return sheetRows()
    .filter((r) => filter === 'all' || resultOf(r) === filter)
    .sort((a, b) => b.week - a.week || noCall(a) - noCall(b) || a.team.localeCompare(b.team));
}

function showCount(total) {
  $('shownCount').textContent = `${num(Math.min(shown, total))} of ${plural(total, 'player')} shown`;
  $('more').hidden = shown >= total;
}

function nothingFound(rows) {
  if (rows.length) return NOTHING_FOUND[filter];
  return choiceText()
    ? 'No Questionable or Doubtful player here took a snap earlier this season, ' +
        'so there are no calls to show.'
    : 'No Questionable or Doubtful player in these games took a snap earlier this season, ' +
        'so there are no calls to show.';
}

function showSheet() {
  const rows = sheetRows();
  const choice = choiceText();
  $('sheetRecord').textContent = `${view.label} · ${version}${choice ? ` · ${choice}` : ''}`;
  for (const button of $('filters').children) {
    const name = button.dataset.filter;
    const n = name === 'all' ? rows.length : rows.filter((r) => resultOf(r) === name).length;
    button.querySelector('span').textContent = num(n);
    button.setAttribute('aria-pressed', name === filter);
  }

  const lost = data.left_out.filter((p) => inView(p) && inChoice(p));
  $('leftOut').hidden = !lost.length;
  $('leftOut').textContent =
    `${plural(lost.length, 'player')} not graded: ` +
    `${lost.map((p) => `${p.name}, ${nickname(p.team)}, week ${p.week} (${p.reason})`).join('; ')}.`;

  const found = filteredRows();
  $('cards').innerHTML = found.slice(0, shown).map(cardHtml).join('');
  $('sheetEmpty').hidden = found.length > 0;
  $('sheetEmpty').textContent = nothingFound(rows);
  showCount(found.length);
}

// Controls. Each is updated in place while in use, never rebuilt, so it keeps keyboard focus.

function showResults() {
  const rows = data.calls.filter((r) => inView(r));
  for (const button of $('versions').children) {
    button.setAttribute('aria-pressed', button.dataset.version === version);
  }
  showHeadline(rows);
  showSignal(rows);
  showSheet();
}

function setView(id) {
  view = views.find((v) => v.id === id);
  for (const select of VIEW_SELECTS) $(select).value = id;
  shown = PAGE_SIZE;
  showChoices();
  showResults();
}

function announceCount(about) {
  $('announce').textContent = `${about}. ${$('shownCount').textContent}.`;
}

function announceResults() {
  const t = totals(data.calls.filter((r) => inView(r)), version);
  const score = t.calls
    ? `${num(t.correct)} of ${plural(t.calls, 'call')} correct, ${pct(t.correct, t.calls)}`
    : 'No graded calls yet';
  const choice = game ? gameText(game) : teamName(team);
  announceCount(`${view.label}, ${version}: ${score}${choice ? `. ${choice}` : ''}`);
}

// Choosing a team clears the game, and the other way round, so they can't contradict each other.
function choose(select, newTeam, newGame) {
  team = newTeam;
  game = newGame;
  $('team').value = team;
  $('game').value = game;
  shown = PAGE_SIZE;
  showSheet();
  announceCount(select.selectedOptions[0].text);
}

function changeView({ target }) {
  // Stop the browser's own scroll correction during this change only, so the page moves once.
  const page = document.documentElement;
  page.style.overflowAnchor = 'none';
  requestAnimationFrame(() => requestAnimationFrame(() => { page.style.overflowAnchor = ''; }));
  const top = () => target.getBoundingClientRect().top;
  const before = top();
  setView(target.value);
  announceResults();
  // The sections above the call sheet change height, so scroll to keep its dropdown in place.
  if (target.id === 'sheetView') scrollBy(0, top() - before);
}

function connectControls() {
  $('view').addEventListener('change', changeView);
  $('sheetView').addEventListener('change', changeView);
  $('versions').addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    version = button.dataset.version;
    shown = PAGE_SIZE;
    showResults();
    announceResults();
  });
  $('team').addEventListener('change', (event) => choose(event.target, event.target.value, ''));
  $('game').addEventListener('change', (event) => choose(event.target, '', event.target.value));
  $('filters').addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    filter = button.dataset.filter;
    shown = PAGE_SIZE;
    showSheet();
    announceCount(button.textContent);
  });
  $('more').addEventListener('click', () => {
    // Add to the list instead of redrawing it, so open cards stay open.
    const found = filteredRows();
    const firstNew = shown;
    shown += PAGE_SIZE;
    $('cards').insertAdjacentHTML('beforeend', found.slice(firstNew, shown).map(cardHtml).join(''));
    // The button may now be hidden, so move focus to the first new card.
    $('cards').children[firstNew].querySelector('summary').focus({ preventScroll: true });
    showCount(found.length);
    $('announce').textContent = `${$('shownCount').textContent}.`;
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
    views = buildViews();
    showFixedParts();
    setView(views[0].id);
  } catch (error) {
    console.error(error);
    $('footerDate').textContent = '';
    $('status').textContent =
      "The scorecard data didn't load, so there are no results to show. Try reloading the page.";
    return;
  }
  connectControls();
  $('status').hidden = true;
  for (const element of document.querySelectorAll('.needs-data')) element.hidden = false;
}

start();
