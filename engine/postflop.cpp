#include "postflop.h"
#include <omp.h>
#include <cmath>
#include <memory>
#include <stdexcept>

namespace {
constexpr double EPS = 1e-9;

// Stapelspeicher je Thread, damit in der Rekursion nichts alloziert wird.
struct Arena {
  static constexpr size_t CH = 1 << 20;
  std::vector<std::unique_ptr<float[]>> ch; size_t c = 0, pos = 0;
  float* get(size_t k) {
    k = (k + 15) & ~size_t(15);
    if (k > CH) throw std::runtime_error("Arena: Block zu gross");
    if (pos + k > CH) { c++; pos = 0; }
    while (c >= ch.size()) ch.emplace_back(static_cast<float*>(new float[CH]));
    float* r = ch[c].get() + pos; pos += k; return r;
  }
};
thread_local Arena AR;
struct Mark { size_t c, p; Mark() : c(AR.c), p(AR.pos) {} ~Mark() { AR.c = c; AR.pos = p; } };
}  // namespace

// ---------------------------------------------------------------- Aufbau

void PostflopSolver::init(const PfConfig& c) {
  cfg = c; iter = 0; nodes.clear();
  const auto& T = combos();
  if (cfg.board.size() < 3 || cfg.board.size() > 5) throw std::runtime_error("Board braucht 3 bis 5 Karten");
  if (cfg.np < 2 || cfg.np > MAXP) throw std::runtime_error("2 bis 4 Spieler");
  s0 = int(cfg.board.size()) - 3;
  if (cfg.lastStreet < s0) cfg.lastStreet = s0;
  uint64_t dead = 0;
  for (int x : cfg.board) {
    if (x < 0 || x > 51 || (dead >> x & 1)) throw std::runtime_error("Board ungueltig");
    dead |= 1ull << x;
  }
  for (int p = 0; p < cfg.np; p++) {
    hc1[p].clear(); hc2[p].clear(); hcombo[p].clear(); w0[p].clear();
    for (int i = 0; i < NCOMBO; i++) {
      if (cfg.range[p][i] <= 0 || (dead >> T.a[i] & 1) || (dead >> T.b[i] & 1)) continue;
      hc1[p].push_back(T.a[i]); hc2[p].push_back(T.b[i]); hcombo[p].push_back(i); w0[p].push_back(cfg.range[p][i]);
    }
    n[p] = int(hcombo[p].size());
    if (!n[p]) throw std::runtime_error("Range eines Spielers ist leer");
    for (int k = 0; k < 52; k++) {
      hasCard_[p][k].assign(n[p], 0);
      for (int h = 0; h < n[p]; h++) hasCard_[p][k][h] = hc1[p][h] == k || hc2[p][h] == k;
    }
  }
  std::vector<int> pos[MAXP];
  for (int p = 0; p < cfg.np; p++) {
    pos[p].assign(NCOMBO, -1);
    for (int h = 0; h < n[p]; h++) pos[p][hcombo[p][h]] = h;
  }
  for (int p = 0; p < cfg.np; p++)
    for (int q = 0; q < cfg.np; q++) {
      same_[p][q].resize(n[p]);
      for (int h = 0; h < n[p]; h++) same_[p][q][h] = pos[q][hcombo[p][h]];
    }
  // Farbsymmetrien der Ranges
  auto sw = [](int card, int a, int b) { int s = suitOf(card); return s == a ? card - a + b : s == b ? card - b + a : card; };
  bool rs[4][4] = {};
  for (int a = 0; a < 4; a++)
    for (int b = a + 1; b < 4; b++) {
      bool ok = cfg.iso;
      for (int p = 0; ok && p < cfg.np; p++)
        for (int i = 0; ok && i < NCOMBO; i++)
          if (std::fabs(cfg.range[p][i] - cfg.range[p][comboIndex(sw(T.a[i], a, b), sw(T.b[i], a, b))]) > 1e-6) ok = false;
      rs[a][b] = ok;
    }
  auto boardSym = [&](uint64_t d, int a, int b) {
    unsigned ra = 0, rb = 0;
    for (int r = 0; r < 13; r++) { ra |= unsigned(d >> (r * 4 + a) & 1) << r; rb |= unsigned(d >> (r * 4 + b) & 1) << r; }
    return ra == rb;
  };
  for (int p = 0; p < cfg.np; p++)
    for (int a = 0; a < 4; a++)
      for (int b = a + 1; b < 4; b++) {
        auto& v = perm_[p][a * 4 + b]; v.clear();
        if (!rs[a][b] || !boardSym(dead, a, b)) continue;
        v.resize(n[p]);
        for (int h = 0; h < n[p]; h++) v[h] = pos[p][comboIndex(sw(hc1[p][h], a, b), sw(hc2[p][h], a, b))];
      }
  // Boards und Isomorphie
  for (int s = 0; s < 3; s++) { nb_[s] = 0; boardCards_[s][0].clear(); boardCards_[s][1].clear(); }
  deals_[0].clear(); deals_[1].clear();
  nb_[s0] = 1; boardCards_[s0][0].push_back(-1); boardCards_[s0][1].push_back(-1);
  std::vector<uint64_t> bd{dead}; std::vector<std::vector<std::pair<int, int>>> valid(1);
  for (int a = 0; a < 4; a++) for (int b = a + 1; b < 4; b++) if (rs[a][b] && boardSym(dead, a, b)) valid[0].push_back({a, b});
  std::vector<uint64_t> bdS[3]; bdS[s0] = bd;
  for (int s = s0; s < 2; s++) {
    std::vector<std::vector<std::pair<int, int>>> nv;
    deals_[s].resize(nb_[s]);
    for (int b = 0; b < nb_[s]; b++) {
      int rep[4] = {0, 1, 2, 3};
      for (auto& v : valid[b]) if (rep[v.second] == v.second) rep[v.second] = rep[v.first];
      for (int k = 0; k < 52; k++) {
        if (bdS[s][b] >> k & 1) continue;
        if (rep[suitOf(k)] != suitOf(k)) continue;
        Deal d; d.card = k; d.child = nb_[s + 1]++;
        for (int u = 0; u < 4; u++) if (u != suitOf(k) && rep[u] == suitOf(k)) d.swaps.push_back(suitOf(k) * 4 + u);
        deals_[s][b].push_back(d);
        uint64_t nd = bdS[s][b] | 1ull << k; bdS[s + 1].push_back(nd);
        boardCards_[s + 1][0].push_back(s + 1 == 1 ? k : boardCards_[1][0][b]);
        boardCards_[s + 1][1].push_back(s + 1 == 2 ? k : -1);
        std::vector<std::pair<int, int>> w;
        for (auto& v : valid[b]) if (boardSym(nd, v.first, v.second)) w.push_back(v);
        nv.push_back(w);
      }
    }
    valid = nv;
  }
  // Baum
  for (int s = 0; s < 3; s++) { stride_[s] = 0; nid_[s] = 0; }
  PfNode root; root.street = s0;
  if (cfg.mid.on) {
    const auto& m = cfg.mid; root.foldedMask = uint8_t(m.folded);
    for (int p = 0; p < cfg.np; p++) root.contrib[p] = root.streetContrib[p] = m.com[p];
    if (m.toAct < 0 || m.toAct >= cfg.np || m.nTo < 1 || m.nTo > cfg.np || (m.folded >> m.toAct & 1)) throw std::runtime_error("Startlage ungueltig");
    build(root, m.toAct, m.nTo, m.cur, m.lastRaise, m.raises, 0);
  } else build(root, 0, cfg.np, 0, 0, 0, 0);
  double bytes = 0; int nsum = 0;
  for (int p = 0; p < cfg.np; p++) nsum += n[p];
  for (int s = 0; s < 3; s++) bytes += double(nb_[s]) * (stride_[s] * 4.0 + nid_[s] * 8.0);
  bytes += double(nb_[2]) * nsum * 4;
  mem_ = bytes / 1048576;
  if (mem_ > cfg.memLimitMb) return;       // Aufrufer prueft memMb()
  for (int s = 0; s < 3; s++) {
    reg_[s].assign(nb_[s] * stride_[s], 0); str_[s].assign(nb_[s] * stride_[s], 0);
    scR_[s].assign(int64_t(nb_[s]) * nid_[s], 0); scS_[s].assign(int64_t(nb_[s]) * nid_[s], 0);
  }
  // Showdown-Reihenfolge je River-Board
  show_.assign(nb_[2], ShowIdx());
#pragma omp parallel for schedule(dynamic, 8)
  for (int b = 0; b < nb_[2]; b++) {
    unsigned bs[4] = {0, 0, 0, 0};
    for (int k = 0; k < 52; k++) if (bdS[2][b] >> k & 1) bs[suitOf(k)] |= 1u << rankOf(k);
    std::vector<uint32_t> all; std::vector<std::pair<uint32_t, int>> v[MAXP];
    for (int p = 0; p < cfg.np; p++)
      for (int h = 0; h < n[p]; h++) {
        int x = hc1[p][h], y = hc2[p][h];
        if ((bdS[2][b] >> x & 1) || (bdS[2][b] >> y & 1)) continue;
        unsigned m[4] = {bs[0], bs[1], bs[2], bs[3]};
        m[suitOf(x)] |= 1u << rankOf(x); m[suitOf(y)] |= 1u << rankOf(y);
        uint32_t e = evalMasks(m); v[p].push_back({e, h}); all.push_back(e);
      }
    std::sort(all.begin(), all.end()); all.erase(std::unique(all.begin(), all.end()), all.end());
    for (int p = 0; p < cfg.np; p++) {
      std::sort(v[p].begin(), v[p].end());
      for (auto& q : v[p]) {
        show_[b].idx[p].push_back(q.second);
        show_[b].str[p].push_back(std::lower_bound(all.begin(), all.end(), q.first) - all.begin());
      }
    }
  }
}

bool PostflopSolver::allinDone(const PfNode& s) const {
  int k = 0;
  for (int p = 0; p < cfg.np; p++) if (!(s.foldedMask >> p & 1) && cfg.stack[p] - s.contrib[p] > EPS) k++;
  return k <= 1;
}

int PostflopSolver::closeStreet(PfNode st) {
  int id = int(nodes.size());
  if (st.street == 2) { st.kind = PfNode::SHOW; st.acts.clear(); nodes.push_back(st); return id; }
  st.kind = PfNode::CHANCE; st.acts.clear(); nodes.push_back(st);
  PfNode ch = st; ch.street++; for (double& x : ch.streetContrib) x = 0;
  int c = (allinDone(st) || ch.street > cfg.lastStreet) ? closeStreet(ch) : build(ch, 0, cfg.np, 0, 0, 0, -1);
  nodes[id].acts.push_back({'*', 0, c});
  return id;
}

int PostflopSolver::build(PfNode st, int p, int nTo, double cur, double lastRaise, int raises, int linePos) {
  int live = 0; for (int i = 0; i < cfg.np; i++) live += !(st.foldedMask >> i & 1);
  if (live == 1) { int id = int(nodes.size()); st.kind = PfNode::FOLD; st.acts.clear(); nodes.push_back(st); return id; }
  if (nTo == 0) return closeStreet(st);
  int nx = (p + 1) % cfg.np;
  double rem = cfg.stack[p] - st.contrib[p], toCall = cur - st.streetContrib[p];
  bool folded = st.foldedMask >> p & 1;
  double maxOther = 0; bool otherChips = false;
  for (int i = 0; i < cfg.np; i++) if (i != p && !(st.foldedMask >> i & 1)) {
    maxOther = std::max(maxOther, cfg.stack[i] - st.contrib[i] + st.streetContrib[i]);
    if (cfg.stack[i] - st.contrib[i] > EPS) otherChips = true;
  }
  if (folded || rem <= EPS || (toCall <= EPS && !otherChips)) return build(st, nx, nTo - 1, cur, lastRaise, raises, linePos);

  int id = int(nodes.size());
  st.kind = PfNode::ACT; st.player = p; st.acts.clear();
  std::vector<PfAction> A;
  if (toCall > EPS) { A.push_back({'f', 0, -1}); A.push_back({'c', std::min(cur, st.streetContrib[p] + rem), -1}); }
  else A.push_back({'x', cur, -1});
  double potNow = cfg.pot; for (int i = 0; i < cfg.np; i++) potNow += st.contrib[i];
  double maxTo = std::min(st.streetContrib[p] + rem, maxOther);
  std::vector<double> to;
  bool canRaise = otherChips && maxTo > cur + EPS;
  const StreetSizes& z = cfg.sizes[st.street][p];
  double pc = potNow + std::max(0.0, toCall);
  double minTo = std::min(maxTo, cur + std::max(lastRaise, 1.0));
  if (canRaise && raises < z.maxRaises) {
    if (raises < 2 || (cfg.mid.on && id == 0))      // an der eigenen Entscheidung immer eine normale Raise-Groesse
      for (double f : (cur <= EPS ? z.bet : z.raise)) to.push_back(cur + f * pc);
    else to.push_back(maxTo);
    if (z.allinSpr > 0 && (maxTo - cur) <= z.allinSpr * pc) to.push_back(maxTo);
  }
  for (double& t : to) {
    t = std::max(t, minTo);
    double behind = maxTo - t, potAfter = pc + 2 * (t - cur);
    if (t >= maxTo - EPS || behind < 0.15 * potAfter) t = maxTo;
  }
  bool onLine = linePos >= 0 && linePos < int(cfg.line.size());
  double lineTo = -1;
  if (onLine && cfg.line[linePos].t == 'b' && maxTo > cur + EPS) {
    lineTo = std::min(cfg.line[linePos].to, maxTo);
    // Gegner auf der gespielten Linie: benachbarte Groessen weglassen. Sonst verteilt der Solver die Haende
    // auf die Nachbargroesse und fuer die echte Groesse bleibt nur Rauschen uebrig.
    if (cfg.line[linePos].opp) to.erase(std::remove_if(to.begin(), to.end(), [&](double t) {
      return t < maxTo - EPS && std::fabs(std::log((t - cur + 1e-6) / (lineTo - cur + 1e-6))) < 0.8; }), to.end());
    int best = -1; double bd = 0.18;
    for (size_t i = 0; i < to.size(); i++) {
      double d = std::fabs(std::log((to[i] - cur + 1e-6) / (lineTo - cur + 1e-6)));
      if (d < bd) { bd = d; best = int(i); }
    }
    if (best >= 0) to[best] = lineTo; else to.push_back(lineTo);
  }
  std::sort(to.begin(), to.end());
  std::vector<double> u;
  for (double t : to) {
    if (!u.empty() && (t - cur) < 1.12 * (u.back() - cur)) {   // fast gleiche Groessen zusammenlegen
      if (std::fabs(t - lineTo) < EPS || (t >= maxTo - EPS && std::fabs(u.back() - lineTo) > EPS)) u.back() = t;
      continue;
    }
    u.push_back(t);
  }
  for (double t : u) A.push_back({'b', t, -1});
  st.nact = uint8_t(A.size()); st.off = stride_[st.street]; st.id = nid_[st.street]++;
  stride_[st.street] += int64_t(A.size()) * n[p];
  nodes.push_back(st); nodes[id].acts = A;
  if (nodes.size() > 400000) throw std::runtime_error("Baum zu gross");

  for (size_t i = 0; i < A.size(); i++) {
    PfNode c = st; int lp = -1;
    if (onLine) {
      char t = cfg.line[linePos].t;
      if ((t == A[i].t && t != 'b') || (t == 'b' && A[i].t == 'b' && std::fabs(A[i].to - lineTo) < 1e-6)) lp = linePos + 1;
    }
    int ch;
    if (A[i].t == 'f') { c.foldedMask |= 1 << p; ch = build(c, nx, nTo - 1, cur, lastRaise, raises, lp); }
    else {
      double d = A[i].to - st.streetContrib[p]; c.contrib[p] += d; c.streetContrib[p] = A[i].to;
      if (A[i].t == 'b') ch = build(c, nx, cfg.np - 1, A[i].to, A[i].to - cur, raises + 1, lp);
      else ch = build(c, nx, nTo - 1, cur, lastRaise, raises, lp);
    }
    nodes[id].acts[i].child = ch;
  }
  return id;
}

// ---------------------------------------------------------------- Endknoten

void PostflopSolver::mass(int p, int i, const float* r, float* out) const {
  float c[52] = {0}; double S = 0;
  const uint8_t *a = hc1[i].data(), *b = hc2[i].data();
  for (int h = 0; h < n[i]; h++) { float x = r[h]; S += x; c[a[h]] += x; c[b[h]] += x; }
  const uint8_t *x = hc1[p].data(), *y = hc2[p].data(); const int16_t* sm = same_[p][i].data(); float s = float(S);
  for (int h = 0; h < n[p]; h++) {
    float v = s - c[x[h]] - c[y[h]]; if (sm[h] >= 0) v += r[sm[h]];
    out[h] = v > 0 ? v : 0;
  }
}

void PostflopSolver::foldCfv(const PfNode& nd, int p, const float* const* reach, float* out) const {
  double tot = cfg.pot, mxo = 0; int w = 0;
  for (int i = 0; i < cfg.np; i++) { tot += nd.contrib[i]; if (!(nd.foldedMask >> i & 1)) w = i; }
  for (int i = 0; i < cfg.np; i++) if (i != w) mxo = std::max(mxo, nd.contrib[i]);
  double unc = std::max(0.0, nd.contrib[w] - mxo);
  double pay = p == w ? tot - cfg.rake.of(tot - unc) - nd.contrib[p] : -nd.contrib[p];
  Mark mk; float* m = AR.get(n[p]);
  for (int h = 0; h < n[p]; h++) out[h] = float(pay);
  for (int i = 0; i < cfg.np; i++) if (i != p) { mass(p, i, reach[i], m); for (int h = 0; h < n[p]; h++) out[h] *= m[h]; }
}

void PostflopSolver::showCfv(const PfNode& nd, int bidx, int p, const float* const* reach, float* out) const {
  const ShowIdx& sh = show_[bidx]; const int N = n[p];
  std::fill(out, out + N, 0.f);
  const uint16_t *ip = sh.idx[p].data(), *sp = sh.str[p].data(); const int cp = int(sh.idx[p].size());
  const uint8_t *x = hc1[p].data(), *y = hc2[p].data();
  // je Gegner: Masse schwaecher (L) und gleich stark (T)
  auto sweep = [&](int i, float* L, float* T, float* M) {
    const uint16_t *iq = sh.idx[i].data(), *sq = sh.str[i].data(); const int cq = int(sh.idx[i].size());
    const uint8_t *a = hc1[i].data(), *b = hc2[i].data(); const float* r = reach[i]; const int16_t* sm = same_[p][i].data();
    float cl[52] = {0}, ce[52] = {0}; double sl = 0, se = 0; int j = 0, k = 0;
    for (int g = 0; g < cp; g++) {
      const int h = ip[g]; const int s = sp[g];
      while (j < cq && sq[j] < s) { int q = iq[j++]; float v = r[q]; sl += v; cl[a[q]] += v; cl[b[q]] += v; }
      while (k < cq && sq[k] <= s) { int q = iq[k++]; float v = r[q]; se += v; ce[a[q]] += v; ce[b[q]] += v; }
      float l = float(sl) - cl[x[h]] - cl[y[h]];
      float e = float(se) - ce[x[h]] - ce[y[h]]; if (sm[h] >= 0) e += r[sm[h]];
      L[g] = l > 0 ? l : 0; T[g] = e - l > 0 ? e - l : 0;
    }
    while (k < cq) { int q = iq[k++]; float v = r[q]; se += v; ce[a[q]] += v; ce[b[q]] += v; }
    for (int g = 0; g < cp; g++) {
      const int h = ip[g]; float v = float(se) - ce[x[h]] - ce[y[h]]; if (sm[h] >= 0) v += r[sm[h]];
      M[g] = v > 0 ? v : 0;
    }
  };
  const double P0 = nd.eq ? 1.0 : cfg.pot;
  if (cfg.np == 2) {
    const int q = 1 - p; Mark mk; float *L = AR.get(cp), *T = AR.get(cp), *M = AR.get(cp);
    sweep(q, L, T, M);
    double m = std::min(nd.contrib[0], nd.contrib[1]);
    double pot = P0 + 2 * m, net = nd.eq ? 1.0 : pot - cfg.rake.of(pot);
    float W = float(net - m), Ti = float(net / 2 - m), Lo = float(-m);
    for (int g = 0; g < cp; g++) out[ip[g]] = Lo * M[g] + (W - Lo) * L[g] + (Ti - Lo) * T[g];
    return;
  }
  Mark mk; float *L[MAXP], *T[MAXP], *M[MAXP];
  for (int i = 0; i < cfg.np; i++) if (i != p) { L[i] = AR.get(cp); T[i] = AR.get(cp); M[i] = AR.get(cp); sweep(i, L[i], T[i], M[i]); }
  float* all = AR.get(cp); std::fill(all, all + cp, 1.f);
  for (int i = 0; i < cfg.np; i++) if (i != p) for (int g = 0; g < cp; g++) all[g] *= M[i][g];
  if (nd.foldedMask >> p & 1) { for (int g = 0; g < cp; g++) out[ip[g]] = float(-nd.contrib[p]) * all[g]; return; }
  // Haupt- und Nebenpots
  std::vector<double> lev;
  for (int i = 0; i < cfg.np; i++) if (!(nd.foldedMask >> i & 1)) lev.push_back(nd.contrib[i]);
  std::sort(lev.begin(), lev.end());
  lev.erase(std::unique(lev.begin(), lev.end(), [](double a, double b) { return b - a < 1e-9; }), lev.end());
  struct Lay { double amt; int elig; }; std::vector<Lay> lays; double prev = 0, raked = 0;
  const bool side = !nd.eq && !cfg.pots.empty();
  if (side) for (auto& q : cfg.pots) { int e = q.second & ~nd.foldedMask; lays.push_back({q.first, e}); if (__builtin_popcount(e) > 1) raked += q.first; }
  for (size_t l = 0; l < lev.size(); l++) {
    double a = l == 0 && !side ? P0 : 0; int e = 0;
    double top = l + 1 == lev.size() ? 1e18 : lev[l];
    for (int i = 0; i < cfg.np; i++) {
      double hi = (nd.foldedMask >> i & 1) ? std::min(nd.contrib[i], top) : std::min(nd.contrib[i], lev[l]);
      a += std::max(0.0, hi - prev);
      if (!(nd.foldedMask >> i & 1) && nd.contrib[i] >= lev[l] - 1e-9) e |= 1 << i;
    }
    lays.push_back({a, e}); if (__builtin_popcount(e) > 1) raked += a; prev = lev[l];
  }
  double keep = nd.eq || raked <= 0 ? 1.0 : 1.0 - cfg.rake.of(raked) / raked;
  for (int g = 0; g < cp; g++) {
    double v = -nd.contrib[p] * all[g];
    for (auto& ly : lays) {
      if (!(ly.elig >> p & 1) || ly.amt <= 0) continue;
      double rest = 1; int op[MAXP], k = 0;
      for (int i = 0; i < cfg.np; i++) if (i != p) { if (ly.elig >> i & 1) op[k++] = i; else rest *= M[i][g]; }
      if (k == 0) { v += ly.amt * rest; continue; }
      double share = 0;
      for (int s = 0; s < (1 << k); s++) {
        double q = 1; for (int t = 0; t < k; t++) q *= (s >> t & 1) ? T[op[t]][g] : L[op[t]][g];
        share += q / (1 + __builtin_popcount(s));
      }
      v += ly.amt * keep * share * rest;
    }
    out[ip[g]] = float(v);
  }
}

// ---------------------------------------------------------------- CFR

void PostflopSolver::curStrat(const PfNode& nd, int bidx, float* sig) const {
  const int N = n[nd.player], A = nd.nact; const int16_t* r = &reg_[nd.street][bidx * stride_[nd.street] + nd.off];
  Mark mk; float* s = AR.get(N); std::fill(s, s + N, 0.f);
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) { float v = r[a * N + h] > 0 ? float(r[a * N + h]) : 0.f; sig[a * N + h] = v; s[h] += v; }
  const float u = 1.f / A;
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) sig[a * N + h] = s[h] > 0 ? sig[a * N + h] / (s[h] > 0 ? s[h] : 1.f) : u;
}
void PostflopSolver::avgStrat(const PfNode& nd, int bidx, float* sig) const {
  const int N = n[nd.player], A = nd.nact; const uint16_t* r = &str_[nd.street][bidx * stride_[nd.street] + nd.off];
  Mark mk; float* s = AR.get(N); std::fill(s, s + N, 0.f);
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) { float v = float(r[a * N + h]); sig[a * N + h] = v; s[h] += v; }
  const float u = 1.f / A;
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) sig[a * N + h] = s[h] > 0 ? sig[a * N + h] / (s[h] > 0 ? s[h] : 1.f) : u;
}

void PostflopSolver::go(int id, int bidx, int p, const float* const* reach, const float* own, float* out, Mode m) {
  const PfNode& nd = nodes[id]; const int N = n[p];
  if (nd.kind == PfNode::FOLD) { foldCfv(nd, p, reach, out); return; }
  if (nd.kind == PfNode::SHOW) { showCfv(nd, bidx, p, reach, out); return; }
  Mark mk;
  if (nd.kind == PfNode::CHANCE) {
    const auto& ds = deals_[nd.street][bidx]; const int D = int(ds.size());
    float* res = AR.get(size_t(D) * N);
    auto one = [&, res](int d) {
      Mark mk2; const Deal& q = ds[d]; const float* nr[MAXP] = {0}; bool dead = false;
      for (int i = 0; i < cfg.np; i++) {
        const float* src = i == p ? own : reach[i]; if (!src) continue;
        float* t = AR.get(n[i]); const uint8_t* hc = hasCard_[i][q.card].data(); float mx = 0;
        for (int h = 0; h < n[i]; h++) { t[h] = hc[h] ? 0.f : src[h]; mx = std::max(mx, t[h]); }
        nr[i] = t; if (i != p && mx <= 0) dead = true;
      }
      if (dead) { std::fill(res + size_t(d) * N, res + size_t(d + 1) * N, 0.f); return; }
      go(nd.acts[0].child, q.child, p, nr, nr[p], res + size_t(d) * N, m);
      const uint8_t* hc = hasCard_[p][q.card].data();
      for (int h = 0; h < N; h++) if (hc[h]) res[size_t(d) * N + h] = 0;
    };
    if (nd.street == s0 && omp_in_parallel()) {
      for (int d = 0; d < D; d++) {
#pragma omp task firstprivate(d) shared(one)
        one(d);
      }
#pragma omp taskwait
    } else for (int d = 0; d < D; d++) one(d);
    std::fill(out, out + N, 0.f);
    for (int d = 0; d < D; d++) {
      const float* v = res + size_t(d) * N;
      for (int h = 0; h < N; h++) out[h] += v[h];
      for (int s : ds[d].swaps) { const int* pm = perm_[p][s].data(); for (int h = 0; h < N; h++) out[h] += v[pm[h]]; }
    }
    double c = 52 - 3 - nd.street, rest = c - 2;   // Karten im Stapel aus Sicht einer Hand
    float f = float(1.0 / (rest * std::pow(1 - 2.0 / rest, cfg.np - 1)));
    for (int h = 0; h < N; h++) out[h] *= f;
    return;
  }
  const int A = nd.nact, q = nd.player, Q = n[q];
  float* sig = AR.get(size_t(A) * Q);
  if (m == TRAIN) curStrat(nd, bidx, sig); else avgStrat(nd, bidx, sig);
  if (q != p) {
    float* v = AR.get(N); float* rq = AR.get(Q); const float* nr[MAXP];
    for (int i = 0; i < cfg.np; i++) nr[i] = reach[i];
    nr[q] = rq; std::fill(out, out + N, 0.f);
    const bool mix = m == TRAIN && nd.street == s0 && cfg.eps > 0; const float e = float(cfg.eps), eu = float(cfg.eps / A);
    for (int a = 0; a < A; a++) {
      const float* sg = sig + size_t(a) * Q; const float* r = reach[q]; float mx = 0;
      if (mix) for (int h = 0; h < Q; h++) { rq[h] = r[h] * (sg[h] * (1 - e) + eu); mx = std::max(mx, rq[h]); }
      else for (int h = 0; h < Q; h++) { rq[h] = r[h] * sg[h]; mx = std::max(mx, rq[h]); }
      if (mx <= 0) continue;
      go(nd.acts[a].child, bidx, p, nr, own, v, m);
      for (int h = 0; h < N; h++) out[h] += v[h];
    }
    return;
  }
  float* cv = AR.get(size_t(A) * N); float* no = AR.get(N);
  for (int a = 0; a < A; a++) {
    const float* sg = sig + size_t(a) * N;
    // kleine Mindestwahrscheinlichkeit, damit auch nie gespielte Linien eine brauchbare Strategie bekommen
    if (m == TRAIN) {
      const float e = nd.street == s0 ? float(cfg.eps) : 0.f, eu = e / A;
      for (int h = 0; h < N; h++) no[h] = own[h] * (sg[h] * (1 - e) + eu);
    }
    go(nd.acts[a].child, bidx, p, reach, m == TRAIN ? no : own, cv + size_t(a) * N, m);
  }
  if (m == BR) {
    for (int h = 0; h < N; h++) out[h] = cv[h];
    for (int a = 1; a < A; a++) for (int h = 0; h < N; h++) out[h] = std::max(out[h], cv[size_t(a) * N + h]);
    return;
  }
  std::fill(out, out + N, 0.f);
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) out[h] += sig[size_t(a) * N + h] * cv[size_t(a) * N + h];
  if (m != TRAIN) return;
  const int64_t base = bidx * stride_[nd.street] + nd.off, sc = int64_t(bidx) * nid_[nd.street] + nd.id;
  int16_t* R = &reg_[nd.street][base]; uint16_t* S = &str_[nd.street][base];
  float &sr = scR_[nd.street][sc], &ss = scS_[nd.street][sc];
  const size_t K = size_t(A) * N; const float cp = float(cPos_) * sr, cn = float(cNeg_) * sr; float mx = 0;
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) {
    size_t k = size_t(a) * N + h; float o = R[k]; float v = (o > 0 ? o * cp : o * cn) + cv[k] - out[h];
    cv[k] = v; mx = std::max(mx, std::fabs(v));
  }
  sr = mx / 32767.f; { const float inv = mx > 0 ? 32767.f / mx : 0.f; for (size_t k = 0; k < K; k++) R[k] = int16_t(std::lrintf(cv[k] * inv)); }
  const float cs = float(cStr_) * ss; mx = 0;
  for (int a = 0; a < A; a++) for (int h = 0; h < N; h++) { size_t k = size_t(a) * N + h; float v = S[k] * cs + own[h] * sig[k]; sig[k] = v; mx = std::max(mx, v); }
  ss = mx / 65535.f; { const float inv = mx > 0 ? 65535.f / mx : 0.f; for (size_t k = 0; k < K; k++) S[k] = uint16_t(int(sig[k] * inv + 0.5f)); }
}

void PostflopSolver::run(int iterations) {
#pragma omp parallel
#pragma omp single
  for (int k = 0; k < iterations; k++) {
    double t = iter; double a = std::pow(t, 1.5);
    cPos_ = a / (a + 1); cNeg_ = 0.5;
    double pw = 1; while (pw * 4 <= t) pw *= 4;
    double g = std::max(0.0, t - pw); cStr_ = t < 1 ? 0 : std::pow(g / (g + 1), 3);
    for (int p = 0; p < cfg.np; p++) {
      Mark mk; const float* r[MAXP]; for (int i = 0; i < cfg.np; i++) r[i] = w0[i].data();
      float* own = AR.get(n[p]); std::fill(own, own + n[p], 1.f); float* out = AR.get(n[p]);
      go(0, 0, p, r, own, out, TRAIN);
    }
    iter++;
  }
}

double PostflopSolver::exploitability(double* ev) {
  double sum = 0;
#pragma omp parallel
#pragma omp single
  for (int p = 0; p < cfg.np; p++) {
    Mark mk; const float* r[MAXP]; for (int i = 0; i < cfg.np; i++) r[i] = w0[i].data();
    std::vector<float> own(n[p], 1.f), o1(n[p]), o2(n[p]), ms(n[p], 1.f), t(n[p]);
    go(0, 0, p, r, own.data(), o1.data(), EVAL); go(0, 0, p, r, own.data(), o2.data(), BR);
    for (int i = 0; i < cfg.np; i++) if (i != p) { mass(p, i, w0[i].data(), t.data()); for (int h = 0; h < n[p]; h++) ms[h] *= t[h]; }
    double a = 0, b = 0, c = 0;
    for (int h = 0; h < n[p]; h++) { a += double(w0[p][h]) * o1[h]; b += double(w0[p][h]) * o2[h]; c += double(w0[p][h]) * ms[h]; }
    if (c > 0) { ev[p] = a / c; sum += (b - a) / c; } else ev[p] = 0;
  }
  return sum / cfg.np / cfg.pot * 100;
}

// ---------------------------------------------------------------- Abfrage

// Mischt zur Strategie einen Anteil kappa*exp(-Verlust/tau): Aktionen, die der Solver nie spielt,
// kommen dann am ehesten von den Haenden, bei denen sie am wenigsten kosten.
void PostflopSolver::quantal(const PfNode& nd, int b, const std::vector<std::vector<float>>& rc, std::vector<float>& sig, double kappa, double tau) {
  const int p = nd.player, N = n[p], A = nd.nact; const float* r[MAXP]; for (int i = 0; i < cfg.np; i++) r[i] = rc[i].data();
  std::vector<float> ms(N, 1.f), t(N), own(N, 1.f), v(size_t(A) * N);
  for (int i = 0; i < cfg.np; i++) if (i != p) { mass(p, i, r[i], t.data()); for (int h = 0; h < N; h++) ms[h] *= t[h]; }
  for (int a = 0; a < A; a++) {
#pragma omp parallel
#pragma omp single
    go(nd.acts[a].child, b, p, r, own.data(), v.data() + size_t(a) * N, BR);
  }
  for (int h = 0; h < N; h++) {
    if (ms[h] <= 0) continue;
    float best = v[h]; for (int a = 1; a < A; a++) best = std::max(best, v[size_t(a) * N + h]);
    float s = 0; for (int a = 0; a < A; a++) { float& x = sig[size_t(a) * N + h]; x += float(kappa * std::exp(-(best - v[size_t(a) * N + h]) / ms[h] / tau)); s += x; }
    for (int a = 0; a < A; a++) sig[size_t(a) * N + h] /= s;
  }
}

PostflopSolver::NodeInfo PostflopSolver::query(const std::vector<int>& path, bool withEv, bool brOwn, std::vector<double> kappa, double tau, bool withValue) {
  NodeInfo R; int id = 0, b = 0; int phi[4] = {0, 1, 2, 3};   // echte Farbe -> gespeicherte Farbe
  std::vector<std::vector<float>> rc(cfg.np); for (int i = 0; i < cfg.np; i++) rc[i] = w0[i];
  R.board = cfg.board; std::vector<float> sig;
  for (int step : path) {
    const PfNode& nd = nodes[id];
    if (nd.kind == PfNode::CHANCE) {
      if (step >= 0) throw std::runtime_error("Pfad: Karte erwartet");
      int real = -step - 1; if (real > 51) throw std::runtime_error("Pfad: Karte ungueltig");
      for (int x : R.board) if (x == real) throw std::runtime_error("Pfad: Karte liegt schon");
      R.board.push_back(real);
      int c = real - suitOf(real) + phi[suitOf(real)]; bool ok = false;
      for (auto& d : deals_[nd.street][b]) {
        int sw = -1;
        if (d.card != c) { for (int s : d.swaps) if (d.card - suitOf(d.card) + (s & 3) == c) sw = s; if (sw < 0) continue; }
        if (sw >= 0) {
          int x = sw >> 2, y = sw & 3;
          for (int& f : phi) f = f == x ? y : f == y ? x : f;
          for (int i = 0; i < cfg.np; i++) { auto old = rc[i]; for (int h = 0; h < n[i]; h++) rc[i][h] = old[perm_[i][sw][h]]; }
        }
        for (int i = 0; i < cfg.np; i++) for (int h = 0; h < n[i]; h++) if (hasCard_[i][d.card][h]) rc[i][h] = 0;
        b = d.child; ok = true; break;
      }
      if (!ok) throw std::runtime_error("Pfad: Karte nicht gefunden");
      id = nd.acts[0].child;
    } else if (nd.kind == PfNode::ACT) {
      if (step < 0 || step >= nd.nact) throw std::runtime_error("Pfad: Aktion ungueltig");
      const int q = nd.player; sig.resize(size_t(nd.nact) * n[q]); avgStrat(nd, b, sig.data());
      if (q < int(kappa.size()) && kappa[q] > 0) quantal(nd, b, rc, sig, kappa[q], tau);
      for (int h = 0; h < n[q]; h++) rc[q][h] *= sig[size_t(step) * n[q] + h];
      id = nd.acts[step].child;
    } else throw std::runtime_error("Pfad: Hand ist zu Ende");
  }
  const PfNode nd = nodes[id]; R.node = id; R.bidx = b; R.player = nd.kind == PfNode::ACT ? nd.player : -1;
  const float* r[MAXP]; for (int i = 0; i < cfg.np; i++) r[i] = rc[i].data();
  // Equity ohne weitere Einsaetze
  size_t keep = nodes.size(); int top = -1;
  for (int s = 2; s >= int(nd.street); s--) {
    PfNode e; e.eq = true; e.street = s; e.foldedMask = nd.foldedMask;
    e.kind = s == 2 ? PfNode::SHOW : PfNode::CHANCE; if (s < 2) e.acts.push_back({'*', 0, top});
    top = int(nodes.size()); nodes.push_back(e);
  }
  std::vector<std::vector<float>> ms(cfg.np); R.equity.resize(cfg.np);
  if (nd.kind != PfNode::FOLD) for (int p = 0; p < cfg.np; p++) {
    ms[p].assign(n[p], 1.f); std::vector<float> t(n[p]), own(n[p], 1.f); R.equity[p].assign(n[p], 0.f);
    for (int i = 0; i < cfg.np; i++) if (i != p) { mass(p, i, r[i], t.data()); for (int h = 0; h < n[p]; h++) ms[p][h] *= t[h]; }
    if (nd.foldedMask >> p & 1) continue;
#pragma omp parallel
#pragma omp single
    go(top, b, p, r, own.data(), R.equity[p].data(), EVAL);
    for (int h = 0; h < n[p]; h++) R.equity[p][h] = ms[p][h] > 0 ? R.equity[p][h] / ms[p][h] : 0;
  }
  nodes.resize(keep);
  if (withValue && nd.kind != PfNode::FOLD) for (int p = 0; p < cfg.np; p++) {
    std::vector<float> v(n[p]), own(n[p], 1.f);
#pragma omp parallel
#pragma omp single
    go(id, b, p, r, own.data(), v.data(), EVAL);
    for (int h = 0; h < n[p]; h++) v[h] = ms[p][h] > 0 ? float(v[h] / ms[p][h] + nd.contrib[p]) : 0.f;
    R.value.push_back(v);
  }
  if (nd.kind == PfNode::ACT) {
    const int p = nd.player, N = n[p]; std::vector<float> all(size_t(nd.nact) * N); avgStrat(nd, b, all.data());
    for (int a = 0; a < nd.nact; a++) R.strat.emplace_back(all.begin() + size_t(a) * N, all.begin() + size_t(a + 1) * N);
    if (withEv) for (int a = 0; a < nd.nact; a++) {
      std::vector<float> v(N), own(N, 1.f);
#pragma omp parallel
#pragma omp single
      go(nd.acts[a].child, b, p, r, own.data(), v.data(), brOwn ? BR : EVAL);
      for (int h = 0; h < N; h++) v[h] = ms[p][h] > 0 ? float(v[h] / ms[p][h] + nd.contrib[p]) : 0.f;
      R.ev.push_back(v);
    }
  }
  // zurueck in echte Farben
  if (phi[0] != 0 || phi[1] != 1 || phi[2] != 2 || phi[3] != 3) {
    for (int p = 0; p < cfg.np; p++) {
      std::vector<int> pos(NCOMBO, -1), mp(n[p]); for (int h = 0; h < n[p]; h++) pos[hcombo[p][h]] = h;
      auto f = [&](int c) { return c - suitOf(c) + phi[suitOf(c)]; };
      for (int h = 0; h < n[p]; h++) mp[h] = pos[comboIndex(f(hc1[p][h]), f(hc2[p][h]))];
      auto re = [&](std::vector<float>& v) { if (v.empty()) return; auto o = v; for (int h = 0; h < n[p]; h++) v[h] = o[mp[h]]; };
      re(rc[p]); re(R.equity[p]); if (!R.value.empty()) re(R.value[p]);
      if (p == R.player) { for (auto& v : R.strat) re(v); for (auto& v : R.ev) re(v); }
    }
  }
  R.reach = rc;
  return R;
}
