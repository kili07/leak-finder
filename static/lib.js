// Gemeinsame Helfer: DOM, Zahlen, Karten, Range-Raster, Diagramm
export const DESC = 'AKQJT98765432', SUIT = { c: '♣', d: '♦', h: '♥', s: '♠' };
const RANKS = '23456789TJQKA', SUITS = 'cdhs';
export const STREET = ['Preflop', 'Flop', 'Turn', 'River'], STREET_SUIT = '♠♥♦♣';
export const GRADE = ['Beste Aktion', 'Gut', 'Ungenau', 'Fehler', 'Grober Fehler'];

export function el(tag, p, ...kids) {
  const [t, ...cls] = tag.split('.'); const e = document.createElement(t || 'div'); if (cls.length) e.className = cls.join(' ');
  for (const [k, v] of Object.entries(p || {})) {
    if (k.startsWith('aria') && v != null) { e.setAttribute(k, String(v)); continue; }
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k === 'style') for (const [n, x] of Object.entries(v)) n.startsWith('--') ? e.style.setProperty(n, x) : e.style[n] = x;
    else if (k in e && !k.startsWith('aria') && k !== 'list') e[k] = v; else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat(9).filter(k => k != null && k !== false).map(k => k instanceof Node ? k : String(k))); return e;
}
// wie replaceChildren, laesst aber leere Werte weg
export const put = (n, ...k) => n.replaceChildren(...k.flat(9).filter(x => x != null && x !== false && x !== ''));
export async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: 'POST', body: JSON.stringify(body) }); const j = await r.json().catch(() => ({ fehler: 'Keine Antwort vom Server.' }));
  if (!r.ok) throw new Error(j.fehler || 'Fehler'); return j;
}
export const num = (x, d = 1) => (Object.is(Math.round(x * 10 ** d), -0) ? 0 : x).toLocaleString('de-DE', { minimumFractionDigits: d, maximumFractionDigits: d }).replace('-', '\u2212');
export const sgn = (x, d = 1) => (x > 0 && Number(x.toFixed(d)) > 0 ? '+' : '') + num(x, d);
export const pct = (x, d = 0) => num(x * 100, d) + '\u00a0%';
export const amount = (x, d = 1, u = '\u00a0bb') => el('span', { className: 'num' + (x < 0 && Number(x.toFixed(d)) < 0 ? ' neg' : '') }, sgn(x, d) + u);
export const lossEl = (x, d = 2) => x > 0 ? el('span.num.neg', null, num(x, d) + '\u00a0bb') : el('span.num.muted', null, '0');
export const card = c => c ? el('span.card.' + c[1], { 'aria-label': c }, c[0] === 'T' ? '10' : c[0], el('i', null, SUIT[c[1]])) : el('span.card.back', { 'aria-hidden': true }, '00');
export const cards = s => (Array.isArray(s) ? s : (s || '').split(' ').filter(Boolean)).map(card);
export const grade = g => el('span.grade.g' + g, null, el('i'), GRADE[g]);
export const date = s => s.slice(8, 10) + '.' + s.slice(5, 7) + '.' + s.slice(0, 4) + ' ' + s.slice(11, 16);

export const COMBO = []; for (let b = 1; b < 52; b++) for (let a = 0; a < b; a++) COMBO.push([a, b]);
export const cstr = c => RANKS[c >> 2] + SUITS[c & 3];
export const comboName = i => { const [a, b] = COMBO[i]; return (a >> 2) > (b >> 2) ? [cstr(a), cstr(b)] : [cstr(b), cstr(a)]; };
export const clsOf = i => { const [a, b] = COMBO[i], r = 12 - Math.max(a >> 2, b >> 2), c = 12 - Math.min(a >> 2, b >> 2); return (a & 3) === (b & 3) ? r * 13 + c : c * 13 + r; };
const CLS = COMBO.map((_, i) => clsOf(i));
export const className = k => { const r = k / 13 | 0, c = k % 13; return r === c ? DESC[r] + DESC[r] : c > r ? DESC[r] + DESC[c] + 's' : DESC[c] + DESC[r] + 'o'; };
export const classCombos = k => { const r = k / 13 | 0, c = k % 13; return r === c ? 6 : c > r ? 4 : 12; };

// Farben je Aktion: Fold blau, passiv gruen, Einsaetze rot, je groesser desto dunkler
export function colors(acts) {
  const B = ['var(--b1)', 'var(--b2)', 'var(--b3)', 'var(--b4)'], bets = acts.filter(a => a.t === 'b').length; let i = 0;
  return acts.map(a => a.t === 'f' ? 'var(--fold)' : a.t !== 'b' ? 'var(--call)' : B[bets === 1 ? 1 : Math.min(3, i++)]);
}
export const actName = (a, facing, allin) => ({ f: 'Fold', x: 'Check', c: 'Call' })[a.t] || (allin ? 'All-in' : facing ? 'Raise auf' : 'Bet') + ' ' + num(a.to);
// Maus auf einer Aktion: dieselbe Aktion in Raster, Balken und Legende hervorheben, der Rest tritt zurueck
export const focusAct = (i, scope = e => e.closest('main, .full') || document.body) => { const set = on => e => { if (e.pointerType !== 'mouse') return; for (const x of scope(e.currentTarget).querySelectorAll('.grid, .acts, .legend')) on ? x.dataset.focus = i : delete x.dataset.focus; }; return { 'data-act': i, onpointerenter: set(true), onpointerleave: set(false) }; };
export const suit = (i, tag = 'i.su') => el(tag + '.st' + i, { 'aria-hidden': true }, STREET_SUIT[i]);
// calm: Fold bleibt grau, damit nur gespielte Haende auffallen
const CALM = '#dfe2e6', tint = (acts, calm) => colors(acts).map((c, i) => calm && acts[i].t === 'f' ? CALM : c);
export const legend = (acts, names, calm) => { const c = tint(acts, calm); return el('div.legend', null, acts.map((a, i) => el('span', focusAct(i, e => e.closest('.legend').parentElement), el('i', { style: { background: c[i] } }), names[i]))); };

let tipEl; export function tip(ev, node) {
  if (!tipEl) { tipEl = el('div', { id: 'tip', hidden: true }); document.body.append(tipEl); }
  if (!node) { tipEl.hidden = true; return; } tipEl.replaceChildren(node); tipEl.hidden = false; const r = tipEl.getBoundingClientRect(), x = ev.clientX ?? 0, y = ev.clientY ?? 0;
  tipEl.style.left = Math.max(4, Math.min(innerWidth - r.width - 8, x + 14)) + 'px'; tipEl.style.top = (y + r.height + 24 > innerHeight ? Math.max(4, y - r.height - 12) : y + 16) + 'px';
}

// Kombos (Postflop) zu 169 Klassen zusammenfassen
export function toClasses(combos, reach, strat, ev, eq) {
  const o = Array.from({ length: 169 }, () => ({ w: 0, n: 0, s: strat ? strat.map(() => 0) : null, e: ev ? ev.map(() => 0) : null, q: 0, list: [] }));
  combos.forEach((c, i) => { const k = o[CLS[c]], w = reach[i]; k.n++; k.w += w; const g = w + 1e-6; k.g = (k.g || 0) + g; if (strat) strat.forEach((s, a) => k.s[a] += s[i] * g); if (ev) ev.forEach((s, a) => k.e[a] += s[i] * g); if (eq) k.q += eq[i] * g; k.list.push(i); });
  for (const k of o) if (k.n) { if (k.s) k.s = k.s.map(x => x / k.g); if (k.e) k.e = k.e.map(x => x / k.g); k.q /= k.g; k.w /= k.n; } return o;
}
// dieselbe Hand in allen Rastern der Seite markieren
const twin = (k, on) => document.querySelectorAll('.grid').forEach(g => g.children[k]?.classList.toggle('twin', on));
/* cells: 169 mal {w: Gewicht 0..1, s: Anteile je Aktion, e: EV je Aktion, q: Equity} */
export function grid(cells, { acts, names, sel, onpick, heat, label, calm } = {}) {
  const col = acts ? tint(acts, calm) : null, mx = Math.max(...cells.map(c => c.w || 0), 1e-9);
  const g = el('div.grid', { role: 'group', 'aria-label': label || 'Range-Raster' }, cells.map((c, k) => {
    const w = (c.w || 0) / mx, nm = className(k); let inner = null;
    if (w > .004) inner = el('div.fill', { style: { height: Math.max(8, Math.sqrt(w) * 100) + '%' } }, acts && c.s ? c.s.map((s, a) => s > .004 && el('span', { 'data-act': a, style: { width: s * 100 + '%', background: col[a] } })) : el('span', { style: { width: '100%', background: heat || 'var(--heat)', opacity: .35 + .65 * w } }));
    const show = ev => tip(ev, c.tip ? el('div', { style: { display: 'block' } }, el('b', null, nm), el('div', null, c.tip)) : el('div', { style: { display: 'block' } }, el('b', null, nm), el('div', null, el('span', null, 'In der Range'), el('span', null, pct(c.w || 0, w < .1 ? 1 : 0))), acts && c.s && w > .001 && acts.map((a, i) => el('div', null, el('span', null, names[i]), el('span', null, pct(c.s[i]), c.e ? '  ' + sgn(c.e[i], 2) + ' bb' : ''))), c.q ? el('div', null, el('span', null, 'Equity'), el('span', null, pct(c.q))) : null));
    return el('button.cell' + (k === sel ? '.sel' : '') + (c.none ? '.none' : '') + (c.miss ? '.miss' : ''), { type: 'button', 'aria-label': nm + ' ' + pct(c.w || 0), onpointerenter: () => twin(k, true), onpointermove: show, onfocus: e => { const r = e.target.getBoundingClientRect(); show({ clientX: r.right, clientY: r.bottom }); }, onpointerleave: () => { twin(k, false); tip(); }, onblur: () => tip(), onclick: () => onpick && onpick(k) }, inner, el('em', null, nm));
  }));
  return el('div.gridwrap', null, g);
}
// Liniendiagramm: series [{name, color, dash, v:[[x,y]]}]
export function lines(series, { xname = 'Hand', height = 300, width, range, tipExtra, onclick, onhover, area } = {}) {
  const small = (width || innerWidth) < 640, W = width || (small ? 420 : 900), H = height, L = small ? 40 : 52, R = small ? 92 : 120, T = 14, B = 30, NS = 'http://www.w3.org/2000/svg';
  const s = (t, a, txt) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (txt != null) e.textContent = txt; return e; };
  const all = series.flatMap(q => q.v), x0 = range ? range[0] : 0, xm = Math.max(range ? range[1] : 1, all.reduce((m, p) => Math.max(m, p[0]), 0)) - x0 || 1, nx = W > 1100 ? 8 : small && range ? 2 : 4; let lo = all.reduce((m, p) => Math.min(m, p[1]), range ? Infinity : 0), hi = all.reduce((m, p) => Math.max(m, p[1]), range ? -Infinity : 0); if (!(hi - lo >= 1)) { lo = Math.floor(lo); hi = lo + 1; }
  const raw = (hi - lo) / 5, mag = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 5, 10].map(k => k * mag).find(k => k >= raw); lo = Math.floor(lo / st) * st; hi = Math.ceil(hi / st) * st;
  const X = x => L + (W - L - R) * (x - x0) / xm, Y = y => T + (H - T - B) * (hi - y) / (hi - lo); const g = s('svg', { viewBox: `0 0 ${W} ${H}`, width: '100%', role: 'img', 'aria-label': series.map(q => q.name + ' ' + num(q.v.at(-1)[1])).join(', ') });
  for (let y = lo; y <= hi + st / 2; y += st) { g.append(s('line', { x1: L, x2: W - R, y1: Y(y), y2: Y(y), stroke: Math.abs(y) < st / 2 ? '#000' : 'var(--line)', 'stroke-width': 1 }), s('text', { x: L - 8, y: Y(y) + 4, 'text-anchor': 'end' }, num(y, st < 1 ? 1 : 0))); }
  for (let i = 0; i <= nx; i++) { if (i === nx - 1 && W < 460) continue; const x = Math.round(x0 + xm * i / nx); g.append(s('text', { x: X(x0 + xm * i / nx), y: H - 8, 'text-anchor': i === nx ? 'end' : 'middle' }, (i === nx ? xname + ' ' : '') + x.toLocaleString('de-DE'))); }
  const ends = [], parts = {}, fills = {}, zero = Math.max(T, Math.min(H - B, Y(0))); for (const q of series) if (q.name === area) g.append(fills[q.name] = s('path', { class: 'area', d: `M${X(q.v[0][0]).toFixed(1)} ${zero}` + q.v.map(p => 'L' + X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join('') + `L${X(q.v.at(-1)[0]).toFixed(1)} ${zero}Z`, fill: q.color }));
  for (const q of series) { g.append(parts[q.name] = s('path', { d: q.v.map((p, i) => (i ? 'L' : 'M') + X(p[0]).toFixed(1) + ' ' + Y(p[1]).toFixed(1)).join(''), fill: 'none', stroke: q.color, 'stroke-width': 3, 'stroke-linejoin': 'round', ...(q.dash ? { 'stroke-dasharray': q.dash } : {}) })); ends.push({ y: Y(q.v.at(-1)[1]), q }); }
  ends.sort((a, b) => a.y - b.y).forEach((e, i) => { if (i && e.y - ends[i - 1].y < 15) e.y = ends[i - 1].y + 15; const t = s('text', { x: W - R + 8, y: e.y + 4, style: 'fill:#262626' }, e.q.name); g.append(t); parts[e.q.name] = [parts[e.q.name], t]; });
  g.focusLine = n => { for (const k in parts) { const on = k === n, [p, t] = parts[k]; p.setAttribute('stroke-width', on ? 5 : 3); if (fills[k]) fills[k].style.opacity = !n || on ? 1 : .1; p.style.opacity = !n || on ? 1 : .18; t.style.opacity = !n || on ? 1 : .35; t.style.fontWeight = on ? 700 : 400; if (on) cur.before(p); } };
  const cur = s('line', { y1: T, y2: H - B, class: 'cur', 'stroke-width': 2, visibility: 'hidden' }); g.append(cur); const dots = series.map(q => { const c = s('circle', { r: 7, fill: q.color, stroke: '#fff', 'stroke-width': 3, visibility: 'hidden' }); g.append(c); return c; }); let hit = 0;
  g.addEventListener('pointermove', ev => { const r = g.getBoundingClientRect(), x = ((ev.clientX - r.left) / r.width * W - L) / (W - L - R) * xm + x0, v = series[0].v; let b = 0; v.forEach((p, i) => { if (Math.abs(p[0] - x) < Math.abs(v[b][0] - x)) b = i; }); hit = b; cur.setAttribute('x1', X(v[b][0])); cur.setAttribute('x2', X(v[b][0])); cur.setAttribute('visibility', 'visible'); series.forEach((q, i) => { dots[i].setAttribute('cx', X(q.v[b][0])); dots[i].setAttribute('cy', Y(q.v[b][1])); dots[i].setAttribute('visibility', 'visible'); }); onhover?.(b);
    tip(ev, el('div', { style: { display: 'block' } }, series.map(q => el('div', null, el('span', null, el('i', { style: { background: q.color } }), q.name), el('b', null, sgn(q.v[b][1]) + ' bb'))), el('span.muted', null, xname + ' ' + v[b][0].toLocaleString('de-DE'), tipExtra ? tipExtra(b) : ''))); });
  g.addEventListener('pointerleave', () => { for (const c of [cur, ...dots]) c.setAttribute('visibility', 'hidden'); tip(); onhover?.(null); }); if (onclick) { g.style.cursor = 'pointer'; g.addEventListener('click', () => onclick(hit)); }
  g.xAt = cx => { const r = g.getBoundingClientRect(); return ((cx - r.left) / r.width * W - L) / (W - L - R) * xm + x0; }; g.xPer = () => xm / ((W - L - R) / W * g.getBoundingClientRect().width); return g;
}
// Zahl der Faelle und wie belastbar das ist (leak_sure in app/stats.py)
const SURE = { 1: 'Kaum belastbar', 2: 'Erste Tendenz', 3: 'Gut belastbar' };
export const sureLine = x => el('div.sure.s' + x.sure, null, el('b.n', null, x.n), el('span', null, x.n === 1 ? 'Fall' : 'Fälle'), el('span.dots', { 'aria-hidden': true }, [1, 2, 3].map(i => el('i' + (i <= x.sure ? '.on' : '')))), el('b', null, SURE[x.sure]), el('small', null, x.why));
