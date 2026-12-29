#include "preflop.h"
#include <omp.h>
#include <cmath>
#include <cstdio>
#include <memory>
#include <random>
#include <stdexcept>

static PreTables TB;
PreTables& preTables() { return TB; }

void PreTables::load(const std::string& dir) {
  const auto& T = ::combos(); w.assign(NC * NC, 0); we.assign(NC * NC, 0);
  std::vector<double> cnt(NC * NC, 0), eqs(NC * NC, 0); for (float& c : combos) c = 0;
  for (int i = 0; i < NCOMBO; i++) combos[T.cls[i]]++;
  std::string f = dir + "/equity.bin"; std::vector<float> e(NC * NC);
  FILE* fp = fopen(f.c_str(), "rb"); bool ok = fp && fread(e.data(), 4, NC * NC, fp) == size_t(NC * NC); if (fp) fclose(fp);
  if (!ok) {
    // Zufallsboards; je Klasse genuegt wegen der Farbsymmetrie ein Vertreter
    const int B = 1500000; std::vector<double> win(NC * NC, 0), num(NC * NC, 0); int rep[NC];
    for (int i = 0; i < NCOMBO; i++) rep[T.cls[i]] = i;
#pragma omp parallel
    {
      std::mt19937 g(1234 + omp_get_thread_num()); constexpr int BL = 16000;
      std::vector<int16_t> W(size_t(NC) * NCOMBO, 0), M(size_t(NC) * NCOMBO, 0), s(NCOMBO), v(NCOMBO); std::vector<double> W2(size_t(NC) * NCOMBO, 0), M2(size_t(NC) * NCOMBO, 0); int cnt2 = 0;
      auto flush = [&]() { for (size_t i = 0; i < W.size(); i++) { W2[i] += W[i]; M2[i] += M[i]; W[i] = M[i] = 0; } cnt2 = 0; };
      std::vector<std::pair<uint32_t, int>> o;
#pragma omp for schedule(static)
      for (int b = 0; b < B; b++) {
        uint64_t d = 0; unsigned bs[4] = {0, 0, 0, 0}; for (int k = 0; k < 5;) { int c = g() % 52; if (d >> c & 1) continue; d |= 1ull << c; bs[suitOf(c)] |= 1u << rankOf(c); k++; }
        o.clear(); for (int i = 0; i < NCOMBO; i++) { v[i] = !((d >> T.a[i] & 1) || (d >> T.b[i] & 1)); if (!v[i]) { s[i] = -1; continue; }
          unsigned m[4] = {bs[0], bs[1], bs[2], bs[3]}; m[suitOf(T.a[i])] |= 1u << rankOf(T.a[i]); m[suitOf(T.b[i])] |= 1u << rankOf(T.b[i]); o.push_back({evalMasks(m), i}); }
        std::sort(o.begin(), o.end()); int r = -1; uint32_t last = 0xffffffff; for (auto& x : o) { if (x.first != last) { r++; last = x.first; } s[x.second] = int16_t(r); }
        for (int i = 0; i < NC; i++) { if (!v[rep[i]]) continue; int16_t* q = &W[size_t(i) * NCOMBO]; int16_t* z = &M[size_t(i) * NCOMBO]; const int16_t si = s[rep[i]]; const int16_t *sj = s.data(), *vj = v.data();
          for (int j = 0; j < NCOMBO; j++) { q[j] += int16_t(((si > sj[j]) + (si >= sj[j])) * vj[j]); z[j] += vj[j]; } }
        if (++cnt2 == BL) flush();
      }
      flush();
#pragma omp critical
      for (int i = 0; i < NC; i++) for (int j = 0; j < NCOMBO; j++) { int x = rep[i]; if (T.a[x] == T.a[j] || T.a[x] == T.b[j] || T.b[x] == T.a[j] || T.b[x] == T.b[j]) continue;
        win[i * NC + T.cls[j]] += W2[size_t(i) * NCOMBO + j]; num[i * NC + T.cls[j]] += M2[size_t(i) * NCOMBO + j]; }
    }
    for (int a = 0; a < NC; a++) for (int b = 0; b < NC; b++) { double x = win[a * NC + b] + 2 * num[b * NC + a] - win[b * NC + a], y = 2 * (num[a * NC + b] + num[b * NC + a]); e[a * NC + b] = y > 0 ? float(x / y) : 0.5f; }
    fp = fopen(f.c_str(), "wb"); if (fp) { fwrite(e.data(), 4, NC * NC, fp); fclose(fp); }
  }
  for (int i = 0; i < NCOMBO; i++) for (int j = 0; j < NCOMBO; j++) if (T.a[i] != T.a[j] && T.a[i] != T.b[j] && T.b[i] != T.a[j] && T.b[i] != T.b[j]) cnt[T.cls[i] * NC + T.cls[j]]++;
  for (int a = 0; a < NC; a++) for (int b = 0; b < NC; b++) { w[a * NC + b] = float(cnt[a * NC + b] / combos[a] / 1225.0); we[a * NC + b] = w[a * NC + b] * e[a * NC + b]; }
  calcMw(dir);
  // Startwerte der Realisierung, bis kalibrierte Werte geladen werden
  for (int t = 0; t < 3; t++) for (int ip = 0; ip < 2; ip++) for (int ag = 0; ag < 2; ag++) for (int h = 0; h < NC; h++) {
    int r = h / 13, c = h % 13, hi = 12 - std::min(r, c), lo = 12 - std::max(r, c); bool su = c > r, pr = r == c; double R = ip ? 1.0 : 0.82; if (ag) R += 0.05;
    if (pr) R += hi >= 8 ? 0.12 : -0.02; else { if (su) R += 0.10; else R -= 0.04; int gap = hi - lo; if (gap <= 2) R += 0.04; if (gap >= 5 && hi < 12) R -= 0.08; if (hi + lo >= 19) R += 0.05; if (lo < 6 && !su) R -= 0.10; }
    real[t][ip][ag][h] = float(R); }
}
// Wahrer Gewinnanteil gegen 2 und 3 Gegner (Zufallsziehung) geteilt durch die Formel 1/(1+Summe(1/e-1))
void PreTables::calcMw(const std::string& dir) {
  std::string f = dir + "/multiway.bin"; FILE* fp = fopen(f.c_str(), "rb"); bool ok = fp && fread(mw, 4, 4 * NC, fp) == size_t(4 * NC); if (fp) fclose(fp); if (ok) return;
  const auto& T = ::combos(); std::vector<std::pair<float, int>> o; for (int a = 0; a < NC; a++) { float s = 0; for (int b = 0; b < NC; b++) s += we[a * NC + b]; o.push_back({-s, a}); } std::sort(o.begin(), o.end());
  auto top = [&](double lo, double hi) { std::vector<float> r(NC, 0); double c = 0; for (auto& x : o) { if (c >= lo * NCOMBO && c < hi * NCOMBO) r[x.second] = 1; c += combos[x.second]; } return r; };
  const std::vector<std::vector<float>> rg{top(0, .15), top(0, .3), top(.05, .35), top(0, .5)};
  for (int h = 0; h < NC; h++) mw[0][h] = mw[1][h] = 1;
#pragma omp parallel for schedule(dynamic, 1)
  for (int h = 0; h < NC; h++) for (int k = 2; k <= 3; k++) {
    std::mt19937 g(h * 10 + k); double ratio = 0;
    for (auto& r : rg) {
      double m = 0, e = 0; for (int b = 0; b < NC; b++) { m += w[h * NC + b] * r[b]; e += we[h * NC + b] * r[b]; } e /= m; double form = 1 / (1 + k * (1 / e - 1)), win = 0; int t = 0;
      std::vector<int> mine, opp; for (int i = 0; i < NCOMBO; i++) { if (T.cls[i] == h) mine.push_back(i); if (r[T.cls[i]] > 0) opp.push_back(i); }
      while (t < 60000) { int c[4][2], z = mine[g() % mine.size()]; c[0][0] = T.a[z]; c[0][1] = T.b[z]; uint64_t d = 1ull << T.a[z] | 1ull << T.b[z]; bool good = true;
        for (int j = 1; j <= k && good; j++) { z = opp[g() % opp.size()]; uint64_t q = 1ull << T.a[z] | 1ull << T.b[z]; good = !(d & q); d |= q; c[j][0] = T.a[z]; c[j][1] = T.b[z]; }
        if (!good) continue;
        unsigned bs[4] = {0, 0, 0, 0}; for (int j = 0; j < 5;) { int x = g() % 52; if (d >> x & 1) continue; d |= 1ull << x; bs[suitOf(x)] |= 1u << rankOf(x); j++; }
        uint32_t best = 0, me = 0; int nb = 0; for (int j = 0; j <= k; j++) { unsigned y[4] = {bs[0], bs[1], bs[2], bs[3]}; for (int q : c[j]) y[suitOf(q)] |= 1u << rankOf(q); uint32_t v = evalMasks(y); if (!j) me = v; if (v > best) { best = v; nb = 1; } else if (v == best) nb++; }
        if (me == best) win += 1.0 / nb; t++; }
      ratio += win / t / form / double(rg.size()); }
    mw[k][h] = float(ratio); }
  fp = fopen(f.c_str(), "wb"); if (fp) { fwrite(mw, 4, 4 * NC, fp); fclose(fp); }
}
void PreTables::loadReal(const std::string& file) {
  FILE* f = fopen(file.c_str(), "r"); if (!f) return; float v; std::vector<float> all;
  while (fscanf(f, "%f", &v) == 1) all.push_back(v); fclose(f);
  if (all.size() != 12 * NC) return; memcpy(real, all.data(), sizeof(real));
}

namespace {
struct Buf { std::vector<std::unique_ptr<float[]>> b; size_t p = 0; float* get() { constexpr size_t K = 352; if (p / 512 >= b.size()) b.emplace_back(new float[K * 512]); float* r = b[p / 512].get() + (p % 512) * K; p++; return r; } };
thread_local Buf BF; struct Mk { size_t p = BF.p; ~Mk() { BF.p = p; } };
constexpr double EPS = 1e-9;
// Hinter jeder Range (169 Werte) liegt ihre Masse aus Sicht jeder Gegnerhand (Card Removal).
inline void massOf(float* r) { for (int h = 0; h < NC; h++) { const float* a = &TB.w[h * NC]; float m = 0; for (int x = 0; x < NC; x++) m += a[x] * r[x]; r[NC + h] = m; } }
}

void PreflopSolver::init(const PreCfg& c) {
  cfg = c; nodes.clear(); tot_ = 0; iter = 0; if (c.n < 2 || c.n > MAXN) throw std::runtime_error("Preflop: 2 bis 10 Spieler");
  for (int i = 0; i < c.n; i++) if (c.range[i].size() != NC) throw std::runtime_error("Preflop: Range braucht 169 Werte");
  PreNode r; r.kind = PreNode::ACT; r.raises = c.raises; r.aggr = c.aggr;
  for (int i = 0; i < MAXN; i++) r.contrib[i] = i < c.n ? c.contrib[i] : 0;
  for (int i = 0; i < c.n; i++) { if (c.folded[i]) r.folded |= 1 << i; if (c.vol[i]) r.vol |= 1 << i; }
  build(r, c.toAct, c.nTo, c.cur, c.lastRaise, 0);
  for (int i = int(nodes.size()) - 1; i >= 0; i--) { int s = 1; for (auto& a : nodes[i].acts) s += nodes[a.child].size; nodes[i].size = s; }
  for (int i = 0; i < c.n; i++) { cfg.range[i].resize(2 * NC); massOf(cfg.range[i].data()); }
  reg_.assign(tot_, 0); str_.assign(tot_, 0);
}

int PreflopSolver::build(PreNode st, int p, int nTo, double cur, double lastRaise, int lp) {
  int live = 0, chips = 0; for (int i = 0; i < cfg.n; i++) if (!(st.folded >> i & 1)) { live++; if (cfg.stack[i] - st.contrib[i] > EPS) chips++; }
  st.acts.clear(); int id = int(nodes.size()); if (id > cfg.maxNodes) throw std::runtime_error("Preflop-Baum zu gross");
  if (live == 1) { st.kind = PreNode::FOLD; nodes.push_back(st); return id; }
  if (nTo == 0) { st.kind = PreNode::SHOW; st.allin = chips <= 1; nodes.push_back(st); return id; }
  int nx = (p + 1) % cfg.n; double rem = cfg.stack[p] - st.contrib[p], call = std::max(0.0, cur - st.contrib[p]); double maxO = 0; bool oc = false;
  for (int i = 0; i < cfg.n; i++) if (i != p && !(st.folded >> i & 1)) { maxO = std::max(maxO, cfg.stack[i]); if (cfg.stack[i] - st.contrib[i] > EPS) oc = true; }
  if ((st.folded >> p & 1) || rem <= EPS || (call <= EPS && !oc)) return build(st, nx, nTo - 1, cur, lastRaise, lp);
  st.kind = PreNode::ACT; st.player = p; std::vector<PfAction> A; bool on = lp >= 0 && lp < int(cfg.line.size());
  char lt = on ? cfg.line[lp].t : 0; int nv = __builtin_popcount(st.vol & ~st.folded); bool vol = st.vol >> p & 1; int lim = 0;
  for (int i = 0; i < cfg.n; i++) if (i != p && (st.vol >> i & 1) && !(st.folded >> i & 1)) lim++;
  bool ip = st.aggr < 0 || cfg.postRank[p] > cfg.postRank[st.aggr];
  if (call > EPS) A.push_back({'f', 0, -1}); else A.push_back({'x', cur, -1});
  if (call > EPS) {
    bool ok; if (st.raises == 0) ok = lim > 0 || cfg.limpAll || (cfg.sbLimp && st.contrib[p] > EPS); else if (st.raises == 1) ok = true; else ok = vol;
    if (ok && !vol && nv >= cfg.maxFlop - 1 && st.raises > 0) ok = false;
    if (rem <= call + EPS) ok = true;
    if (ok || lt == 'c') A.push_back({'c', std::min(cur, st.contrib[p] + rem), -1});
  }
  double mx = std::min(st.contrib[p] + rem, maxO); std::vector<double> to; double eff = mx;
  if (oc && mx > cur + EPS) {
    double t = 0; bool ai = false; int callers = std::max(0, lim - 1);
    if (st.raises == 0) { t = (st.contrib[p] > EPS && lim == 0 && call > EPS ? cfg.openSb : cfg.open) + cfg.limpAdd * lim + (st.contrib[p] > EPS && lim > 0 ? 0.5 : 0); ai = eff <= 16; }
    else if (st.raises == 1) { t = cur * (ip ? cfg.ip3 : cfg.oop3) + callers * cur; ai = eff <= 32; }
    else if (st.raises == 2) { t = cur * (ip ? cfg.ip4 : cfg.oop4); ai = eff <= 65; }
    else if (st.raises == 3) t = mx;
    if (t > 0) { if (t > 0.42 * eff) t = mx; to.push_back(t); if (ai && t < mx) to.push_back(mx); }
  }
  double lto = -1;
  if (on && lt == 'b' && mx > cur + EPS) { lto = std::min(cfg.line[lp].to, mx); int b = -1; double bd = 0.25;
    for (size_t i = 0; i < to.size(); i++) { double d = std::fabs(std::log(to[i] / lto)); if (d < bd) { bd = d; b = int(i); } }
    if (b >= 0) to[b] = lto; else to.push_back(lto); }
  std::sort(to.begin(), to.end()); for (double t : to) A.push_back({'b', t, -1});
  st.off = tot_; tot_ += int64_t(A.size()) * NC; nodes.push_back(st); nodes[id].acts = A;
  for (size_t i = 0; i < A.size(); i++) {
    PreNode c = st; int l = -1; if (on && ((lt == A[i].t && lt != 'b') || (lt == 'b' && A[i].t == 'b' && std::fabs(A[i].to - lto) < 1e-6))) l = lp + 1; int ch;
    if (A[i].t == 'f') { c.folded |= 1 << p; ch = build(c, nx, nTo - 1, cur, lastRaise, l); }
    else if (A[i].t == 'x') ch = build(c, nx, nTo - 1, cur, lastRaise, l);
    else { c.contrib[p] = A[i].to; c.vol |= 1 << p;
      if (A[i].t == 'b') { c.raises++; c.aggr = p; ch = build(c, nx, cfg.n - 1, A[i].to, A[i].to - cur, l); } else ch = build(c, nx, nTo - 1, cur, lastRaise, l); }
    nodes[id].acts[i].child = ch;
  }
  return id;
}

void PreflopSolver::term(const PreNode& nd, int p, const float* const* reach, float* out) const {
  double tot = cfg.dead; for (int i = 0; i < cfg.n; i++) tot += nd.contrib[i];
  int act[MAXN], k = 0; float ms[NC]; std::fill(ms, ms + NC, 1.f);
  for (int i = 0; i < cfg.n; i++) if (i != p) { const float* m = reach[i] + NC; for (int h = 0; h < NC; h++) ms[h] *= m[h]; if (!(nd.folded >> i & 1)) act[k++] = i; }
  if (nd.folded >> p & 1) { for (int h = 0; h < NC; h++) out[h] = float(-nd.contrib[p]) * ms[h]; return; }
  if (nd.kind == PreNode::FOLD) {
    double mo = 0; for (int i = 0; i < cfg.n; i++) if (i != p) mo = std::max(mo, nd.contrib[i]); double raked = tot - std::max(0.0, nd.contrib[p] - mo);
    double rk = raked >= cfg.rakePreflopFrom ? cfg.rake.of(raked) : 0; for (int h = 0; h < NC; h++) out[h] = float(tot - rk - nd.contrib[p]) * ms[h]; return;
  }
  float E[MAXN][NC];
  for (int j = 0; j < k; j++) { const float *r = reach[act[j]], *m = r + NC;
    for (int h = 0; h < NC; h++) { const float* b = &TB.we[h * NC]; float e = 0; for (int x = 0; x < NC; x++) e += b[x] * r[x]; E[j][h] = m[h] > 1e-12f ? std::min(1.f, e / m[h]) : 0.5f; } }
  // Realisierungsfaktor
  float R[NC]; std::fill(R, R + NC, 1.f);
  if (!nd.allin) {
    double bestIp = 1; for (int j = 0; j < k; j++) { if (cfg.postRank[act[j]] > cfg.postRank[p]) bestIp = 0; }
    double effS = 0; for (int j = 0; j < k; j++) effS = std::max(effS, std::min(cfg.stack[p] - nd.contrib[p], cfg.stack[act[j]] - nd.contrib[act[j]]));
    int t = nd.raises <= 1 ? 0 : nd.raises == 2 ? 1 : 2; double ref = t == 0 ? 17 : t == 1 ? 4.2 : 1.3, spr = effS / tot;
    double f = std::min(1.15, std::log1p(spr) / std::log1p(ref)); const float* q = TB.real[t][int(bestIp)][nd.aggr == p]; double mw = k >= 2 ? (bestIp ? 0.99 : 0.94) : 1;
    for (int h = 0; h < NC; h++) R[h] = float((1 + (q[h] - 1) * f) * mw);
  }
  // Haupt- und Nebenpots
  double lev[MAXN]; int nl = 0; lev[nl++] = nd.contrib[p]; for (int j = 0; j < k; j++) lev[nl++] = nd.contrib[act[j]]; std::sort(lev, lev + nl);
  nl = int(std::unique(lev, lev + nl, [](double a, double b) { return b - a < 1e-9; }) - lev); double prev = 0, amt[MAXN], raked = 0; int el[MAXN];
  for (int l = 0; l < nl; l++) { double a = l == 0 ? cfg.dead : 0; int cnt = 0; el[l] = 0;
    for (int i = 0; i < cfg.n; i++) { bool fo = nd.folded >> i & 1; double hi = std::min(nd.contrib[i], fo && l + 1 == nl ? 1e18 : lev[l]); a += std::max(0.0, hi - prev); if (!fo && nd.contrib[i] >= lev[l] - 1e-9) cnt++; }
    for (int j = 0; j < k; j++) if (nd.contrib[act[j]] >= lev[l] - 1e-9) el[l] |= 1 << j;
    amt[l] = a; if (cnt > 1) raked += a; prev = lev[l]; }
  double keep = raked > 0 ? 1 - cfg.rake.of(raked) / raked : 1;
  for (int h = 0; h < NC; h++) {
    double m = ms[h], v = -nd.contrib[p];
    for (int l = 0; l < nl; l++) { if (nd.contrib[p] < lev[l] - 1e-9) break; if (!el[l]) { v += amt[l]; continue; }
      // Mehrere Gegner: 1/(1+Summe(1/e-1)). Ein Produkt der Einzel-Equities waere viel zu klein, weil die Ergebnisse zusammenhaengen.
      double o = 0; for (int j = 0; j < k; j++) if (el[l] >> j & 1) o += 1.0 / std::max(1e-4f, E[j][h]) - 1.0; int c = __builtin_popcount(el[l]); double e = 1.0 / (1.0 + o) * TB.mw[std::min(c, 3)][h];
      v += amt[l] * keep * std::min(1.0, e * R[h]); }
    out[h] = float(m * v);
  }
}

void PreflopSolver::strat(const PreNode& nd, bool avg, float* s) const {
  const int A = int(nd.acts.size()); const float* r = (avg ? &str_[nd.off] : &reg_[nd.off]); float z[NC] = {0};
  for (int a = 0; a < A; a++) for (int h = 0; h < NC; h++) { float v = std::max(r[a * NC + h], 0.f); s[a * NC + h] = v; z[h] += v; }
  for (int a = 0; a < A; a++) for (int h = 0; h < NC; h++) s[a * NC + h] = z[h] > 1e-20f ? s[a * NC + h] / z[h] : 1.f / A;
}

void PreflopSolver::go(int id, int p, const float* const* reach, const float* own, float* out, PostflopSolver::Mode m) {
  const PreNode& nd = nodes[id]; if (nd.kind != PreNode::ACT) { term(nd, p, reach, out); return; }
  if (nd.folded >> p & 1) {  // schon ausgestiegen: Ergebnis steht fest
    for (int h = 0; h < NC; h++) out[h] = float(-nd.contrib[p]);
    for (int i = 0; i < cfg.n; i++) if (i != p) { const float* m = reach[i] + NC; for (int h = 0; h < NC; h++) out[h] *= m[h]; }
    return; }
  Mk mk; const int A = int(nd.acts.size()), q = nd.player; float sig[6 * NC]; if (A > 6) return; strat(nd, m != PostflopSolver::TRAIN, sig);
  float* cv[6]; float* rq[6]; for (int a = 0; a < A; a++) { cv[a] = BF.get(); rq[a] = BF.get(); }
  const float e = m == PostflopSolver::TRAIN ? float(cfg.eps) : 0.f, eu = e / A; const float* src = q == p ? own : reach[q];
  for (int a = 0; a < A; a++) for (int h = 0; h < NC; h++) rq[a][h] = src[h] * ((q == p && m != PostflopSolver::TRAIN) ? 1.f : sig[a * NC + h] * (1 - e) + eu);
  if (q != p) { for (int h = 0; h < NC; h++) rq[A - 1][NC + h] = src[NC + h];
    for (int a = 0; a < A - 1; a++) { massOf(rq[a]); for (int h = 0; h < NC; h++) rq[A - 1][NC + h] -= rq[a][NC + h]; }
    for (int h = 0; h < NC; h++) rq[A - 1][NC + h] = std::max(rq[A - 1][NC + h], 0.f); }
  auto one = [&](int a) { if (q == p) { go(nd.acts[a].child, p, reach, rq[a], cv[a], m); return; }
    const float* nr[MAXN]; for (int i = 0; i < cfg.n; i++) nr[i] = reach[i]; nr[q] = rq[a]; go(nd.acts[a].child, p, nr, own, cv[a], m); };
  if (nd.size > 400 && omp_in_parallel()) {
    for (int a = 0; a < A; a++) {
#pragma omp task firstprivate(a) shared(one)
      one(a);
    }
#pragma omp taskwait
  } else for (int a = 0; a < A; a++) one(a);
  if (q != p) { for (int h = 0; h < NC; h++) out[h] = 0; for (int a = 0; a < A; a++) for (int h = 0; h < NC; h++) out[h] += cv[a][h]; return; }
  if (m == PostflopSolver::BR) { for (int h = 0; h < NC; h++) { out[h] = cv[0][h]; for (int a = 1; a < A; a++) out[h] = std::max(out[h], cv[a][h]); } return; }
  for (int h = 0; h < NC; h++) { out[h] = 0; for (int a = 0; a < A; a++) out[h] += sig[a * NC + h] * cv[a][h]; }
  if (m != PostflopSolver::TRAIN) return;
  float *R = &reg_[nd.off], *S = &str_[nd.off]; const float cp = float(cPos_), cn = float(cNeg_), cs = float(cStr_);
  for (int a = 0; a < A; a++) for (int h = 0; h < NC; h++) { float& r = R[a * NC + h]; r = (r > 0 ? r * cp : r * cn) + cv[a][h] - out[h]; float& s = S[a * NC + h]; s = s * cs + own[h] * sig[a * NC + h]; }
}

void PreflopSolver::run(int K) {
#pragma omp parallel
#pragma omp single
  for (int k = 0; k < K; k++) {
    double t = iter, a = std::pow(t, 1.5); cPos_ = a / (a + 1); cNeg_ = 0.5; cStr_ = std::pow(t / (t + 1), 2.5);
    for (int p = 0; p < cfg.n; p++) { if (cfg.folded[p]) continue; const float* r[MAXN]; for (int i = 0; i < cfg.n; i++) r[i] = cfg.range[i].data(); std::vector<float> own(NC, 1.f), out(NC); go(0, p, r, own.data(), out.data(), PostflopSolver::TRAIN); }
    iter++;
  }
}
double PreflopSolver::gain(double* ev) {
  double g = 0;
#pragma omp parallel
#pragma omp single
  for (int p = 0; p < cfg.n; p++) { ev[p] = 0; if (cfg.folded[p]) continue; const float* r[MAXN]; for (int i = 0; i < cfg.n; i++) r[i] = cfg.range[i].data(); std::vector<float> own(NC, 1.f), x(NC), y(NC);
    go(0, p, r, own.data(), x.data(), PostflopSolver::EVAL); go(0, p, r, own.data(), y.data(), PostflopSolver::BR); double a = 0, b = 0, c = 0;
    for (int h = 0; h < NC; h++) { double w = TB.combos[h] * r[p][h]; a += w * x[h]; b += w * y[h]; c += w; }
    double z = 0; for (int h = 0; h < NC; h++) { double m = TB.combos[h] * r[p][h]; for (int i = 0; i < cfg.n; i++) if (i != p) m *= r[i][NC + h]; z += m; }
    ev[p] = a / z; g += (b - a) / z; }
  return g;
}
PreflopSolver::Info PreflopSolver::query(const std::vector<int>& path, double kappa, double tau) {
  int id = 0; Info I; I.player = -1; std::vector<std::vector<float>> rc(cfg.n); for (int i = 0; i < cfg.n; i++) rc[i] = cfg.range[i];
  float sig[6 * NC]; std::vector<std::vector<float>> ev;
  auto evs = [&](const PreNode& nd) { ev.clear(); const float* r[MAXN]; for (int i = 0; i < cfg.n; i++) r[i] = rc[i].data(); std::vector<float> own(NC, 1.f), ms(NC, 1.f);
    for (int i = 0; i < cfg.n; i++) if (i != nd.player) for (int h = 0; h < NC; h++) ms[h] *= r[i][NC + h];
    for (auto& a : nd.acts) { std::vector<float> v(NC);
#pragma omp parallel
#pragma omp single
      go(a.child, nd.player, r, own.data(), v.data(), PostflopSolver::BR);
      for (int h = 0; h < NC; h++) v[h] = ms[h] > 0 ? float(v[h] / ms[h]) : 0.f; ev.push_back(v); }
    // auf "Fold = 0" beziehen; der Fold-Wert enthaelt dieselbe Masse
    std::vector<float> base(NC, float(-nd.contrib[nd.player])); if (nd.acts[0].t == 'f') base = ev[0];
    for (auto& v : ev) for (int h = 0; h < NC; h++) v[h] -= base[h]; };
  for (int s : path) { const PreNode& nd = nodes[id]; if (nd.kind != PreNode::ACT || s < 0 || s >= int(nd.acts.size())) throw std::runtime_error("Preflop-Pfad ungueltig"); strat(nd, true, sig);
    if (kappa > 0) { evs(nd); for (int h = 0; h < NC; h++) { float b = ev[0][h], z = 0; for (auto& v : ev) b = std::max(b, v[h]); for (size_t a = 0; a < ev.size(); a++) { float& x = sig[a * NC + h]; x += float(kappa * std::exp(-(b - ev[a][h]) / tau)); z += x; } for (size_t a = 0; a < ev.size(); a++) sig[a * NC + h] /= z; } }
    for (int h = 0; h < NC; h++) rc[nd.player][h] *= sig[s * NC + h]; massOf(rc[nd.player].data()); id = nd.acts[s].child; }
  const PreNode& nd = nodes[id]; I.reach = rc; for (auto& v : I.reach) v.resize(NC); if (nd.kind != PreNode::ACT) return I; I.player = nd.player; strat(nd, true, sig); evs(nd); I.ev = ev;
  for (size_t a = 0; a < nd.acts.size(); a++) I.strat.emplace_back(sig + a * NC, sig + (a + 1) * NC); return I;
}
