// Reaktion auf die Maus: Elemente mit .move bekommen ihre Lage zur Maus als --mx und --my (je -1 bis 1)
const calm = matchMedia('(prefers-reduced-motion: reduce)'); let raf = 0, ev, last;
const clear = e => { e?.style.removeProperty('--mx'); e?.style.removeProperty('--my'); };
addEventListener('pointermove', e => {
  if (e.pointerType !== 'mouse' || calm.matches) return; ev = e;
  raf ||= requestAnimationFrame(() => { raf = 0; const t = ev.target.closest?.('.move'); if (t !== last) { clear(last); last = t; } if (!t) return;
    const r = t.getBoundingClientRect(); t.style.setProperty('--mx', ((ev.clientX - r.left) / r.width * 2 - 1).toFixed(3)); t.style.setProperty('--my', ((ev.clientY - r.top) / r.height * 2 - 1).toFixed(3)); });
}, { passive: true });
document.documentElement.addEventListener('pointerleave', () => { clear(last); last = null; });
