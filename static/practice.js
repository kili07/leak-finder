// Ueben: Startseite, Runde mit zehn Aufgaben, Ergebnis, Historie
import { suit, el, put, api, num, sgn, pct, lossEl, cards, card, colors, toClasses, grid, STREET, amount } from './lib.js';
import { nm, stateAt, tableView, typesView, actionBars, ranges, blind, who, does } from './hand.js';

const SPEED = { 1600: 'Langsam', 950: 'Normal', 450: 'Schnell', 0: 'Sofort' };
const memo = { get speed() { try { const v = +(localStorage.getItem('gp-tempo') ?? 950); return v in SPEED ? v : 950; } catch { return 950; } }, set speed(v) { try { localStorage.setItem('gp-tempo', v); } catch { /* ohne Speicher gilt es nur jetzt */ } } };
const answerName = s => s[0] === 'b' ? 'Einsatz auf ' + num(+s.slice(1)) : { f: 'Fold', x: 'Check', c: 'Call' }[s];
function noRaise(h, d) {
  const A = d.detail.actions.map(a => a.t); if (!(d.call > 0) || A.includes('b')) return A.includes('f') && !A.includes('c') ? (d.spot === 'rfi' ? 'Limp' : 'Call') + ' ist hier nicht mitgerechnet, der Solver spielt das in dieser Lage fast nie.' : null;
  if (d.behind != null && d.call >= d.behind - .01) return 'Raise gibt es hier nicht: Schon der Call ist dein All-in.';
  const { P } = stateAt(h, d.order), live = h.players.filter(p => !p.hero && !P[p.name].out);
  return live.every(p => P[p.name].stack < .05) ? `Raise gibt es hier nicht: ${live.map(p => p.pos).join(' und ')} ${live.length > 1 ? 'sind' : 'ist'} All-in.` : 'Raise ist hier nicht mitgerechnet.';
}
function framesOf(h, order) {
  const p0 = Math.max(0, h.actions.findIndex(a => !blind(a))), F = [{ k: p0, hold: true, text: 'Die Blinds sind gesetzt.' }];
  for (let i = p0; i < order; i++) {
    F.push({ k: i + 1, hold: true, now: i, text: who(h, h.actions[i]) + ': ' + does(h, i), quick: h.actions[i].t === 'f' });
    const s = h.actions[i + 1].s; if (s > h.actions[i].s) F.push({ k: i + 1, deal: s, text: STREET[s] + ' kommt.' });
  }
  F.push({ k: order, end: true }); return F;
}

const dayName = d => `${d.slice(8, 10)}.${d.slice(5, 7)}.${d.slice(0, 4)}`;
const bb = x => num(x) + '\u00a0bb';

// Laufende Runde ueberlebt Neuladen und Seitenwechsel
const KEY = 'gp-runde';
const store = { get() { try { const r = JSON.parse(localStorage.getItem(KEY)); return r && Array.isArray(r.tasks) && Array.isArray(r.done) ? r : null; } catch { return null; } }, set(r) { store.now = r; try { r ? localStorage.setItem(KEY, JSON.stringify(r)) : localStorage.removeItem(KEY); } catch { /* dann gilt sie nur jetzt */ } }, now: null };
const current = () => store.now || store.get();
export async function start(q) { const r = await api('/api/round?' + new URLSearchParams(q)); store.set({ ...r, done: [] }); if (location.hash === '#/ueben/runde') dispatchEvent(new HashChangeEvent('hashchange')); else location.hash = '#/ueben/runde'; }

// Urteil einer Antwort; aeltere Runden kennen nur ok
const stateOf = x => x.state || (x.ok || x.loss <= .15 ? 'ok' : 'wrong');
// Ein Punkt je Aufgabe: gefuellt richtig, halb knapp, Ring falsch, blass noch neu
const pips = (states, now) => { const n = s => states.filter(x => x === s).length; return el('span.pips', { role: 'img', 'aria-label': `${n('ok')} richtig, ${n('close')} knapp, ${n('wrong')} falsch, ${n('new')} offen` }, states.map((s, i) => el('i.' + s + (i === now ? '.now' : '')))); };

// ---------------------------------------------------------------- Startseite
export async function lobbyView(main) {
  const L = await api('/api/lobby'), run = current(), open = run && run.done.length < run.tasks.length ? run : null, go = q => start(q).catch(e => put(msg, e.message)), msg = el('p.neg', { role: 'alert' });
  if (!L.all.states.length) return put(main, el('h1', null, 'Üben'), el('p', null, 'Hier übst du mit deinen eigenen Händen. Sobald die ersten berechnet sind, geht es los.'), el('a.btn', { href: '#/' }, 'Hände importieren'));
  const n = L.all.states.length, wrong = L.all.states.filter(s => s === 'wrong').length, part = L.all.lost ? L.all.back / L.all.lost : 0;
  const row = (t, q, title, sub) => el('button.topic', { type: 'button', onclick: () => go(q) }, el('span.t', null, el('b', null, title), el('span', null, sub)), pips(t.states), el('span.l', null, el('b', null, bb(t.lost)), t.back >= .05 && el('span', null, bb(t.back) + ' zurückgeholt')));
  const day = d => row(d, { kind: 'day', id: d.day }, dayName(d.day), [`${d.hands} Hände, `, amount(d.net)]);
  put(main,
    el('section.rail.move', null, el('i.wm', { 'aria-hidden': true }, '♠'),
      el('div', null, el('h1', null, 'Spiel deine Hände noch einmal'), el('p', null, 'Zehn Entscheidungen, vor denen du am Tisch schon gesessen hast. Entscheide neu und sieh sofort, was der Solver sagt.'),
        el('div.go', null, open && el('button.white', { type: 'button', onclick: () => { location.hash = '#/ueben/runde'; } }, `Runde fortsetzen, noch ${open.tasks.length - open.done.length}`), el('button' + (open ? '.line' : '.white'), { type: 'button', onclick: () => go({ kind: 'mix' }) }, open ? 'Neue Runde' : 'Runde starten')), msg),
      el('div.fan', { 'aria-hidden': true }, L.fan.map((c, i) => el('div', { style: { '--i': i - (L.fan.length - 1) / 2, animationDelay: i * 90 + 'ms' } }, cards(c))))),
    el('section.won', null, el('h2', null, L.all.back >= .05 ? `${bb(L.all.back)} von ${bb(L.all.lost)} hast du dir zurückgeholt` : `${bb(L.all.lost)} liegen hier auf dem Tisch`), el('div.meter', null, el('span', { style: { width: part * 100 + '%' } })),
      el('p', null, `So viel haben dich diese ${n} Entscheidungen im Vergleich zum Solver gekostet. Triffst du beim Üben die richtige oder eine gleich gute Aktion, zählt der Verlust als zurückgeholt. Stellen, an denen jeder Zug fast gleich gut ist, kommen hier nicht vor.`),
      el('div.go', null, wrong > 0 && el('button', { type: 'button', onclick: () => go({ kind: 'wrong' }) }, wrong === 1 ? 'Einen offenen Fehler wiederholen' : `${wrong} offene Fehler wiederholen`), L.worst.states.length > 0 && el('button', { type: 'button', onclick: () => go({ kind: 'worst' }) }, 'Die teuersten zuerst'), el('a', { href: '#/ueben/historie' }, 'Historie und Auswertung'))),
    el('section', null, el('h2', null, 'Ein Thema üben'), el('div.legend', null, [['ok', 'richtig gelöst'], ['close', 'knapp, beides geht'], ['wrong', 'zuletzt falsch'], ['new', 'noch offen']].map(([k, t]) => el('span', null, el('span.pips', null, el('i.' + k)), t))), L.topics.filter(t => t.states.length).map(t => row(t, { kind: 'topic', id: t.id }, t.title, t.ask))),
    el('section', null, el('h2', null, 'Eine Session durchgehen'), el('p', null, 'Die Entscheidungen eines Tages in der Reihenfolge, in der du sie gespielt hast.'), L.days.slice(0, 5).map(day), L.days.length > 5 && el('details', null, el('summary', null, `${L.days.length - 5} ältere Sessions`), L.days.slice(5).map(day))));
}

// ---------------------------------------------------------------- Denkanstoesse ohne Loesung
const HINT = {
  iso: 'Limper haben meist schwächere Hände. Ein Raise isoliert sie, Mitlimpen lässt alle billig den Flop sehen.', limped: 'Du siehst den Flop umsonst. Ein Raise lohnt sich vor allem, wenn schlechtere Hände dich bezahlen.',
  limp_raise: 'Du spielst nach dem Flop meist ohne Initiative. Hände, die schwer zu spielen sind, verlieren hier.', vs_open: 'Zwei Fragen: Aus welcher Position kam das Open, und hast du nach dem Flop Position? Ohne Position lohnt sich ein Call seltener.',
  bb: 'Im Big Blind hast du schon 1 bb bezahlt und bekommst deshalb einen besseren Preis. Dafür bist du nach dem Flop meist zuerst dran.', squeeze: 'Einer hat eröffnet, einer hat nur gecallt. Der Caller hat selten eine sehr starke Hand, sonst hätte er oft erhöht.',
  vs_3bet: 'Die 3-Bet kommt aus einer engen Range. Hände, die von ihr dominiert werden, verlieren hier am meisten.', cold_3bet: 'Zwei Gegner haben Stärke gezeigt, und du hast noch nichts freiwillig investiert.', vs_4bet: 'Eine 4-Bet kommt fast nur von sehr starken Händen. Vergleiche den Preis mit deiner Equity.',
  cbet: 'Trifft dieses Board eher deine Range oder die des Gegners? Nur wenn es deine trifft, kannst du oft setzen.', barrel: 'Welche schlechteren Hände callen noch einmal, und welche besseren folden? Fällt dir beides nicht ein, spricht viel für Check.',
  stab: 'Der Gegner hat gecheckt. Eine Bet braucht trotzdem einen Grund: Value oder genug bessere Hände, die folden.', lead: 'Du bist zuerst dran, und der Gegner hatte zuletzt die Initiative. Oft ist Check der Normalfall.',
  vs_bet: 'Erst der Preis, dann die Range: Wie viele Hände, die so setzen, schlägst du oder kannst du noch überholen?', vs_raise: 'Ein Raise nach einer Bet zeigt meist Stärke. Eine Hand, die zum Setzen gut genug war, reicht dafür oft nicht mehr.',
};
function hint(h, d) {
  const live = stateAt(h, d.order), behind = h.players.filter(p => !p.hero && !live.P[p.name].out).length, x = d.detail.opp || [];
  const need = d.call > 0 ? d.call / Math.max(d.pot + d.call - (d.rake || 0), .01) : 0;
  return el('div.hint', null, el('p', null, d.spot === 'rfi' ? `Hinter dir ${behind === 1 ? 'sitzt noch ein' : `sitzen noch ${behind}`} Spieler. Je mehr es sind, desto stärker muss deine Hand sein.` : HINT[d.spot === 'vs_open' && d.pos === 'BB' ? 'bb' : d.spot] || ''),
    need > 0 && el('p', null, `Der Preis: ${bb(d.call)} für einen Pot von ${bb(d.pot)}. Ein Call braucht dafür etwa ${pct(need)} Equity.`),
    d.street > 0 && x.length === 1 && x[0].combos ? el('details', null, el('summary', null, `Mit welchen Händen ist ${x[0].pos} hier?`), grid(toClasses(x[0].combos, x[0].reach), { heat: 'var(--heat)', label: 'Range ' + x[0].pos })) : null);
}

// ---------------------------------------------------------------- Runde
const backLink = f => el('a.back', { href: '#/ueben', onclick: f }, el('span', { 'aria-hidden': true }, '\u2190'), 'Zurück zum Üben');
export async function roundView(main, single) {
  const R = single || current(); let timer = 0;
  if (!R) { location.replace('#/ueben'); return; }
  const save = () => { if (!single) store.set(R); };
  const load = async () => {
    clearTimeout(timer); const at = R.done.length; if (at >= R.tasks.length) return result();
    const task = R.tasks[at]; let t; try { t = await api(`/api/train?hand=${encodeURIComponent(task.hand)}&idx=${task.idx}`); } catch { R.tasks.splice(at, 1); save(); return R.tasks.length ? load() : void (location.hash = '#/ueben'); }
    const r = t.hand, h = r.data, d = r.decisions[t.idx], A = d.detail.actions, F = framesOf(h, d.order), me = h.players.find(p => p.hero), last = stateAt(h, d.order).P, live = h.players.filter(p => !p.hero && !last[p.name].out).map(p => p.pos).join(', '), miss = noRaise(h, d), col = colors(A); let n = 0, play = true, done = false;
    const head = el('div.rhead'), tbl = el('div'), cap = el('p.cap', { 'aria-live': 'polite' }), ctl = el('div.ctl'), log = el('div.log'), out = el('div'), tipBox = el('div');
    const quiz = el('div.quiz.big', null, A.map((a, i) => el('button', { type: 'button', style: { '--c': col[i] }, onclick: () => answer(i) }, nm(a, d))));
    const drawHead = () => put(head, el('div', null, backLink(), el('h1', null, R.title), el('span.muted', null, `Aufgabe ${at + 1} von ${R.tasks.length}`)), pips(R.tasks.map((_, i) => i < R.done.length ? stateOf(R.done[i]) : 'new'), at), !single && el('span.small.muted', null, 'Dein Stand bleibt gespeichert.'));
    const draw = () => {
      const f = F[n], ms = memo.speed; put(tbl, tableView(h, f.k, false, f)); tbl.firstChild.style.setProperty('--t', Math.min(450, ms * .45) + 'ms');
      tbl.querySelectorAll('.chip.in').forEach(c => { const [x, y] = c.dataset.from.split(' '); c.style.setProperty('--dx', x); c.style.setProperty('--dy', y); });
      if (f.end) put(cap, el('b', null, done ? 'Hier warst du dran. ' : 'Du bist dran. '), `${d.title}, Pot ${bb(d.pot)}` + (d.call > 0 ? `, ${bb(d.call)} zu zahlen.` : '.'), ` Noch dabei: ${live}.`); else put(cap, f.text);
      quiz.querySelectorAll('button').forEach(b => { b.disabled = !f.end || done; }); quiz.classList.toggle('wait', !f.end);
      const top = f.end ? h.actions[d.order].s : f.deal ?? (f.k ? h.actions[f.k - 1].s : 0);
      put(log, [0, 1, 2, 3].filter(s => s <= top).map(s => el('div', null, el('b', null, suit(s), STREET[s]), el('span', null, s ? [el('span.num', null, cards(s === 1 ? h.board.slice(0, 3) : [h.board[s + 1]])), ' '] : '', h.actions.map((a, i) => [a, i]).filter(([a, i]) => a.s === s && i < f.k && !blind(a)).map(([a, i]) => el('span.step' + (i === f.now ? '.on' : '') + (a.t === 'f' ? '.muted' : ''), null, el('b', null, who(h, a)), ' ' + does(h, i)))))));
      const step = v => { play = false; n = Math.max(0, Math.min(F.length - 1, v)); draw(); };
      put(ctl, f.end ? el('button.plain', { type: 'button', onclick: () => { n = 0; play = true; draw(); } }, 'Ablauf noch einmal') : el('button.plain', { type: 'button', onclick: () => { play = !play; draw(); } }, play ? 'Pause' : 'Abspielen'),
        el('button.plain', { type: 'button', disabled: n === 0, onclick: () => step(n - 1) }, 'Zurück'), !f.end && [el('button.plain', { type: 'button', onclick: () => step(n + 1) }, 'Weiter'), el('button.plain', { type: 'button', onclick: () => step(F.length - 1) }, 'Überspringen')],
        el('label.row', null, 'Tempo', el('select', { onchange: e => { memo.speed = +e.target.value; draw(); } }, [1600, 950, 450, 0].map(v => el('option', { value: v, selected: v === ms }, SPEED[v])))));
      clearTimeout(timer); if (play && !f.end) { if (!ms) { n = F.length - 1; draw(); } else timer = setTimeout(() => { if (tbl.isConnected) { n++; draw(); } }, f.quick ? ms * .6 : ms); }
    };
    const answer = async i => {
      if (done || !F[n].end) return; done = true; draw(); quiz.children[i].classList.add('on');
      let a; try { a = await api('/api/train/answer', { hand: r.id, idx: t.idx, action: i }); } catch (e) { done = false; draw(); quiz.children[i].classList.remove('on'); return put(out, el('p.note', null, 'Nicht gespeichert: ' + e.message)); }
      R.done.push({ state: a.state, loss: a.loss, then: d.loss, title: d.title, cards: r.cards, board: d.street ? h.board.slice(0, d.street + 2) : [], mine: nm(A[i], d), best: nm(A[d.best], d) }); save(); drawHead(); quiz.children[d.best].classList.add('best');
      const then = d.loss, better = then - a.loss, ok = a.state === 'ok', near = a.state === 'close', kinds = a.near.map(k => ({ f: 'Fold', p: A.some(x => x.t === 'x') ? 'Check' : 'Call', b: d.call > 0 || !d.street ? 'Raise' : 'Bet' })[k]),
        tail = near ? (kinds.length > 1 ? `${kinds.join(' und ')} sind hier fast gleich gut.` : 'Der Solver spielt hier selbst mal das eine, mal das andere.') + ' Das ist kein Fehler, die Hand kommt nicht wieder dran.' : !ok ? 'Diese Hand kommt später noch einmal dran.' : then >= .05 && better >= .05 ? `Am Tisch hat dich diese Stelle ${num(then, 2)} bb gekostet. Jetzt sitzt sie.` : 'Das hast du auch am Tisch schon gut gespielt.';
      const cell = (k, v, l) => el('div', null, el('span', null, k), el('b', null, v), el('small', null, l == null ? 'beste Aktion' : l >= .005 ? ['kostet ', num(l, 2), ' bb'] : 'kostet nichts'));
      put(tipBox); put(out, el('div.verdict' + (ok ? '.ok' : near ? '.close' : ''), null, el('h2', null, ok ? 'Richtig' : near ? 'Knapp, beides geht' : `Besser: ${nm(A[d.best], d)}`), el('p', null, tail)),
        el('div.vs', null, cell('Du jetzt', nm(A[i], d), a.loss), cell('Du am Tisch', nm(A[d.action], d), then), cell('Solver', nm(A[d.best], d))),
        el('div.go', null, el('button.primary', { type: 'button', onclick: () => load() }, R.done.length < R.tasks.length ? 'Nächste Hand' : single ? 'Fertig' : 'Zum Ergebnis'), el('a', { href: `#/hand/${r.id}/${t.idx}` }, 'Ganze Hand ansehen')),
        el('section.why', null, el('h3', null, a.why?.head || (ok ? 'Warum das stimmt' : 'Warum')), (a.why?.text || d.text).map(x => el('p', null, x)), a.why?.rule && el('p.rule', null, el('b', null, 'Merksatz: '), a.why.rule)), el('details', null, el('summary', null, 'Zahlen vom Solver'), actionBars(d, 'am Tisch'), a.why && d.text.slice(1).filter(x => !a.why.text.includes(x)).map(x => el('p', null, x))), el('details', null, el('summary', null, 'Ranges ansehen'), ranges(d))); out.querySelector('button').focus({ preventScroll: innerWidth > 992 }); if (innerWidth <= 992) out.scrollIntoView({ block: 'start' });
    };
    drawHead(); put(tipBox, el('button.plain', { type: 'button', onclick: () => put(tipBox, hint(h, d)) }, 'Denkanstoß zeigen'));
    put(main, head, el('div.cols.train', null, el('div', null, tbl, cap, quiz, miss && el('p.small.muted', null, miss), ctl),
      el('div', null, out, tipBox, el('h3', null, 'Was bisher geschah'), el('p.small.muted', null, `${h.players.length} Spieler am Tisch. Du sitzt auf Position ${d.pos} mit ${num(me.stack / h.bb)} bb. Gespielt am ${dayName(r.ts)}.`), log, el('h3', null, 'Wer noch dabei ist'), typesView(h, d.order)))); draw();
    document.onkeydown = e => { if (/INPUT|SELECT|TEXTAREA/.test(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey) return; const k = +e.key; if (k >= 1 && k <= A.length) answer(k - 1); };
  };
  const result = () => {
    document.onkeydown = null; if (single) { location.hash = '#/ueben/historie'; return; }
    const D = R.done, cnt = k => D.filter(x => stateOf(x) === k).length, ok = cnt('ok'), near = cnt('close'), now = D.reduce((s, x) => s + x.loss, 0), then = D.reduce((s, x) => s + x.then, 0), bad = cnt('wrong'), mx = Math.max(now, then, .01);
    const bar = (t, v, c) => el('div', null, el('span', null, t), el('div', null, el('i', { style: { width: Math.max(v / mx * 100, .5) + '%', background: c } })), el('b', null, v >= .05 ? bb(v) : '0 bb'));
    put(main, backLink(() => store.set(null)), el('section.rail.end.move', null, el('i.wm', { 'aria-hidden': true }, '♠'), el('div', null, el('h1', null, `${ok + near} von ${D.length} gut gespielt`), near > 0 && el('p', null, `${ok} richtig, ${near} knapp. Knapp heißt: Zwei Züge sind fast gleich gut, also kein Fehler.`), el('p', null, now < then - .05 ? `Am Tisch haben dich diese Entscheidungen ${bb(then)} gekostet, heute wären es ${bb(now)}.` : now > then + .05 ? `Heute hättest du ${bb(now)} verloren, am Tisch waren es ${bb(then)}. Schau dir unten an, wo es hakt.` : 'Du hast so gut gespielt wie am Tisch.'),
      el('div.go', null, el('button.white', { type: 'button', onclick: () => start({ kind: R.kind, id: R.id }).catch(() => { location.hash = '#/ueben'; }) }, 'Noch eine Runde'), el('button.line', { type: 'button', onclick: () => { store.set(null); location.hash = '#/ueben'; } }, 'Anderes Thema wählen'))), pips(D.map(stateOf))),
      el('section', null, el('h2', null, 'EV-Verlust durch Fehler'), el('div.duel', null, bar('Am Tisch', then, 'var(--loss)'), bar('Heute', now, 'var(--felt)'))),
      el('section', null, el('h2', null, bad ? (bad === 1 ? 'Eine Hand zum Nacharbeiten' : `${bad} Hände zum Nacharbeiten`) : 'Alle Hände der Runde'), el('div.scroll', null, el('table', null, el('thead', null, el('tr', null, ['Karten', 'Board', 'Situation', 'Du', 'Solver'].map(x => el('th', null, x)), el('th.r', null, 'Verlust'), el('th'))), el('tbody', null, D.map((x, i) => [x, R.tasks[i]]).filter(([x]) => !bad || stateOf(x) === 'wrong').map(([x, k]) => el('tr', null, el('td.num', null, cards(x.cards)), el('td.num', null, x.board.length ? cards(x.board) : el('span.muted', null, 'Preflop')), el('td', null, x.title), el('td', null, x.mine), el('td', null, x.best), el('td.r', null, lossEl(x.loss)), el('td.r', null, el('a', { href: `#/hand/${k.hand}/${k.idx}` }, 'Ansehen')))))))));
  };
  await load();
}
export const singleView = (main, hand, idx) => roundView(main, { title: 'Noch einmal', kind: 'single', tasks: [{ hand, idx: +idx }], done: [] });

// ---------------------------------------------------------------- Historie
export async function practiceView(main) {
  const P = await api('/api/practice'), good = x => x.ok + x.close, share = x => x.n ? pct(good(x) / x.n) : '', avg = x => x.n ? lossEl(x.loss / x.n) : '';
  const day = t => new Date(t * 1000).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' }).replace(',', '');
  if (!P.all.n) return put(main, el('h1', null, 'Übungshistorie'), el('p', null, 'Noch keine Aufgabe gelöst.'), el('a.btn', { href: '#/ueben' }, 'Jetzt üben'));
  put(main, el('h1', null, 'Übungshistorie'), el('div.tiles', null, [['Gelöst', P.all.n, `${P.pool - P.new} von ${P.pool} Aufgaben gesehen`], ['Gut gespielt', share(P.all), P.before.n >= 10 ? `letzte ${P.last.n}: ${share(P.last)}, davor ${share(P.before)}` : `${P.all.ok} richtig, ${P.all.close} knapp, ${P.all.n - good(P.all)} falsch`], ['Verlust je Aufgabe', num(P.all.loss / P.all.n, 2) + ' bb', 'gegenüber der besten Aktion'], ['Zuletzt falsch', P.wrong, 'kommen wieder dran']].map(([a, b, c]) => el('div', null, el('span', null, a), el('b', null, b), el('small', null, c)))),
    el('p', null, el('a.btn', { href: '#/ueben' }, 'Zurück zum Üben')),
    el('section', null, el('h2', null, 'Nach Straße'), el('table', { style: { maxWidth: '36rem' } }, el('thead', null, el('tr', null, el('th', null, 'Straße'), ['Gelöst', 'Gut gespielt', 'Verlust je Aufgabe'].map(t => el('th.r', null, t)))), el('tbody', null, P.streets.map((x, i) => el('tr', null, el('td', null, suit(i), STREET[i]), el('td.r', null, x.n), el('td.r', null, share(x)), el('td.r', null, avg(x))))))),
    el('section', null, el('h2', null, 'Alle Versuche'), P.all.n > P.rows.length && el('p.small.muted', null, `Die letzten ${P.rows.length} von ${P.all.n}.`), el('div.scroll', null, el('table', null, el('thead', null, el('tr', null, ['Zeit', 'Karten', 'Board', 'Situation', 'Deine Antwort', 'Solver', 'Ergebnis'].map(t => el('th', null, t)), el('th.r', null, 'Verlust'), el('th'))), el('tbody', null, P.rows.map(x => el('tr', null, el('td.num', null, day(x.ts)), el('td.num', null, cards(x.cards)), el('td.num', null, x.street && x.board ? cards(x.board.split(' ').slice(0, x.street + 2)) : el('span.muted', null, x.board == null ? '' : 'Preflop')), el('td', null, x.pos || '', el('div.small.muted', null, x.title)), el('td', null, answerName(x.answer)), el('td', null, answerName(x.best)), el('td', null, x.ok === 2 ? 'Knapp' : x.ok ? 'Richtig' : el('b.neg', null, 'Falsch')), el('td.r', null, lossEl(x.loss)), el('td.r', null, x.spot && el('a', { href: `#/ueben/${x.hand}/${x.idx}` }, 'Noch einmal')))))))));
}
