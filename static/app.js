import './mouse.js';
import { LANG, LANGS, setLang } from './i18n.js';
import { el, put, api, num, sgn, pct, amount, lossEl, card, cards, grade, date, STREET, STREET_SUIT, suit, GRADE, grid, lines, legend, colors, tip, actName, sureLine } from './lib.js';
import { handView } from './hand.js';
import { lobbyView, roundView, singleView, practiceView } from './practice.js';
import { rangesView, solverView } from './solver.js';
const main = document.getElementById('main'), queue = document.getElementById('queue'); let last = '', filter = {}, token = 0;
export function toast(t, ms = 6000) { const x = document.getElementById('toast'); x.textContent = t; x.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => x.hidden = true, ms); }
const qs = o => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== '' && v != null)).toString();
const ACT = { f: 'Fold', x: 'Check', c: 'Call', b: 'Einsatz' };

// ---------------------------------------------------------------- Import
async function upload(files) {
  let neu = 0, dup = 0, bad = 0; const why = [];
  for (const f of files) {
    toast('Lese ' + f.name, 60000);
    try { const r = await fetch('/api/import', { method: 'POST', headers: { 'X-Name': encodeURIComponent(f.name) }, body: f }), j = await r.json(); if (!r.ok) throw new Error(j.fehler); neu += j.neu; dup += j.doppelt; bad += j.abgelehnt; why.push(...j.gruende.map(x => x.grund), ...j.uebersprungen); } catch (e) { why.push(f.name + ': ' + e.message); }
  }
  toast(`${neu} neue Hände` + (dup ? `, ${dup} schon vorhanden` : '') + (bad ? `, ${bad} abgelehnt` : '') + (why.length ? '. ' + [...new Set(why)].slice(0, 3).join('; ') : ''), 12000); poll(); if (location.hash.length < 3) route(); else location.hash = '#/';
}
document.getElementById('import').onclick = () => picker();
function picker() { const i = el('input', { type: 'file', multiple: true, accept: '.txt,.zip,.log', onchange: () => i.files.length && upload([...i.files]) }); i.click(); }
function dropzone() {
  const d = el('div.drop', { ondragover: e => { e.preventDefault(); d.classList.add('over'); }, ondragleave: () => d.classList.remove('over'), ondrop: e => { e.preventDefault(); e.stopPropagation(); d.classList.remove('over'); upload([...e.dataTransfer.files]); } },
    el('h2', null, 'Hand-History hierher ziehen'), el('p', null, 'GGPoker: PokerCraft öffnen, Game History herunterladen, die .zip oder .txt hier ablegen. PokerStars-Texte gehen auch.'), el('button', { type: 'button', onclick: picker }, 'Dateien auswählen')); return d;
}
addEventListener('dragover', e => e.preventDefault()); addEventListener('drop', e => { e.preventDefault(); if (e.dataTransfer.files.length) upload([...e.dataTransfer.files]); });

// ---------------------------------------------------------------- Uebersicht
function filterBar(o, again) {
  const s = el('select', { onchange: () => { filter.stake = s.value; again(); } }, el('option', { value: '' }, 'Alle Limits'), o.stakes.map(x => el('option', { value: x.type + ':' + x.bb, selected: filter.stake === x.type + ':' + x.bb }, (x.type === 'tourney' ? 'Turnier ' : '') + x.cur + num(x.sb / 100, 2) + '/' + x.cur + num(x.bb / 100, 2) + ' (' + x.n + ')')));
  const d = k => el('input', { type: 'date', value: filter[k] || '', onchange: e => { filter[k] = e.target.value; again(); } });
  return el('div.bar', null, el('label', null, 'Limit', s), el('label', null, 'Von', d('from')), el('label', null, 'Bis', d('to')));
}
const split = (v, names) => el('div.stack', null, v.map((x, i) => x > .004 && el('span', { style: { flex: x, background: ['var(--fold)', 'var(--call)', 'var(--b2)'][i], color: i < 2 ? '#000' : '#fff' }, onpointermove: e => tip(e, el('b', null, names[i] + ' ' + pct(x))), onpointerleave: () => tip() }, x > .13 ? pct(x) : '')));
const passive = s => ['cbet', 'barrel', 'stab', 'lead', 'limped'].includes(s) ? 'Check' : 'Call';
const leakId = x => ['leak', x.street, x.spot, x.pos].join('-');
function leakItem(x, max, open) {
  const names = ['Fold', x.spot === 'rfi' ? 'Limp' : passive(x.spot), x.street === 0 ? 'Raise' : 'Bet oder Raise'];
  return el('details.leak.st' + x.street, { id: leakId(x), open }, el('summary', null, suit(x.street), el('span.t', null, el('b', null, x.title), el('span', null, x.head)),
      el('span.few', null, el('span.num', null, x.n === 1 ? '1 Fall' : x.n + ' Fälle'), el('span.dots', { 'aria-hidden': true }, [1, 2, 3].map(i => el('i' + (i <= x.sure ? '.on' : ''))))),
      el('span.bk', { 'aria-hidden': true }, el('i', { style: { width: Math.max(x.loss / max * 100, .6) + '%' } })), el('strong', null, num(x.loss) + '\u00a0bb')),
    el('div.more', null, el('div', null, el('div.cmp', null, 'Du', split(x.hero, names), 'Solver', split(x.gto, names)), actLegend(), sureLine(x)),
      el('div', null, x.text && el('p', null, x.text), el('p', null, el('b', null, num(x.per, 2) + ' bb je Fall')), x.examples.length > 0 && el('p', null, 'Teuerste Hände: ', x.examples.slice(0, 5).map((e, i) => [i ? ', ' : '', el('a', { href: `#/hand/${e.hand}/${e.idx}` }, num(e.loss) + ' bb')])),
        el('a.btn', { href: '#/haende?spot=' + x.street + ':' + x.spot + ':' + x.pos }, 'Alle Hände dazu'))));
}
// Vier Strassen als Farbfelder, Breite nach EV-Verlust. pick: Auswahl statt Link
const streetHead = o => el('h2.sthead', null, 'EV-Verlust je Straße', el('span', null, `in Big Blinds (bb), zusammen ${num(o.loss)} bb`));
function streetBand(o, pick) {
  const sum = o.streets.reduce((a, s) => a + s.loss, 0) || 1;
  return el('div.suits', pick ? { role: 'group', 'aria-label': 'Straße' } : null, o.streets.map((s, i) => el((pick ? 'button' : 'a') + '.suit.move.st' + i, { ...(pick ? { type: 'button', onclick: () => pick(i) } : { href: '#/leaks', onclick: () => { leakStreet = i; } }), style: { '--w': Math.max(s.loss / sum, .13) } }, el('i.wm', { 'aria-hidden': true }, STREET_SUIT[i]), el('b', null, s.name), el('strong', null, num(s.loss), el('i.unit', null, '\u00a0bb')), el('small', null, pct(s.loss / sum) + ' davon', el('span', null, s.n + ' Entscheidungen')))));
}
const actLegend = () => el('div.legend', null, [['Fold', '--fold'], ['Check, Call oder Limp', '--call'], ['Bet oder Raise', '--b2']].map(([n, c]) => el('span', null, el('i', { style: { background: `var(${c})` } }), n)));
const SERIES = [['Ergebnis', 'Ergebnis', '#000', p => p[1]], ['Ohne Rake', 'Ohne Rake', 'var(--dia)', p => p[5]], ['EV', 'EV', 'var(--loss)', p => -p[3]]];
// Verlauf im Vollbild: Mausrad oder zwei Finger zoomen, Ziehen verschiebt, Klick oeffnet die Hand
async function chartFull() {
  const D = (await api('/api/series?' + qs(filter))).series, N = D.length; if (!N) return; let a = 1, b = N, g, raf = 0, press = null, pinch = 0; const off = new Set(), P = new Map(), back = document.activeElement, MIN = Math.min(N - 1, 10);
  const plot = el('div.fplot'), info = el('span.num'), bar = el('i'), clamp = () => { let w = Math.max(MIN, Math.min(N - 1, b - a)); a = Math.max(1, Math.min(N - w, a)); b = a + w; };
  const draw = () => { raf = 0; clamp(); const i0 = Math.max(0, Math.floor(a) - 1), i1 = Math.min(N - 1, Math.ceil(b) - 1), step = Math.max(1, Math.ceil((i1 - i0) / 1500)), R = []; for (let i = i0; i < i1; i += step) R.push(D[i]); R.push(D[i1]); tip();
    g = lines(SERIES.filter(s => !off.has(s[0])).map(([name, , color, f]) => ({ name, color, v: R.map(p => [p[0], f(p)]) })), { area: 'Ergebnis', width: plot.clientWidth, height: plot.clientHeight, range: [i0 + 1, i1 + 1], tipExtra: k => ', ' + date(R[k][6]), onclick: k => { if (press?.moved) return; close(); location.hash = '#/hand/' + R[k][4]; } }); put(plot, g);
    info.textContent = `Hand ${(i0 + 1).toLocaleString('de-DE')} bis ${(i1 + 1).toLocaleString('de-DE')} von ${N.toLocaleString('de-DE')}`; bar.style.left = i0 / N * 100 + '%'; bar.style.width = Math.max((i1 - i0 + 1) / N * 100, .5) + '%'; };
  const later = () => { raf ||= requestAnimationFrame(draw); }, zoom = (f, x = (a + b) / 2) => { clamp(); const w = Math.max(MIN, Math.min(N - 1, (b - a) * f)), t = (x - a) / (b - a); a = x - w * t; b = a + w; later(); }, pan = d => { clamp(); const w = b - a; a = Math.max(1, Math.min(N - w, a + d)); b = a + w; later(); }, all = () => { a = 1; b = N; later(); };
  const btn = (t, f, label) => el('button', { type: 'button', onclick: f, 'aria-label': label || t }, t);
  const names = SERIES.map(([k, t, c]) => { const x = el('button', { type: 'button', 'aria-pressed': true, onclick: () => { if (!off.delete(k) && off.size < SERIES.length - 1) off.add(k); x.setAttribute('aria-pressed', String(!off.has(k))); later(); } }, el('i', { style: { background: c } }), t); return x; });
  const box = el('div.full', { role: 'dialog', 'aria-modal': true, 'aria-label': 'Verlauf im Vollbild', tabindex: -1 }, el('div.fhead', null, el('h2', null, 'Verlauf'), el('div.lgd', { role: 'group', 'aria-label': 'Linien ein- und ausblenden' }, names), el('div.go', null, btn('+', () => zoom(.5), 'Hineinzoomen'), btn('\u2212', () => zoom(2), 'Herauszoomen'), btn('Alle Hände', all), btn('Schließen', () => close()))), plot, el('div.ffoot', null, info, el('div.range', { 'aria-hidden': true }, bar), el('span.small.muted', null, 'Mausrad zoomt, Ziehen verschiebt, Klick öffnet die Hand')));
  const fs = () => { if (!document.fullscreenElement) close(); }, ro = new ResizeObserver(later), close = () => { if (!box.isConnected) return; removeEventListener('hashchange', close); document.removeEventListener('fullscreenchange', fs); ro.disconnect(); box.remove(); tip(); if (document.fullscreenElement) document.exitFullscreen(); back?.focus?.(); };
  plot.addEventListener('wheel', e => { e.preventDefault(); if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) pan(e.deltaX * g.xPer()); else zoom(Math.exp(Math.max(-1, Math.min(1, e.deltaY / 400))), Math.max(a, Math.min(b, g.xAt(e.clientX)))); }, { passive: false });
  const dist = () => { const [p, q] = [...P.values()]; return Math.max(20, Math.abs(p - q)); };
  plot.addEventListener('pointerdown', e => { P.set(e.pointerId, e.clientX); if (P.size === 1) press = { x: e.clientX, moved: false }; else { press.moved = true; pinch = dist(); } });
  addEventListener('pointermove', plot.move = e => { if (!box.isConnected) return removeEventListener('pointermove', plot.move); if (!P.has(e.pointerId)) return; const d = e.clientX - P.get(e.pointerId); if (P.size === 1) { if (Math.abs(e.clientX - press.x) > 4) press.moved = true; if (press.moved) pan(-d * g.xPer()); P.set(e.pointerId, e.clientX); } else { P.set(e.pointerId, e.clientX); const n = dist(), [p, q] = [...P.values()]; zoom(pinch / n, g.xAt((p + q) / 2)); pinch = n; } });
  for (const t of ['pointerup', 'pointercancel']) addEventListener(t, function f(e) { if (!box.isConnected) return removeEventListener(t, f); P.delete(e.pointerId); if (P.size === 1) press = { x: [...P.values()][0], moved: true }; });
  box.addEventListener('keydown', e => { const k = { ArrowLeft: () => pan((a - b) / 5), ArrowRight: () => pan((b - a) / 5), '+': () => zoom(.5), '-': () => zoom(2), 0: all, Escape: close }[e.key]; if (k) { e.preventDefault(); k(); } else if (e.key === 'Tab') { const F = [...box.querySelectorAll('button')], i = F.indexOf(document.activeElement); if (e.shiftKey ? i <= 0 : i === F.length - 1) { e.preventDefault(); F.at(e.shiftKey ? -1 : 0).focus(); } } });
  document.body.append(box); box.focus(); ro.observe(plot); draw(); addEventListener('hashchange', close); try { await document.documentElement.requestFullscreen(); document.addEventListener('fullscreenchange', fs); } catch { /* dann fuellt es nur das Fenster */ }
}
async function overview() {
  const my = token, o = await api('/api/overview?' + qs(filter)); if (my !== token) return;
  if (!o.hands && !o.stakes.length) return put(main, el('h1', null, 'Was sagt der Solver zu deinen Händen?'), el('p', null, 'Importiere deine Hand-History. Jede deiner Entscheidungen wird mit einer eigenen Solver-Lösung verglichen, alles auf diesem Rechner.'), dropzone());
  if (!o.hands) return put(main, el('h1', null, 'Übersicht'), filterBar(o, overview), el('p', null, 'Keine Hände in dieser Auswahl.'));
  const good = o.grades[0] + o.grades[1]; let fix = null;
  let chart; const plot = el('div.plot'), drawChart = () => { const full = getComputedStyle(plot).position === 'relative' && plot.clientHeight > 150; chart = lines(SERIES.map(([name, , color, f]) => ({ name, color, v: o.series.map(p => [p[0], f(p)]) })), { ...(full ? { width: plot.clientWidth, height: plot.clientHeight } : { height: 400 }), area: 'Ergebnis', tipExtra: i => ', ' + date(o.series[i][6]), onhover: at, onclick: i => location.hash = '#/hand/' + o.series[i][4] }); put(plot, chart); show(fix); };
  // Kachel oder Legende: Ueberfahren hebt die Linie kurz hervor, Klick haelt sie fest
  // Maus im Graphen: die Kacheln zeigen den Stand nach dieser Hand
  const live = [], at = i => live.forEach(([b, now, small, was]) => { b.textContent = i == null ? now[0] : now[1](o.series[i]); small.textContent = i == null ? was : `nach Hand ${o.series[i][0].toLocaleString('de-DE')}`; });
  const btns = [], show = n => { chart.focusLine(n); btns.forEach(([b, k]) => b.setAttribute('aria-pressed', String(k === fix))); };
  const line = (tag, name, ...kids) => { const b = el(tag, { type: 'button', onclick: () => { fix = fix === name ? null : name; show(fix); }, onpointerenter: e => e.pointerType === 'mouse' && show(name), onpointerleave: e => e.pointerType === 'mouse' && show(fix) }, kids); btns.push([b, name]); return b; };
  const tile = (name, color, a, neg, b, c) => { const k = [el('span', null, a), el('b' + (neg ? '.neg' : ''), null, b), el('small', null, c)], t = name ? line('button', name, k) : el('div', null, k); t.style.setProperty('--c', color); const f = { Ergebnis: p => sgn(p[1]) + ' bb', EV: p => num(p[3]) + ' bb' }[name]; if (f) live.push([k[1], [b, f], k[2], c]); return t; };
  put(main, ...[
    el('div.ovhead', null, el('h1', null, Math.abs(o.net) < .05 ? 'Du bist genau bei null' : `Du bist ${num(Math.abs(o.net))} bb im ${o.net > 0 ? 'Plus' : 'Minus'}`), filterBar(o, overview)),
    el('div.tiles', null,
      tile('Ergebnis', '#000', 'Ergebnis', o.net < 0, sgn(o.net) + ' bb', o.money.map(m => sgn(m.net, 2) + '\u00a0' + m.cur).join(', ') + ` in ${o.hands} Händen`),
      tile('EV', 'var(--loss)', 'EV-Verlust durch Fehler', true, num(o.loss) + ' bb', o.open ? `bisher, ${o.solved} von ${o.hands} Händen berechnet` : `Fehlerfrei gespielt hättest du im Schnitt ${num(o.loss)} bb mehr`),
      tile(null, 'var(--felt)', 'Beste oder gute Aktion', false, o.decisions ? pct(good / o.decisions) : 'offen', `${o.decisions} Entscheidungen, ${o.grades[4]} grobe Fehler`)),
    o.err100 > Math.abs(o.ev100) ? el('p.muted.ovnote', null, `Bei ${o.hands} Händen sagt das Ergebnis noch nichts über dein Können. Der EV-Verlust ist aussagekräftiger, weil er kaum vom Kartenglück abhängt.`) : null,
    el('section.verlauf', null, el('h2', null, 'Verlauf'), el('div.lgd', { role: 'group', 'aria-label': 'Linie hervorheben' }, SERIES.map(([k, t, c]) => line('button', k, el('i', { style: { background: c } }), t)), el('button.fullbtn', { type: 'button', onclick: () => chartFull().catch(e => toast(e.message)) }, 'Vollbild')),
      plot, el('p.small.muted', null, `In Big Blinds. Klick auf Kachel oder Name hebt die Linie hervor, Klick in den Graphen öffnet die Hand. Ohne Rake und Jackpot-Abzug: ${sgn(o.net + o.back)} bb, also ${num(o.back)} bb mehr.`)),
    o.decisions > 0 && el('section.where', null, streetHead(o), streetBand(o)),
  ].filter(Boolean));
  main.className = 'fit'; drawChart(); let sz = ''; new ResizeObserver((_, ob) => { if (!plot.isConnected) return ob.disconnect(); const k = plot.clientWidth + 'x' + plot.clientHeight; if (sz && sz !== k) drawChart(); sz = k; }).observe(plot);
}
// Wie viel vom Ergebnis Glueck war. Messbar ist nur das Glueck in All-ins, der Rest steckt in der Schwankung.
function luck(o) {
  const l = o.luck, x = l.sum, word = !l.n ? 'In All-ins gab es noch nichts zu messen' : Math.abs(x) < 1 ? 'In All-ins hattest du weder Glück noch Pech' : x > 0 ? 'Du hattest Glück in All-ins' : 'Du hattest Pech in All-ins', cell = (t, v, s, c, lost) => { const e = el('div', null, el('span', null, t), el('b' + (lost || v < 0 ? '.neg' : ''), null, (lost ? num(v) : sgn(v)) + ' bb'), el('small', null, s)); e.style.setProperty('--c', c); return e; };
  const kids = [cell('Ergebnis', o.net, `in ${o.hands} Händen`, '#000'), cell('Davon All-in-Glück', x, l.n === 1 ? 'aus einer Hand' : `aus ${l.n} Händen`, 'var(--dia)'), cell('Ohne All-in-Glück', o.ev, `${sgn(o.ev100)} bb/100, Schwankung ±${num(o.err100, 0)}`, 'var(--club)'), cell('EV-Verlust durch Fehler', o.loss, `Fehlerfrei gespielt hättest du im Schnitt ${num(o.loss)} bb mehr` + (o.solved ? ` (${num(o.loss100)} bb/100)` : ''), 'var(--loss)', true)];
  return el('section', null, el('h2', null, word), el('div.tiles', null, kids), el('p', null, 'All-in-Glück zählt, sobald vor dem River niemand mehr setzen kann und die Karten offen liegen. Verglichen wird dein Gewinn mit dem, was deiner Gewinnchance in diesem Moment entsprach. Einen Mindestbetrag gibt es nicht. All-ins am River zählen nicht, weil danach keine Karte mehr kommt.'), el('p', null, `Glück bei den ausgeteilten Karten lässt sich nicht einzeln messen. Es ist aber groß: Bei ${o.hands} Händen schwankt ein Ergebnis allein durch Zufall um etwa ±${num(l.range, 0)} bb. ` + (o.hands > 1 && Math.abs(o.ev) < l.range ? `Deine ${sgn(o.ev)} bb liegen innerhalb dieser Spanne, sie beweisen also noch nichts.` : 'Dein Ergebnis liegt außerhalb dieser Spanne, das spricht für mehr als Zufall.')));
}
async function statistics() {
  const my = token, o = await api('/api/overview?' + qs(filter)); if (my !== token) return;
  if (!o.hands) return put(main, el('h1', null, 'Statistiken'), o.stakes.length ? filterBar(o, statistics) : null, el('p', null, 'Keine Hände in dieser Auswahl.'));
  const row = s => el('tr', null, el('td', null, s.name, s.hint && el('div.small.muted', null, s.hint)), el('td.dbl', { 'aria-hidden': true }, el('div.db', { style: { '--a': Math.min(s.hero, s.gto), '--b': Math.max(s.hero, s.gto) } }, el('s'), el('u', { style: { left: s.gto * 100 + '%' } }), el('i', { style: { left: s.hero * 100 + '%' } }))), el('td.r', null, el('b', null, pct(s.hero))), el('td.r', null, pct(s.gto)), el('td.r.muted', null, s.n));
  const few = Math.max(...o.positions.map(p => p.loss), .01);
  put(main, ...[
    el('div.ovhead', null, el('h1', null, 'Statistiken'), filterBar(o, statistics)), luck(o),
    o.decisions > 0 && el('section.where', null, streetHead(o), el('p', null, 'Was du gegenüber der besten Aktion des Solvers liegen gelassen hast. Das geht auch, wenn du insgesamt gewinnst. Knappe Entscheidungen, bei denen zwei Züge fast gleich gut sind, zählen nicht als Fehler.'), streetBand(o)),
    el('div.cols.stat', null,
      o.stats.length ? el('section', null, el('h2', null, 'Deine Quoten im Vergleich'), el('p.small.muted', null, 'Solver heißt: dieselben Karten in denselben Situationen.'), el('table.quota', null, el('thead', null, el('tr', null, el('th', null, 'Quote'), el('th.dbl', { 'aria-hidden': true }, el('span.key', null, el('i'), 'Du'), el('span.key', null, el('u'), 'Solver')), el('th.r', null, 'Du'), el('th.r', null, 'Solver'), el('th.r', null, 'Fälle'))), el('tbody', null, o.stats.map(row), o.showdown && [el('tr', null, el('td', null, 'Bis zum Showdown', el('div.small.muted', null, 'Anteil der Flops, die du gesehen hast')), el('td.dbl'), el('td.r', null, el('b', null, pct(o.showdown.wtsd))), el('td'), el('td.r.muted', null, o.showdown.flops)), o.showdown.wsd != null && el('tr', null, el('td', null, 'Showdown gewonnen'), el('td.dbl'), el('td.r', null, el('b', null, pct(o.showdown.wsd))), el('td'), el('td'))]))) : null,
      el('section', null, el('h2', null, 'Positionen'), el('div.scroll', null, el('table', null, el('thead', null, el('tr', null, el('th', null, 'Position'), ['Hände', 'VPIP', 'PFR', 'Ergebnis', 'EV-Verlust'].map(t => el('th.r', null, t)))), el('tbody', null, o.positions.map(p => el('tr.click', { onclick: () => location.hash = '#/haende?pos=' + encodeURIComponent(p.pos) }, el('td', null, el('a.pos', { href: '#/haende?pos=' + encodeURIComponent(p.pos) }, p.pos)), el('td.r', null, p.n), el('td.r', null, pct(p.vpip)), el('td.r', null, pct(p.pfr)), el('td.r', null, amount(p.net)), el('td.r', null, lossEl(p.loss, 1), el('div.mini', null, el('i', { style: { width: p.loss / few * 100 + '%' } })))))))))),
    o.worst.length ? el('section', null, el('h2', null, 'Deine Entscheidungen mit dem größten EV-Verlust'), el('div.scroll', null, el('table', null, el('thead', null, el('tr', null, ['Hand', 'Board', 'Situation', 'Du', 'Solver'].map(t => el('th', null, t)), el('th.r', null, 'EV-Verlust'))), el('tbody', null, o.worst.map(w => el('tr.click', { onclick: () => location.hash = `#/hand/${w.hand}/${w.idx}` }, el('td', null, el('a', { href: `#/hand/${w.hand}/${w.idx}`, 'aria-label': 'Hand öffnen' }, cards(w.cards))), el('td.num', null, w.street ? cards(w.board.split(' ').slice(0, w.street + 2)) : el('span.muted', null, 'Preflop')), el('td', null, w.pos, w.vs ? ' gegen ' + w.vs : '', el('div.small.muted', null, w.title)), el('td', null, act(w.action, w.size)), el('td', null, act(w.best, w.bestsize)), el('td.r', null, lossEl(w.loss)))))))) : null,
  ].filter(Boolean));
}
const act = (t, s) => ACT[t] + (t === 'b' ? ' ' + num(s) : '');
const LEAK_SORT = { loss: ['Größter EV-Verlust gesamt', x => x.loss], per: ['Größter EV-Verlust je Fall', x => x.per], sure: ['Am besten belegt', x => x.sure * 1e6 + x.loss], n: ['Häufigste Situation', x => x.n] };
let leakSort = 'loss', leakStreet = -1;
const WHERE = [['Mehr als die Hälfte deines EV-Verlusts entsteht vor dem Flop', 'Mehr als die Hälfte deines EV-Verlusts entsteht am Flop', 'Mehr als die Hälfte deines EV-Verlusts entsteht am Turn', 'Mehr als die Hälfte deines EV-Verlusts entsteht am River'], ['Den größten EV-Verlust hast du vor dem Flop', 'Den größten EV-Verlust hast du am Flop', 'Den größten EV-Verlust hast du am Turn', 'Den größten EV-Verlust hast du am River']];
async function leaks() {
  const my = token, o = await api('/api/overview?' + qs(filter)); if (my !== token) return;
  if (!o.leaks?.length) return put(main, el('h1', null, 'Leaks'), o.stakes.length ? filterBar(o, leaks) : null, el('p', null, 'Noch keine berechneten Hände.'));
  const list = el('div.leaks'), all = [...o.leaks].sort((a, b) => b.loss - a.loss), max = Math.max(all[0].loss, .01), sum = o.streets.reduce((a, s) => a + s.loss, 0), worst = o.streets.reduce((b, s, i, L) => s.loss > L[b].loss ? i : b, 0);
  const show = () => {
    const key = LEAK_SORT[leakSort][1], L = all.filter(x => leakStreet < 0 || x.street === leakStreet).sort((a, b) => key(b) - key(a) || b.loss - a.loss);
    [...band.children].forEach((b, i) => b.setAttribute('aria-pressed', String(i === leakStreet))); reset.setAttribute('aria-pressed', String(leakStreet < 0));
    put(list, ...(L.length ? L.map((x, i) => leakItem(x, max, !i)) : [el('p', null, `Keine Entscheidungen am ${STREET[leakStreet]} in dieser Auswahl.`.replace('am Preflop', 'Preflop'))]));
  };
  const band = streetBand(o, i => { leakStreet = leakStreet === i ? -1 : i; show(); }), reset = el('button.plain', { type: 'button', onclick: () => { leakStreet = -1; show(); } }, 'Alle Straßen');
  const sel = el('select', { onchange: e => { leakSort = e.target.value; show(); } }, Object.entries(LEAK_SORT).map(([k, v]) => el('option', { value: k }, v[0]))); sel.value = leakSort;
  // Oben nur gut belastbare Leaks mit einer sichtbaren Abweichung
  const top = all.filter(x => x.sure === 3 && Math.abs(x.tend.diff) >= .05 && x.loss >= .5).slice(0, 3), skip = top.length ? all.filter(x => !top.includes(x) && x.loss > top.at(-1).loss) : [];
  const jump = x => { leakStreet = -1; show(); const e = document.getElementById(leakId(x)); e.open = true; e.scrollIntoView({ block: 'center' }); e.firstChild.focus({ preventScroll: true }); e.classList.add('flash'); setTimeout(() => e.classList.remove('flash'), 1500); };
  put(main, el('h1', null, sum < .05 ? 'Leaks' : WHERE[o.streets[worst].loss > sum / 2 ? 0 : 1][worst]), filterBar(o, leaks), el('section.where', null, streetHead(o), band),
    el('section', null, el('h2', null, ['Leaks', 'Dein teuerster Leak', 'Deine zwei teuersten Leaks', 'Deine drei teuersten Leaks'][top.length]), top.length > 0 && el('div.top3', null, top.map(x => el('button.move.st' + x.street, { type: 'button', onclick: () => jump(x) }, el('i.wm', { 'aria-hidden': true }, STREET_SUIT[x.street]), el('span.where', null, x.title), el('strong', null, x.head), el('span.cost', null, num(x.loss) + '\u00a0bb', el('small', null, ' EV-Verlust')), sureLine(x)))),
      !top.length && el('p', null, 'Noch ist kein Leak gut belastbar. Dafür braucht es mehr Hände, ab etwa 50 Fällen je Situation wird es sicher.'), skip.length > 0 && el('p.small.muted', null, 'Teurer, aber noch nicht belastbar: ', skip.map((x, i) => [i ? ', ' : '', x.title + ` (${num(x.loss)}\u00a0bb aus ${x.n === 1 ? 'einer Hand' : x.n + ' Fällen'})`]), '.')),
    el('section', null, el('div.lhead', null, el('h2', null, 'Alle Situationen'), reset, el('label.row', null, 'Sortieren', sel)), list,
      el('p.basis.small.muted', null, el('b', null, `Grundlage: ${o.solved} Hände, ${o.decisions} Entscheidungen. `), (k => k ? `${k} von ${o.leaks.length} Situationen ${k === 1 ? 'ist' : 'sind'} schon gut belastbar.` : 'Noch keine Situation ist gut belastbar.')(o.leaks.filter(x => x.sure === 3).length), ' Die Zahlen in bb sind EV-Verlust. Verglichen wird mit dem, was der Solver mit genau deinen Karten getan hätte. Knappe Entscheidungen, bei denen zwei Züge fast gleich gut sind, zählen nicht als Fehler.')));
  show();
}
// ---------------------------------------------------------------- Haendeliste
const MADE = ['High Card', 'Paar', 'Zwei Paare', 'Drilling', 'Straight', 'Flush', 'Full House', 'Vierling', 'Straight Flush', 'Royal Flush'];
async function hands(p) {
  const f = { sort: 'ts', ...filter, ...p }, my = token, r = await api('/api/hands?' + qs(f)); if (my !== token) return; const go = o => { location.hash = '#/haende?' + qs({ ...p, offset: '', ...o }); };
  const sel = (k, opts) => el('select', { onchange: e => go({ [k]: e.target.value }) }, opts.map(([v, t]) => el('option', { value: v, selected: (f[k] || '') === v }, t)));
  const off = +(p.offset || 0);
  put(main, el('h1', null, 'Hände'), el('div.bar', null, el('label', null, 'Sortierung', sel('sort', [['ts', 'Neueste zuerst'], ['loss', 'Größter EV-Verlust'], ['net', 'Größter Geldverlust'], ['win', 'Größter Gewinn'], ['pot', 'Größter Pot']])), el('label', null, 'Bewertung', sel('grade', [['', 'Alle'], ['ok', 'Nur richtig gespielte'], ['2', 'Ohne die richtig gespielten'], ['3', 'Nur Fehler'], ['4', 'Nur grobe Fehler']])), el('label', null, 'Position', sel('pos', [['', 'Alle'], ...['UTG', 'HJ', 'CO', 'BTN', 'SB', 'BB'].map(x => [x, x])])), el('label', null, 'Flop', sel('flop', [['', 'Egal'], ['1', 'Flop gesehen']])), el('label', null, 'Dein Blatt', sel('made', [['', 'Alle'], ...MADE.map((t, i) => [String(i), `${t} (${r.made[i] || 0})`]).reverse()])),
    el('label', null, 'Deine Karten', el('input', { type: 'search', placeholder: 'z. B. AKs oder QQ', title: 'AK findet beide, AKs nur suited, AKo nur offsuit. Die Handnummer geht auch.', value: p.text || '', onchange: e => go({ text: e.target.value }) })), p.spot && el('button.plain', { type: 'button', onclick: () => go({ spot: '' }) }, 'Situationsfilter aufheben')),
    el('p.muted', null, `${r.n} Hände`), el('div.scroll', null, el('table', null, el('thead', null, el('tr', null, ['Zeit', 'Limit', 'Position', 'Karten', 'Board'].map(t => el('th', null, t)), ['Ergebnis', 'EV-Verlust'].map(t => el('th.r', null, t)), el('th', { style: { paddingLeft: '1rem' } }, 'Schlechteste Entscheidung'))),
      el('tbody', null, r.rows.map(h => el('tr.click', { onclick: () => location.hash = '#/hand/' + h.id }, el('td.num', null, el('a', { href: '#/hand/' + h.id }, date(h.ts)), el('div.small.muted', null, h.id)), el('td.num', null, h.cur + num(h.bb / 100, 2)), el('td', null, h.pos), el('td.num', null, cards(h.cards)), el('td.num', null, cards(h.board), h.made > 0 && el('div.small' + (h.made < 7 ? '.muted' : ''), null, h.made < 7 ? MADE[h.made] : el('b', null, MADE[h.made]))), el('td.r', null, amount(h.net)), el('td.r', null, h.status === 2 ? lossEl(h.loss) : ''), el('td', { style: { paddingLeft: '1rem' } }, h.status === 0 ? el('span.muted', null, 'wartet') : h.status < 0 ? el('span.muted', { title: h.note }, 'nicht berechenbar') : h.worst == null ? el('span.muted', null, 'keine Entscheidung') : grade(h.worst))))))),
    el('div.bar', null, el('button', { type: 'button', disabled: off <= 0, onclick: () => go({ offset: Math.max(0, off - 100) }) }, 'Zurück'), el('button', { type: 'button', disabled: off + 100 >= r.n, onclick: () => go({ offset: off + 100 }) }, 'Weiter')));
}
// ---------------------------------------------------------------- Einstellungen
async function settings() {
  const s = await api('/api/settings'), rk = {}; const f = (k, t) => el('label', null, t, rk[k] = el('input', { type: 'number', step: 'any', min: 0, value: s.rake[k] }));
  const thr = el('input', { type: 'number', min: 0, max: 64, value: s.threads });
  put(main, el('h1', null, 'Einstellungen'), el('div.sett', null,
    el('section', null, el('h2', null, 'Sprache'), el('div.bar', null, el('label', null, LANG === 'en' ? '' : 'Language', el('select', { onchange: e => setLang(e.target.value) }, Object.entries(LANGS).map(([v, t]) => el('option', { value: v, selected: v === LANG }, t)))))),
    el('section', null, el('h2', null, 'Rake'), el('p', null, 'Voreingestellt sind die Abzüge, die in deinen GG-Händen stehen: 5 % ohne sichtbare Obergrenze, dazu 1 bb Jackpot ab 30 bb Pot. Geänderter Rake gilt für neue Berechnungen.'), el('div.bar', null, f('pct', 'Rake in %'), f('cap', 'Obergrenze in bb (0 = keine)'), f('feeAt', 'Jackpot ab Pot (bb)'), f('fee', 'Jackpot-Abzug (bb)')), el('button.primary', { type: 'button', onclick: async () => { try { await api('/api/settings', { rake: Object.fromEntries(Object.entries(rk).map(([k, i]) => [k, +i.value])) }); toast('Gespeichert.'); } catch (e) { toast(e.message); } } }, 'Rake speichern')),
    el('section', null, el('h2', null, 'Rechenleistung'), el('div.bar', null, el('label', null, 'Threads im Hintergrund (0 = alle)', thr), el('button', { type: 'button', onclick: async () => { await api('/api/settings', { threads: +thr.value }); toast('Gespeichert.'); } }, 'Speichern'), el('button', { type: 'button', onclick: async () => { await api('/api/settings', { paused: !s.paused }); settings(); poll(); } }, s.paused ? 'Berechnung fortsetzen' : 'Berechnung anhalten'), el('button', { type: 'button', onclick: async () => { if (confirm('Alle Hände neu berechnen? Das kann Stunden dauern.')) { const r = await api('/api/resolve', {}); toast(r.n + ' Hände in der Warteschlange.'); poll(); } } }, 'Alles neu berechnen')),
      el('label.row', null, el('input', { type: 'checkbox', checked: s.fast, onchange: async e => { await api('/api/settings', { fast: e.target.checked }); toast('Gespeichert.'); } }), ' Schnellmodus'), el('p', null, 'Rechnet neue Hände zuerst vereinfacht, das geht ungefähr 5-mal so schnell. Danach rechnet er alles genau nach, gefundene Fehler zuerst. Bis dahin kann etwa jedes siebte Urteil nach dem Flop falsch sein.')),
    el('section', null, el('h2', null, 'Was die Zahlen bedeuten'), el('ul', null, ['EV-Verlust: So viel ist deine Aktion im Schnitt schlechter als die beste, in Big Blinds. Er ist bestenfalls 0 und nie ein Gewinn, denn besser als die beste Aktion geht nicht. Knappe Entscheidungen, bei denen zwei Züge fast gleich gut sind, zählen nicht als Fehler.', 'Der Solver nimmt an, dass alle Gegner fast perfekt spielen. Gegen schwache Gegner kann eine andere Aktion besser sein, zum Beispiel weniger bluffen gegen Leute, die alles callen.', 'Preflop rechnet mit geschätzter Spielbarkeit nach dem Flop. Unterschiede unter etwa 0,1 bb sind nicht belastbar.', 'Heads-up ab dem Flop wird voll bis zum River gelöst, mit wenigen Einsatzgrößen. Mehrwege-Pots sind eine Näherung.', 'Nur zum Nacharbeiten nach dem Spiel. Während des Spielens verbieten GGPoker und andere Anbieter solche Hilfen.'].map(t => el('li', null, t)))),
    el('section', null, el('h2', null, 'Daten'), el('p', null, 'Alles liegt lokal in deinem Nutzerordner. Nichts wird ins Internet geschickt.'), el('button.danger', { type: 'button', onclick: async () => { if (confirm('Wirklich alle importierten Hände und Auswertungen löschen?')) { const r = await api('/api/delete', { confirm: 'LOESCHEN' }); toast(r.n + ' Hände gelöscht.'); poll(); } } }, 'Alle Hände löschen'))));
}
// ---------------------------------------------------------------- Ablauf
async function poll() {
  try {
    const s = await api('/api/state'); queue.hidden = !s.offen && !s.vorlaeufig; const tot = s.offen + s.fertig + s.fehler;
    if (s.offen) put(queue, el('progress', { max: tot, value: tot - s.offen, 'aria-label': 'Fortschritt' }), `${tot - s.offen} von ${tot} Händen berechnet.`, s.pause ? 'Angehalten.' : s.jetzt.step ? el('span.muted', null, `Gerade: ${s.jetzt.step}, ${s.jetzt.sek} s`) : '', !location.hash.startsWith('#/hand/') && el('button.link', { type: 'button', onclick: route }, 'Ansicht aktualisieren'));
    else if (s.vorlaeufig) put(queue, el('progress', { max: tot, value: tot - s.vorlaeufig, 'aria-label': 'Fortschritt' }), `Schnellmodus fertig. Noch genau nachzurechnen: ${s.vorlaeufig}.`, s.pause ? 'Angehalten.' : '', !location.hash.startsWith('#/hand/') && el('button.link', { type: 'button', onclick: route }, 'Ansicht aktualisieren'));
    if (last && s.offen === 0 && last > 0) { toast('Alle Hände sind berechnet.'); if (location.hash.length < 3) route(); } last = s.offen;
  } catch { if (ended) return; queue.hidden = false; put(queue, 'Der Server antwortet nicht. Starte Leak Finder neu.'); }
}
async function route() {
  tip(); token++; main.className = ''; const [path, q] = (location.hash.slice(1) || '/').split('?'), a = path.split('/').filter(Boolean), p = Object.fromEntries(new URLSearchParams(q || '')); const base = '#/' + (a[0] === 'hand' || a[0] === 'solver' ? 'haende' : a[0] === 'preflop' ? 'ranges' : a[0] || '');
  document.querySelectorAll('nav a').forEach(n => n.getAttribute('href') === base ? n.setAttribute('aria-current', 'page') : n.removeAttribute('aria-current')); main.onkeydown = null; document.onkeydown = null;
  const v = { undefined: overview, haende: () => hands(p), leaks, hand: () => handView(main, a[1], a[2]), ueben: () => a[1] === 'historie' ? practiceView(main) : a[1] === 'runde' ? roundView(main) : a[2] ? singleView(main, a[1], a[2]) : lobbyView(main), statistiken: statistics, ranges: () => rangesView(main), preflop: () => rangesView(main), solver: () => solverView(main, p), mehr: settings }[a[0]] || overview;
  try { await v(); if (route.p !== path) { scrollTo(0, 0); main.focus({ preventScroll: true }); } route.p = path; } catch (e) { put(main, el('h1', null, 'Das hat nicht geklappt'), el('p', null, e.message), el('button', { type: 'button', onclick: route }, 'Noch einmal versuchen')); }
}
// ---------------------------------------------------------------- Beenden
let ended = false;
document.getElementById('quit').onclick = async e => {
  e.target.disabled = true;
  try { const r = await fetch('/api/quit', { method: 'POST', headers: { 'X-LeakFinder': 'quit' } }); if (!r.ok) throw 0; } catch { e.target.disabled = false; return toast('Beenden hat nicht geklappt. Versuche es noch einmal.'); }
  ended = true; clearInterval(timer); removeEventListener('hashchange', route); tip(); document.onkeydown = null; document.querySelector('header').replaceChildren(el('span.brand', null, 'Leak Finder')); queue.hidden = true; document.getElementById('toast').hidden = true;
  put(main, el('h1', null, 'Leak Finder ist beendet'), el('p', null, 'Du kannst dieses Fenster schließen. Offene Berechnungen gehen beim nächsten Start weiter.')); main.focus({ preventScroll: true }); scrollTo(0, 0);
};
addEventListener('hashchange', route); route(); poll(); const timer = setInterval(poll, 5000);
