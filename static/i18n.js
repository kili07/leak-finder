// Sprache. Der Code ist deutsch; bei jeder anderen Sprache wird jeder Text uebersetzt, sobald er auf die Seite kommt.
export const LANGS = { de: 'Deutsch', en: 'English', es: 'Español', it: 'Italiano', ru: 'Русский' };
export const LANG = LANGS[localStorage.getItem('lang')] ? localStorage.getItem('lang') : 'de';
const [OR, AND] = { en: [' or ', ' and '], es: [' o ', ' y '], it: [' o ', ' e '], ru: [' или ', ' и '] }[LANG] || [' oder ', ' und '];
export const setLang = l => { localStorage.setItem('lang', l); location.reload(); };
let pats = [];
const MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), exact = new Map(), byKey = new Map(), memo = new Map();
export function load(text) {
  for (const line of text.split('\n')) {
    const i = line.indexOf(' => '); if (i < 0) continue; const de = line.slice(0, i).trim(), en = line.slice(i + 4).trim();
    if (!de.includes('{}')) { exact.set(de, en); continue; }
    let n = 0; const num = /^(Fold|Check|Call|Raise|Limp|Bet|All-in|Hand|Equity|Pot|Einsatz) \{\}$/.test(de);      // nur vor Zahlen, sonst passt es auf ganze Saetze
    byKey.set(de, { cap: /^\p{Lu}/u.test(de), many: /[.!?] /.test(de), len: de.replace(/\{\}/g, '').length, re: new RegExp('^' + de.split('{}').map(x => x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join(num ? '([\\d\u2212+].*)' : '(.+?)') + '$', 's'), en: en.replace(/\{(\d?)\}/g, (_, k) => `\u0001${k || ++n}\u0002`) });
  }
  pats = [...byKey.values()].sort((a, b) => b.len - a.len);
}
// Zahlen, Prozent und Datum. Englisch: 1.234,5 wird 1,234.5. Die anderen schreiben Zahlen wie im Deutschen
const figures = s => LANG === 'ru' ? s : LANG !== 'en' ? s.replace(/\b(\d\d)\.(\d\d)\.(\d{4})\b/g, '$1/$2/$3') : s.replace(/\b(\d\d)\.(\d\d)\.(\d{4})\b/g, (_, d, m, y) => `${+d} ${MON[m - 1]} ${y}`).replace(/(?<![\d.,])\d{1,3}(?:\.\d{3})+(?:,\d+)?(?![\d.])|\d+,\d+/g, x => x.replace(/[.,]/g, c => c === ',' ? '.' : ',')).replace(/(\d)[ \u00a0]%/g, '$1%');
function look(s) {
  if (exact.has(s)) return exact.get(s);
  const many = /[.!?] [A-ZÄÖÜ]/.test(s);      // mehrere Saetze: nur Muster, die selbst mehrere haben
  for (const p of pats) { if (many && !p.many) continue; const m = p.re.exec(s); if (m) { const r = p.en.replace(/\u0001(\d)\u0002/g, (_, k) => core(m[k], false)); return p.en[0] === '\u0001' && p.cap ? r[0].toUpperCase() + r.slice(1) : r; } }
}
function core(s, top = true) {
  const lead = /^[\s\u00a0]*/.exec(s)[0], t = s.slice(lead.length).replace(/[\s\u00a0]+$/, ''), tail = s.slice(lead.length + t.length); if (!/\p{L}/u.test(t)) return s;
  const x = t.replace(/\u00a0/g, ' '), hit = look(x); if (hit !== undefined) return lead + hit + tail;
  const S = x.split(/(?<=[.!?]) (?=[A-ZÄÖÜ])/); if (S.length > 1) return lead + S.map(q => core(q, top)).join(' ') + tail;
  const m = /^([,.:(\u2212 ]*)(.*?)([,.:) ]*)$/s.exec(x); if (m[1] || m[3]) { const h = look(m[2]); if (h !== undefined) return lead + m[1] + h + m[3] + tail; }
  for (const [a, b] of [[': ', ': '], [' oder ', OR], [' und ', AND], [', ', ', ']]) { const i = x.indexOf(a); if (i > 0) return lead + core(x.slice(0, i), false) + b + core(x.slice(i + a.length), false) + tail; }
  return s;
}
export function tr(s) { if (LANG === 'de' || !s) return s; let r = memo.get(s); if (r === undefined) { r = figures(core(s)); if (memo.size > 20000) memo.clear(); memo.set(s, r); } return r; }

const done = new WeakMap(), ATTR = ['title', 'placeholder', 'aria-label'], SKIP = 'pre,textarea,script,style';
function text(n) { if (done.get(n) === n.data || n.parentElement?.closest(SKIP)) return; const r = tr(n.data); done.set(n, r); if (r !== n.data) n.data = r; }
function attrs(e) { for (const a of ATTR) { const v = e.getAttribute(a); if (v && e['_' + a] !== v) { const r = tr(v); e['_' + a] = r; if (r !== v) e.setAttribute(a, r); } } }
function walk(n) { if (n.nodeType === 3) return text(n); if (n.nodeType !== 1) return; attrs(n); for (const c of n.childNodes) walk(c); }
if (LANG !== 'de') {
  load((await import('./en.js')).default); if (LANG !== 'en') load((await import(`./${LANG}.js`)).default);      // fehlt eine Zeile, kommt sie englisch
  document.documentElement.lang = LANG; walk(document.body);
  new MutationObserver(L => { for (const m of L) if (m.type === 'childList') m.addedNodes.forEach(walk); else if (m.type === 'characterData') text(m.target); else attrs(m.target); }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTR });
  const ask = window.confirm.bind(window); window.confirm = t => ask(tr(t));
}
