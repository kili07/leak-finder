import { el, put, api, num, sgn, pct, card, cards, STREET, grid, legend, toClasses, className, classCombos, COMBO, clsOf, DESC, SUIT, sureLine } from './lib.js';
import { comboTable } from './hand.js';
const share = (v, w) => { let a = 0, b = 0; w.forEach((x, k) => { a += x * v[k] * classCombos(k); b += x * classCombos(k); }); return b ? a / b : 0; };

// ---------------------------------------------------------------- Ranges vor dem Flop
const PF = { n: 6, stack: 100, path: [], sit: 'open', me: 'CO', opp: 'CO', cache: {} };
const lab = a => ({ f: 'Fold', x: 'Check', c: a.to <= 1 ? 'Limp' : 'Call' })[a.t] || (a.to >= PF.stack - .01 ? 'All-in' : 'Raise auf ' + num(a.to));
const SIT = [['open', 'Du eröffnest', 'Alle vor dir haben gefoldet.'], ['raise', 'Gegen ein Raise', 'Ein Gegner vor dir hat eröffnet.'], ['3bet', 'Gegen eine 3-Bet', 'Du hast eröffnet, ein Gegner erhöht noch einmal.']];
const seats = n => n === 2 ? ['BTN', 'BB'] : ['UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB'].slice(-n);
const node = path => { const u = `/api/chart?n=${PF.n}&stack=${PF.stack}&path=${path.join(',')}`; return PF.cache[u] ??= api(u).catch(e => { delete PF.cache[u]; throw e; }); };
// Knoten der gewaehlten Situation: alle Unbeteiligten folden
async function spot(sit, me, opp) {
  let size = 0; const p = [], fold = k => { for (let i = 0; i < k; i++) p.push(0); }, raise = async () => { const r = await node(p), i = r.actions.findIndex(a => a.t === 'b'); if (i < 0) throw new Error('Diese Situation kommt mit diesem Stack nicht vor.'); size = r.actions[i].to; p.push(i); };
  if (sit === 'open') fold(me); else if (sit === 'raise') { fold(opp); await raise(); fold(me - opp - 1); } else { fold(me); await raise(); fold(opp - me - 1); await raise(); fold(PF.n - 1 - opp); }
  const r = await node(p); if (r.player !== me) throw new Error('Diese Situation kommt mit diesem Stack nicht vor.'); return { ...r, size };
}
const CLASS = Object.fromEntries(Array.from({ length: 169 }, (_, k) => [className(k), k]));
const classOfCards = t => { const [a, b] = t.split(' ').sort((x, y) => DESC.indexOf(x[0]) - DESC.indexOf(y[0])); return CLASS[a[0] + b[0] + (a[0] === b[0] ? '' : a[1] === b[1] ? 's' : 'o')]; };
const DID = { f: 'gefoldet', b: 'erhöht' }, did = (a, sit) => DID[a] || (sit === 'open' ? 'gelimpt' : 'gecallt'), SHOULD = { f: 'Fold', b: 'Raise' }, should = (a, sit) => SHOULD[a] || (sit === 'open' ? 'Limp' : 'Call');
// Eigene Haende als Raster: nur Haende, die man in dieser Lage wirklich hatte
function mineCells(M) {
  const c = Array.from({ length: 169 }, () => ({ w: 0, none: true, tip: 'Diese Hand hattest du hier noch nicht.' }));
  for (const x of M.rows) { const k = classOfCards(x.cards), i = 'fcb'.indexOf(x.action); if (c[k].none) c[k] = { w: 1, s: [0, 0, 0], list: [] }; c[k].s[i]++; c[k].list.push(x); if (x.loss >= .05) c[k].miss = true; }
  for (const k of c) if (!k.none) { const n = k.list.length; k.tip = k.list.map(x => did(x.action, PF.sit)).join(', '); k.s = k.s.map(v => v / n); } return c;
}
// Ziel-Ranges aus data/zielranges.json: je Hand ein Buchstabe, zwei heissen halb und halb.
// f Fold, e Raise als Erweiterung, r Raise, dann Fold, k Raise, dann Call, p Raise, dann All-in, c Call, d Call nur gegen kleine Raises
let plans; const planList = () => plans ??= api('/api/plan').then(x => x.charts).catch(e => { plans = null; throw e; });
const PLAN_ACT = { open: ['fer', ['Fold', 'Erweiterung', 'Raise']], raise: ['fcrkp', ['Fold', 'Call', '3-Bet, dann Fold', '3-Bet, dann Call', '3-Bet, dann All-in']], '3bet': ['fcrk', ['Fold', 'Call', '4-Bet, dann Fold', '4-Bet, dann Call']] };
const near = (L, x) => L.reduce((b, v) => Math.abs(v - x) < Math.abs(b - x) ? v : b);
// Passende Tabelle. Bei Gegnern zaehlt, wie oft sie erhoehen: want von Hand, sonst die naechste Zahl zum Solver
function planOf(all, r, want) {
  const { sit, me, opp } = PF, blind = p => p === 'SB' || p === 'BB', open = all.find(c => c.sit === 'open' && c.me === me)?.cells.split(' '); let L = all.filter(c => c.sit === sit);
  if (sit === 'open') L = L.filter(c => c.me === me);
  else if (sit === 'raise') { L = L.filter(c => me === 'BB' ? c.me === 'BB' && (c.vs === 'SB') === (opp === 'SB') : !c.me); }
  else { const ip = blind(opp) && !blind(me); L = L.filter(c => c.ip === ip); if (ip && L.length) { const s = near(L.map(c => c.size), r.size); L = L.filter(c => c.size === s); } }
  if (!L.length) return null;
  const freq = r.reach[r.names.indexOf(opp)]?.reduce((s, w, k) => s + w * classCombos(k), 0) / 13.26, pcts = L.map(c => c.pct), c = sit === 'open' ? L[0] : L.find(c => c.pct === (pcts.includes(want) ? want : near(pcts, freq)));
  const [keys, names] = PLAN_ACT[sit], cells = c.cells.split(' ').map((t, k) => { const s = [...keys].map(() => 0); for (const x of t) s[keys.indexOf(x !== 'd' ? x : r.size <= 2.75 ? 'c' : 'f')] += 1 / t.length; return { w: sit !== '3bet' || t !== 'f' || !open || open[k] !== 'f' ? 1 : 0, s }; });
  const w = cells.map(x => x.w), fr = names.map((_, i) => share(cells.map(x => x.s[i]), w)), used = names.map((_, i) => i).filter(i => fr[i] > 0);
  return { cells: cells.map(x => ({ ...x, s: used.map(i => x.s[i]) })), acts: used.map(i => ({ t: 'fc'.includes(keys[i]) ? keys[i] : 'b' })), names: used.map(i => names[i]), fr: used.map(i => fr[i]), play: 1 - fr[0], pct: c.pct, pcts, size: c.size };
}
function verdictOf(M) {
  if (!M.n) return el('div.fazit', null, el('h3', null, 'Dein Vergleich'), el('p', null, 'In dieser Situation warst du noch nie. Sobald du Hände dazu importierst, steht hier dein Vergleich.'));
  const bad = M.rows.filter(x => x.loss >= .05).sort((a, b) => b.loss - a.loss), of = f => bad.filter(f), item = x => el('a', { href: `#/hand/${x.hand}/${x.idx}` }, className(classOfCards(x.cards)));
  const groups = [['Zu viel gespielt', of(x => x.action !== 'f' && x.gf >= .5)], ['Zu selten gespielt', of(x => x.action === 'f' && x.gf < .5)], ['Richtig gespielt, aber mit der falschen Aktion', of(x => x.action !== 'f' && x.gf < .5)]].filter(g => g[1].length);
  return el('div.fazit', null, el('h3', null, M.head), sureLine(M),
    el('p', null, `Du hast ${pct(M.hero)} dieser Hände gespielt. Mit denselben Karten wären ${pct(M.gto)} ideal.` + (M.pooled ? ' Weil es gegen diese Position erst wenige Hände sind, zählen hier deine Hände gegen alle Positionen.' : '')),
    groups.map(([t, L]) => el('p', null, el('b', null, t + ': '), L.slice(0, 6).map((x, i) => [i ? ', ' : '', item(x), ` (${did(x.action, PF.sit)}${x.action !== 'f' && x.gf < .5 ? x.best === x.action ? ', andere Größe' : ' statt ' + should(x.best, PF.sit) : ''})`]), L.length > 6 ? ` und ${L.length - 6} weitere` : '')), !groups.length && el('p', null, 'Keine deiner Hände weicht deutlich vom Ideal ab.'));
}
export async function rangesView(main) {
  const top = el('div'), out = el('div', { 'aria-live': 'polite' }); let turn = 0, pick = null, foePct = null;
  const draw = async () => {
    const N = seats(PF.n), last = N.length - 1, mine = N.filter((_, i) => PF.sit === 'raise' ? i > 0 : i < last); if (!mine.includes(PF.me)) PF.me = PF.sit === 'raise' ? N[last] : mine[Math.max(0, mine.length - 2)];
    const me = N.indexOf(PF.me), foes = PF.sit === 'open' ? [] : N.filter((_, i) => PF.sit === 'raise' ? i < me : i > me); if (foes.length && !foes.includes(PF.opp)) PF.opp = PF.sit === 'raise' ? foes[foes.length - 1] : foes[0];
    const set = (k, v) => () => { PF[k] = v; pick = foePct = null; draw(); }, row = (t, list, k) => el('div.pickrow', null, el('span', null, t), el('div', null, list.map(x => el('button', { type: 'button', 'aria-pressed': PF[k] === x, onclick: set(k, x) }, x))));
    const sel = (k, o, unit) => el('select', { onchange: e => set(k, +e.target.value)() }, o.map(v => el('option', { value: v, selected: PF[k] === v }, v + unit)));
    put(top, el('div.sits', null, SIT.map(([k, t, sub]) => el('button', { type: 'button', 'aria-pressed': PF.sit === k, onclick: set('sit', k) }, t, el('small', null, sub)))),
      el('div.picks', null, row('Du sitzt auf', mine, 'me'), foes.length > 0 && row(PF.sit === 'raise' ? 'Raise kommt von' : '3-Bet kommt von', foes, 'opp'), el('div.pickrow.tbl', null, el('span', null, 'Tisch'), el('div', null, el('label', null, sel('n', [6, 5, 4, 3, 2], ' Spieler')), el('label', null, sel('stack', [10, 15, 20, 30, 40, 50, 65, 80, 100, 125, 150, 200], ' bb'))))));
    const t = ++turn, late = setTimeout(() => { if (t === turn) put(out, el('p.muted', null, 'Diese Ranges werden zum ersten Mal gerechnet. Das dauert einige Sekunden.')); }, 350); let r, M, all;
    try { [r, M, all] = await Promise.all([spot(PF.sit, me, N.indexOf(PF.opp)), api('/api/mine?' + new URLSearchParams({ sit: PF.sit, pos: PF.me, vs: PF.opp })), planList()]); } catch (e) { clearTimeout(late); if (t === turn) put(out, el('p.note', null, e.message)); return; } clearTimeout(late); if (t !== turn) return;
    const w = r.reach[r.player], names = r.actions.map(a => a.t === 'b' && PF.sit === 'raise' && lab(a) !== 'All-in' ? '3-Bet auf ' + num(a.to) : a.t === 'b' && PF.sit === '3bet' && lab(a) !== 'All-in' ? '4-Bet auf ' + num(a.to) : lab(a)), fr = r.strat.map(s => share(s, w)), F = r.actions.findIndex(a => a.t === 'f'), play = 1 - (F < 0 ? 0 : fr[F]);
    const head = PF.sit === 'open' ? `Ideal auf ${PF.me}: ${pct(play)} der Hände spielen` : PF.sit === 'raise' ? `Ideal auf ${PF.me} gegen ein Raise von ${PF.opp}: ${pct(play)} der Hände spielen` : `Ideal auf ${PF.me} gegen die 3-Bet von ${PF.opp}: mit ${pct(play)} der eröffneten Hände weiterspielen`;
    const cells = w.map((x, k) => ({ w: x, s: r.strat.map(s => s[k]), e: r.ev.map(s => s[k]) })), box = el('div'), side = el('div'), own = el('div'), oc = M.n ? mineCells(M) : null, OA = [{ t: 'f' }, { t: 'c' }, { t: 'b' }], ON = ['Fold', PF.sit === 'open' ? 'Limp' : 'Call', 'Raise'], plan = el('div'), hasPlan = all.length > 0 && PF.n > 2;
    let P = hasPlan ? planOf(all, r, foePct) : null;
    const planHead = () => PF.sit === 'open' ? `Ziel-Range auf ${PF.me}: ${pct(P.play)} der Hände spielen` : PF.sit === 'raise' ? `Ziel-Range auf ${PF.me} gegen ein Raise von ${PF.opp}: ${pct(P.play)} der Hände spielen` : `Ziel-Range auf ${PF.me} gegen die 3-Bet von ${PF.opp}: mit ${pct(P.play)} der eröffneten Hände weiterspielen`;
    const foe = x => { foePct = x; P = planOf(all, r, x); show(); plan.querySelector('.pcts [aria-pressed=true]').focus(); };
    const drawPlan = () => put(plan, el('h2', null, planHead()), legend(P.acts, P.names.map((n, i) => n + ': ' + pct(P.fr[i], 1)), true), grid(P.cells, { acts: P.acts, names: P.names, sel: pick, calm: true, onpick: k => { pick = pick === k ? null : k; show(); }, label: planHead() }),
      P.pcts.length > 1 && el('div.pcts', { role: 'group', 'aria-label': PF.sit === 'raise' ? 'So oft eröffnet der Gegner' : 'So oft macht der Gegner eine 3-Bet' }, el('span', null, PF.sit === 'raise' ? 'So oft eröffnet der Gegner' : 'So oft macht der Gegner eine 3-Bet'), P.pcts.map(x => el('button', { type: 'button', 'aria-pressed': x === P.pct, onclick: () => foe(x) }, x + '\u00a0%'))),
      el('p.small.muted', null, PF.sit === 'open' ? 'Aus deiner Tabelle. Erweiterung heißt: kann man zusätzlich eröffnen.' : P.pcts.length > 1 ? 'Aus deiner Tabelle. Vorausgewählt ist die Zahl, die am nächsten am Solver liegt.' : `Aus deiner Tabelle, für Gegner, die ${P.pct}\u00a0% eröffnen.`));
    const show = () => {
      put(box, grid(cells, { acts: r.actions, names, sel: pick, calm: true, onpick: k => { pick = pick === k ? null : k; show(); }, label: head })); if (oc) put(own, grid(oc, { acts: OA, names: ON, sel: pick, calm: true, onpick: k => { pick = pick === k ? null : k; show(); }, label: 'So hast du gespielt' })); if (P) drawPlan();
      const c = pick != null && cells[pick];
      put(side, c ? el('div', null, el('h3', null, className(pick)), c.w < .001 ? el('p', null, 'Diese Hand hast du hier nicht, weil du sie vorher nicht eröffnest.') : el('table', null, el('thead', null, el('tr', null, el('th', null, 'Aktion'), el('th.r', null, 'So oft'), el('th.r', null, 'EV in bb'))), el('tbody', null, names.map((x, i) => el('tr', null, el('td', null, x), el('td.r', null, pct(c.s[i])), el('td.r', null, sgn(c.e[i], 2)))))), oc && el('p', null, oc[pick].none ? 'Du hattest diese Hand hier noch nicht.' : ['Du: ', oc[pick].list.map((x, i) => [i ? ', ' : '', el('a', { href: `#/hand/${x.hand}/${x.idx}` }, did(x.action, PF.sit) + (x.loss >= .05 ? `, EV-Verlust ${num(x.loss, 2)} bb` : ''))])])) : el('p', null, el('b', null, 'Tippe auf eine Hand'), ', um zu sehen, wie oft du welche Aktion spielst und was sie bringt.'),
        c && P && el('p', null, 'Ziel-Range: ', P.cells[pick].w ? P.names.map((n, i) => [n, P.cells[pick].s[i]]).filter(x => x[1] > 0).map(([n, s]) => n + (s < 1 ? ' ' + pct(s) : '')).join(' / ') : 'vorher nicht eröffnet'),
        el('h3', null, 'So liest du die Raster'), el('ul.how', null, el('li', null, 'Farbig heißt spielen, grau heißt folden. Zwei Farben in einem Feld: mal so, mal so.'), PF.sit === '3bet' && el('li', null, 'Leere Felder hast du vorher nicht eröffnet.'), el('li', null, 'Paare liegen auf der Diagonale, von AA bis 22.'), el('li', null, 'Rechts oben sind suited Hände (s), links unten offsuit (o).')));
    };
    put(out, verdictOf(M), el('div.rangecols' + (oc && P ? '.three' : ''), null, oc && el('div', null, el('h2', null, `So hast du gespielt: ${pct(M.hero)}`), legend(OA, ON, true), own, el('p.small.muted', null, 'Weiß: noch nie gehabt. Schwarz umrandet: weicht deutlich vom Ideal ab.')), P && plan, el('div', null, el('h2', null, head), legend(r.actions, names.map((n, i) => n + ': ' + pct(fr[i], 1)), true), box)), all.length > 0 && !hasPlan && el('p.small.muted', null, 'Die Ziel-Ranges gelten erst ab drei Spielern.'), side); show();
  };
  const more = el('details', { ontoggle: e => { if (e.target.open) put(free, treeView()); } }, el('summary', null, 'Anderen Ablauf durchklicken, zum Beispiel mit Limps oder 4-Bets')), free = el('div'); more.append(free);
  put(main, el('h1', null, 'Ranges'), el('p', null, 'Welche Starthände du vor dem Flop spielst und welche ideal wären. Wähle eine Situation und deinen Platz.'), top, out, more, el('p.small.muted', null, 'Selbst gerechnet mit deinem Rake. Vor dem Flop ist das eine Näherung, Unterschiede unter etwa 0,1 bb zählen nicht.')); await draw();
}
// Freier Ablauf: Aktion fuer Aktion weiterklicken
function treeView() {
  const box = el('div'); let trail = []; PF.path = [];
  const load = async () => {
    if ('busy' in box.dataset) return; box.dataset.busy = ''; let r; try { r = await api(`/api/chart?n=${PF.n}&stack=${PF.stack}&path=${PF.path.join(',')}`); } catch (e) { delete box.dataset.busy; put(box, el('p', null, e.message)); return; } delete box.dataset.busy; trail = trail.slice(0, PF.path.length); trail[PF.path.length] = r;
    const crumbs = el('div.crumb', null, el('button.plain', { type: 'button', onclick: () => { PF.path = []; load(); } }, 'Start'), PF.path.map((a, i) => { const t = trail[i]; if (!t) return null; const x = t.actions[a]; return el('button.plain', { type: 'button', onclick: () => { PF.path = PF.path.slice(0, i + 1); load(); } }, t.names[t.player] + ' ' + lab(x)); }));
    if (r.player < 0) return put(box, crumbs, el('p', null, r.kind === 'fold' ? 'Alle anderen haben gefoldet.' : 'Preflop ist zu Ende, es kommt zum Flop. Ranges der Spieler im Pot:'), el('div.cols', null, r.kind === 'show' ? r.names.map((n, i) => (r.folded >> i & 1) ? null : el('div', null, el('h3', null, n + ' ' + pct(r.reach[i].reduce((s, w, k) => s + w * classCombos(k), 0) / 1326, 1)), grid(r.reach[i].map(w => ({ w })), { label: n }))) : null));
    const w = r.reach[r.player], names = r.actions.map(lab), fr = r.strat.map(s => share(s, w));
    put(box, crumbs, el('h2', null, r.names[r.player] + ' ist dran'), el('div.cols', null, el('div', null, legend(r.actions, names.map((n, i) => n + ': ' + pct(fr[i], 1))), grid(w.map((x, k) => ({ w: x, s: r.strat.map(s => s[k]), e: r.ev.map(s => s[k]) })), { acts: r.actions, names, label: 'Preflop-Range ' + r.names[r.player] })), el('div', null, el('h3', null, 'Wie geht es weiter?'), el('div.quiz', null, r.actions.map((a, i) => el('button', { type: 'button', onclick: () => { if ('busy' in box.dataset) return; PF.path = [...PF.path, i]; load(); } }, names[i]))), el('p.small.muted', null, 'Klick auf eine Aktion zeigt die Antwort des nächsten Spielers. EV im Raster ist auf Fold = 0 bezogen.'))));
  };
  load(); return box;
}
// ---------------------------------------------------------------- Freier Solver
const DEF = { board: ['Ks', '8h', '3d'], pot: 5.5, stacks: [97.5, 97.5], pos: ['BB', 'BTN'], ranges: ['22-JJ, A2s-AJs, K2s+, Q5s-QJs, J7s+, T7s+, 96s+, 86s+, 75s+, 64s+, 54s, A5o-AJo, K9o+, Q9o+, J9o+, T9o', '22+, A2s+, K5s+, Q8s+, J8s+, T8s+, 97s+, 87s, 76s, 65s, A7o+, K10o+, QTo+, JTo'.replace('K10o', 'KTo')], sizes: { flop: '33, 75', turn: '75', river: '75', raise: '50' }, donk: false, line: [] };
let F = structuredClone(DEF), timer;
export async function solverView(main, p) {
  clearInterval(timer);
  if (p.hand) { const s = await api(`/api/start?id=${encodeURIComponent(p.hand)}&street=${p.street}`); F = { board: s.board, pot: s.pot, stacks: s.stacks, pos: s.pos, ranges: s.ranges, sizes: null, donk: s.donk, rake: s.rake, pots: s.pots, line: s.line, from: p.hand }; }
  const out = el('div'), form = el('div'), rtext = F.ranges.map(r => typeof r === 'string' ? r : null);
  const go = async () => { try { const z = F.sizes && Object.fromEntries(Object.entries(F.sizes).map(([k, v]) => [k, v.split(/[,; ]+/).map(Number).filter(x => x > 0)])); await api('/api/study', { board: F.board, pot: F.pot, stacks: F.stacks, pos: F.pos, ranges: F.ranges, sizes: z, line: F.line, donk: Array.isArray(F.donk) ? F.donk : F.pos.map((_, i) => F.donk || i > 0), rake: F.rake, pots: F.pots }); watch(); } catch (e) { put(out, el('p.note', { role: 'alert' }, e.message)); } };
  const watch = () => { clearInterval(timer); const f = async () => { if (!location.hash.startsWith('#/solver')) return clearInterval(timer); const s = await api('/api/study'); if (s.status === 'rechnet') put(out, el('h2', null, 'Rechnet'), el('progress', { max: s.of, value: s.it }), el('p.muted', null, s.expl == null ? 'Baum wird aufgebaut.' : `Noch ausbeutbar um ${num(s.expl, 2)} % vom Pot.`)); else { clearInterval(timer); if (s.status === 'fertig') { main.querySelector('details').open = false; browse(out, s); } else put(out, el('p.note', null, s.text || s.hinweis || '')); } }; timer = setInterval(f, 700); f(); };
  const draw = () => {
    const deck = el('div.deck', null, 'shdc'.split('').flatMap(s => DESC.split('').map(r => { const c = r + s, on = F.board.includes(c); return el('button.' + s + (on ? '.on' : ''), { type: 'button', 'aria-pressed': on, 'aria-label': c, onclick: () => { F.pots = null; F.board = on ? F.board.filter(x => x !== c) : F.board.length < 5 ? [...F.board, c] : F.board; F.line = []; draw(); } }, r === 'T' ? '10' : r, SUIT[s]); })));
    const n = (o, k, l) => el('label', null, l, el('input', { type: 'number', step: 'any', min: .1, value: o[k], onchange: e => { o[k] = +e.target.value; } }));
    put(form, F.from && el('p', null, 'Übernommen aus ', el('a', { href: '#/hand/' + F.from }, 'deiner Hand'), '. Ranges und gespielte Einsätze sind schon eingetragen. ', el('button.link', { type: 'button', onclick: () => { F = structuredClone(DEF); draw(); } }, 'Stattdessen neuer Spot')) || '', el('h3', null, 'Board ', cards(F.board)), deck,
      el('div.bar', null, n(F, 'pot', 'Pot in bb'), F.stacks.map((_, i) => n(F.stacks, i, 'Stack ' + F.pos[i] + (i === 0 ? ' (zuerst dran)' : '')))),
      el('div.cols', null, F.ranges.map((r, i) => { const w = el('div'); const show = () => { let c; if (typeof F.ranges[i] !== 'string') c = toClasses(F.ranges[i].map((_, j) => j), F.ranges[i]); put(w, ...[c && grid(c, { label: 'Range ' + F.pos[i] })].filter(Boolean)); }; show(); return el('div', null, el('h3', null, 'Range ' + F.pos[i]), typeof r === 'string' ? el('textarea', { 'aria-label': 'Range ' + F.pos[i], value: r, spellcheck: false, onchange: e => F.ranges[i] = e.target.value }) : w); })),
      F.sizes ? el('div.bar', null, ['flop', 'turn', 'river', 'raise'].map(k => el('label', null, { flop: 'Flop-Bets in % vom Pot', turn: 'Turn-Bets', river: 'River-Bets', raise: 'Raises' }[k], el('input', { value: F.sizes[k], onchange: e => F.sizes[k] = e.target.value }))), el('label.row', null, el('input', { type: 'checkbox', checked: F.donk, onchange: e => F.donk = e.target.checked }), 'Erster Spieler darf anspielen')) : '',
      el('p.small.muted', null, 'Schreibweise: AA-TT, AKs, KTo+, A5s-A2s, 76s:0.5 (halbes Gewicht). Ein Flop dauert etwa eine halbe bis zwei Minuten, Turn und River Sekunden.'), el('button.primary', { type: 'button', onclick: go }, 'Lösen'));
  };
  put(main, el('h1', null, 'Solver'), el('details', { open: true }, el('summary', null, 'Situation'), form), out); draw(); const s = await api('/api/study'); if (p.hand) go(); else if (s.status !== 'leer') watch();
}
function browse(out, st) {
  let path = [], trail = [], view = null, pick = null;
  const lab = (r, a) => a.t !== 'b' ? { f: 'Fold', x: 'Check', c: 'Call' }[a.t] : (Math.max(...r.streetContrib) > 0 ? 'Raise auf ' : 'Bet ') + num(a.to);
  const load = async () => {
    out.dataset.busy = ''; let r; try { r = await api('/api/study/node', { path }); } catch (e) { delete out.dataset.busy; return put(out, el('p.note', null, e.message)); } delete out.dataset.busy; trail = trail.slice(0, path.length); trail[path.length] = r; view = r.player >= 0 ? r.player : 0; pick = null; draw(r);
  };
  const draw = r => {
    const step = s => { if ('busy' in out.dataset) return; path = [...path, s]; load(); };
    const crumbs = el('div.crumb', null, el('button.plain', { type: 'button', onclick: () => { path = []; load(); } }, STREET[st.board.length - 2]), path.map((s, i) => el('button.plain', { type: 'button', onclick: () => { path = path.slice(0, i + 1); load(); } }, typeof s === 'string' ? card(s) : st.pos[trail[i].player] + ' ' + lab(trail[i], trail[i].actions[s]))));
    const P = r.players[view], act = view === r.player, cells = toClasses(P.combos, P.reach, act ? r.strat : null, act ? r.ev : null, P.equity), names = act ? r.actions.map(a => lab(r, a)) : []; const tot = P.reach.reduce((a, b) => a + b, 0) || 1, fr = act ? r.strat.map(s => s.reduce((a, x, i) => a + x * P.reach[i], 0) / tot) : [], ev = act ? P.reach.reduce((a, w, i) => a + w * r.strat.reduce((b, s, k) => b + s[i] * r.ev[k][i], 0), 0) / tot : null, eq = P.equity.reduce((a, x, i) => a + x * P.reach[i], 0) / tot;
    put(out, el('h2', null, 'Lösung'), el('p.muted.small', null, `Ausbeutbar um ${num(st.expl, 2)} % vom Pot, ${st.it} Durchläufe in ${num(st.sek, 0)} s, ${num(st.mem, 0)} MB.` + (st.vereinfacht ? ' Wegen des Speichers mit vereinfachtem Baum gelöst.' : '')), crumbs, el('p', null, cards(r.board), ` Pot ${num(r.pot)} bb`),
      r.kind === 'act' ? el('div', null, el('h3', null, st.pos[r.player] + ' ist dran'), el('div.quiz', null, r.actions.map((a, i) => el('button', { type: 'button', onclick: () => step(i) }, lab(r, a))))) : r.kind === 'chance' ? el('div', null, el('h3', null, 'Nächste Karte wählen'), el('div.deck', null, 'shdc'.split('').flatMap(s => DESC.split('').map(q => { const c = q + s; return el('button.' + s, { type: 'button', disabled: r.board.includes(c), onclick: () => step(c) }, q === 'T' ? '10' : q, SUIT[s]); })))) : el('p', null, r.kind === 'fold' ? 'Die Hand ist durch Fold beendet.' : 'Showdown.'),
      r.kind === 'fold' ? '' : el('div', null, el('div.tabs', null, st.pos.map((n, i) => el('button.plain', { type: 'button', 'aria-pressed': view === i, onclick: () => { view = i; pick = null; draw(r); } }, 'Range ' + n))), el('p.small', null, `${num(tot, 0)} Kombinationen, Equity ${pct(eq, 1)}` + (ev != null ? `, EV ${num(ev, 2)} bb` : '')), act ? legend(r.actions, names.map((n, i) => n + ': ' + pct(fr[i], 1))) : '', el('div.cols', null, grid(cells, { acts: act ? r.actions : null, names, sel: pick, onpick: k => { pick = k; draw(r); } }), pick != null && cells[pick].list.length ? comboTable(cells[pick].list, P.combos, act ? r.actions : [], names, act ? r.strat : null, act ? r.ev : null, P.reach, P.equity) : el('p.muted', null, 'Klick auf eine Hand zeigt jede Farbkombination einzeln.'))));
  };
  load();
}
