// Pruefungen der Engine gegen bekannte Loesungen. Aufruf: make test
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <random>
#include "postflop.h"
using std::vector;
static int fails = 0;
static void check(const char* n, bool ok, const char* f = "", double a = 0, double b = 0) {
  printf("%s  %-52s ", ok ? "ok  " : "FAIL", n); printf(f, a, b); printf("\n"); if (!ok) fails++;
}
static void add(vector<float>& r, const char* a, const char* b, float w = 1) {  // z.B. "K","K" oder "Js","Ts" oder suited 's'
  std::string x(a), y(b);
  for (int i = 0; i < 4; i++) for (int j = 0; j < 4; j++) {
    int c = x.size() == 2 ? parseCard(x) : parseCard(x + SUITS[i]), d = y.size() == 2 ? parseCard(y) : parseCard(y + SUITS[j]);
    if (c != d) r[comboIndex(c, d)] = w;
  }
}
static vector<int> board(const std::string& s) { vector<int> b; for (size_t i = 0; i < s.size(); i += 2) b.push_back(parseCard(s.substr(i, 2))); return b; }
static vector<float> topRange(double frac) {  // einfache Reihenfolge nach Chen-aehnlicher Wertung
  vector<std::pair<double, int>> v; const auto& T = combos();
  for (int i = 0; i < NCOMBO; i++) {
    int a = rankOf(T.a[i]), b = rankOf(T.b[i]); if (a < b) std::swap(a, b);
    double s = a * 1.0 + b * 0.6 + (a == b ? 12 : 0) + (suitOf(T.a[i]) == suitOf(T.b[i]) ? 2.5 : 0) - std::max(0, std::min(4, a - b - 1)) * 0.8;
    v.push_back({-s, i});
  }
  std::sort(v.begin(), v.end()); vector<float> r(NCOMBO, 0); double cut = v[size_t(frac * (NCOMBO - 1))].first;
  for (auto& x : v) if (x.first <= cut) r[x.second] = 1; return r;
}
int main() {
  { long cnt[9] = {0}; int c[5];
    for (c[0] = 0; c[0] < 52; c[0]++) for (c[1] = c[0] + 1; c[1] < 52; c[1]++) for (c[2] = c[1] + 1; c[2] < 52; c[2]++)
      for (c[3] = c[2] + 1; c[3] < 52; c[3]++) for (c[4] = c[3] + 1; c[4] < 52; c[4]++) cnt[eval7(c, 5) >> 26]++;
    long want[9] = {1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40}; bool ok = true;
    for (int i = 0; i < 9; i++) ok &= cnt[i] == want[i];
    check("Handbewertung: alle 2.598.960 Fuenferkombinationen", ok);
    // 7 Karten = bestes Fuenferblatt
    std::mt19937 rng(7); bool ok7 = true;
    for (int t = 0; t < 20000; t++) { int d[7]; for (int i = 0; i < 7; i++) { bool dup; do { d[i] = int(rng() % 52); dup = false; for (int j = 0; j < i; j++) dup |= d[j] == d[i]; } while (dup); }
      uint32_t best = 0; for (int i = 0; i < 7; i++) for (int j = i + 1; j < 7; j++) { int e[5], k = 0; for (int q = 0; q < 7; q++) if (q != i && q != j) e[k++] = d[q]; best = std::max(best, eval7(e, 5)); }
      ok7 &= best == eval7(d, 7); }
    check("Handbewertung: 7 Karten gleich bestes Fuenferblatt", ok7);
  }
  for (double s : {0.5, 1.0, 2.0}) {
    PfConfig c; c.board = board("KsQs7d4c2h"); c.range.assign(2, vector<float>(NCOMBO, 0)); c.eps = 0;
    add(c.range[0], "K", "K"); add(c.range[0], "J", "9"); add(c.range[1], "A", "A");
    c.stack = {s * 10, s * 10}; c.pot = 10; c.sizes[2][0].bet = {s};
    PostflopSolver S; S.init(c); S.run(2000); double ev[4]; double e = S.exploitability(ev);
    auto q = S.query({}, false, false); double vb = 0, bl = 0;
    for (int h = 0; h < S.n[0]; h++) { double b = q.strat[1][h]; if (rankOf(S.hc1[0][h]) == 11 && rankOf(S.hc2[0][h]) == 11) vb += b; else bl += b; }
    auto q2 = S.query({1}, false, false); double call = 0; for (int h = 0; h < S.n[1]; h++) call += q2.strat[1][h] / S.n[1];
    // Theorie: Bluffs/Value = s/(1+s), Callfrequenz 1/(1+s), EV = Anteil Nuts * (Pot + Call*Einsatz)
    double evT = 3.0 / 19 * (10 + 10 * s / (1 + s));
    char nm[80]; snprintf(nm, 80, "Polarer River, Einsatz %.0f%%: Bluffanteil", s * 100); check(nm, std::fabs(bl / vb - s / (1 + s)) < 0.02, "%.4f soll %.4f", bl / vb, s / (1 + s));
    snprintf(nm, 80, "Polarer River, Einsatz %.0f%%: Callfrequenz", s * 100); check(nm, std::fabs(call - 1 / (1 + s)) < 0.02, "%.4f soll %.4f", call, 1 / (1 + s));
    snprintf(nm, 80, "Polarer River, Einsatz %.0f%%: EV", s * 100); check(nm, std::fabs(ev[0] - evT) < 0.02 && e < 0.1, "%.4f soll %.4f", ev[0], evT);
  }
  auto sizes = [](PfConfig& c, vector<double> b, vector<double> r) { for (auto& a : c.sizes) for (auto& z : a) { z.bet = b; z.raise = r; z.maxRaises = 3; } };
  auto solve = [&](const char* nm, PfConfig& c, int it, double lim, double tolSum = 0.001) {
    PostflopSolver S; S.init(c); auto t0 = std::chrono::steady_clock::now(); double ev[4], e = 0;
    for (int k = 0; k < it; k += it / 4) { S.run(it / 4); e = S.exploitability(ev); printf("        it %4d  Ausbeutbarkeit %.3f%% vom Pot\n", S.iter, e); }
    double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    double sum = 0; for (int i = 0; i < c.np; i++) sum += ev[i];
    printf("        %s: Haende %d/%d, Knoten %zu, %.0f MB, %.1f s, EV %.3f %.3f\n", nm, S.n[0], S.n[1], S.nodes.size(), S.memMb(), sec, ev[0], ev[1]);
    check(nm, e < lim && std::fabs(sum - c.pot) < tolSum * c.pot, "Ausbeutbarkeit %.3f%%, EV-Summe %.3f", e, sum); return ev[0]; };
  { PfConfig c; c.board = board("KsQs7d4c2h"); c.range = {topRange(.4), topRange(.45)}; c.stack = {40, 40}; c.pot = 20; sizes(c, {.33, .75, 1.5}, {.6}); solve("River, breite Ranges", c, 400, 0.3); }
  { PfConfig c; c.board = board("KsQs7s4d"); c.range = {topRange(.4), topRange(.45)}; c.stack = {90, 90}; c.pot = 14; sizes(c, {.5, 1.0}, {.6}); double a = solve("Turn mit Farbsymmetrie", c, 160, 0.6); c.iso = false; double b = solve("Turn ohne Farbsymmetrie", c, 160, 0.6); check("Symmetrie veraendert das Ergebnis nicht", std::fabs(a - b) < 0.02, "%.4f / %.4f", a, b); }
  { PfConfig c; c.board = board("KsQs7d4c2h"); c.np = 3; c.range = {topRange(.3), topRange(.3), topRange(.3)}; c.stack = {40, 25, 60}; c.pot = 15; sizes(c, {.75}, {.6}); solve("River, drei Spieler, ueberlappende Ranges (Naeherung)", c, 400, 1.0, 0.03);
    // Ohne gemeinsame Karten der Gegner ist die Rechnung exakt
    c.range.assign(3, vector<float>(NCOMBO, 0)); add(c.range[0], "A", "K"); add(c.range[0], "A", "A"); add(c.range[1], "J", "T"); add(c.range[1], "J", "J"); add(c.range[2], "7", "7"); add(c.range[2], "6", "5"); add(c.range[2], "2", "2");
    solve("River, drei Spieler, getrennte Karten (exakt)", c, 400, 1.0, 0.001); }
  { // Equity gegen Abzaehlung
    PfConfig c; c.board = board("KsQs7d"); c.range.assign(2, vector<float>(NCOMBO, 0)); c.range[0][comboIndex(parseCard("As"), parseCard("Js"))] = 1; c.range[1][comboIndex(parseCard("Kd"), parseCard("Kh"))] = 1; c.stack = {10, 10}; c.pot = 5; sizes(c, {1}, {1});
    PostflopSolver S; S.init(c); auto q = S.query({}, false, false); double w = 0, t = 0; int A[7] = {parseCard("As"), parseCard("Js"), parseCard("Ks"), parseCard("Qs"), parseCard("7d")}, B[7] = {parseCard("Kd"), parseCard("Kh"), parseCard("Ks"), parseCard("Qs"), parseCard("7d")};
    uint64_t d = 0; for (int i = 0; i < 5; i++) d |= 1ull << A[i] | 1ull << B[i];
    for (int x = 0; x < 52; x++) for (int y = x + 1; y < 52; y++) if (!(d >> x & 1) && !(d >> y & 1)) { A[5] = B[5] = x; A[6] = B[6] = y; auto a = eval7(A), b = eval7(B); w += a > b ? 1 : a == b ? .5 : 0; t++; }
    check("Equity am Flop gegen vollstaendige Abzaehlung", std::fabs(q.equity[0][0] - w / t) < 1e-3 && std::fabs(q.equity[0][0] + q.equity[1][0] - 1) < 1e-3, "%.5f soll %.5f", q.equity[0][0], w / t); }
  { // Karte ausserhalb der Vertreter abfragen: gleiche Werte wie ohne Symmetrie
    PfConfig c; c.board = board("KsQs7s"); c.range = {topRange(.12), topRange(.12)}; c.stack = {20, 20}; c.pot = 14; sizes(c, {.75}, {.6});
    PostflopSolver A, B; A.init(c); A.run(60); c.iso = false; B.init(c); B.run(60); double worst = 0;
    for (const char* cd : {"4c", "4d", "4h", "Ts"}) for (const char* rv : {"9c", "9d", "9h"}) {
      vector<int> path{0, 0, -parseCard(cd) - 1, 0, 0, -parseCard(rv) - 1}; auto x = A.query(path, true, false), y = B.query(path, true, false);
      for (size_t a = 0; a < x.ev.size(); a++) for (int h = 0; h < A.n[0]; h++) worst = std::max(worst, (double)std::fabs(x.ev[a][h] * x.reach[0][h] - y.ev[a][h] * y.reach[0][h])); }
    // Rundung je nach Prozessor und Compiler: x86-64 0.01 bis 0.03, ARM 0.055. Pot 14 bb
    check("Abfrage gespiegelter Karten gleich voller Rechnung", worst < 0.1, "groesste EV-Abweichung %.4f bb", worst); }
  { // Neu loesen ab der Mitte der Strasse: mit den Ranges der Gesamtloesung kommen dieselben Werte heraus
    PfConfig c; c.board = board("KsQs7d4c2h"); c.range = {topRange(.4), topRange(.45)}; c.stack = {40, 40}; c.pot = 20; sizes(c, {.75}, {.6}); c.eps = 0;
    PostflopSolver A; A.init(c); A.run(3000); int bet = -1; for (size_t i = 0; i < A.nodes[0].acts.size(); i++) if (A.nodes[0].acts[i].t == 'b') bet = int(i);
    double to = A.nodes[0].acts[bet].to; auto q = A.query({bet}, true, false, {}, 1, true);
    PfConfig d = c; d.mid.on = true; d.mid.com[0] = to; d.mid.cur = d.mid.lastRaise = to; d.mid.raises = 1; d.mid.toAct = 1; d.mid.nTo = 1;
    for (int p = 0; p < 2; p++) { d.range[p].assign(NCOMBO, 0); for (int h = 0; h < A.n[p]; h++) d.range[p][A.hcombo[p][h]] = q.reach[p][h]; }
    PostflopSolver B; B.init(d); B.run(3000); auto r = B.query({}, true, false, {}, 1, true); double ev[4], e = B.exploitability(ev), a = 0, b = 0, w = 0;
    vector<double> va(NCOMBO, 0); for (int h = 0; h < A.n[1]; h++) va[A.hcombo[1][h]] = q.value[1][h];
    for (int h = 0; h < B.n[1]; h++) { double x = B.w0[1][h]; w += x; b += x * r.value[1][h]; a += x * va[B.hcombo[1][h]]; }
    check("Neu loesen ab der Mitte der Strasse", e < 0.1 && std::fabs(a - b) / w < 0.05 && B.nodes[0].acts[0].t == 'f', "EV %.4f statt %.4f", b / w, a / w); }
  if (getenv("FLOP")) {
    PfConfig c; c.board = board("Ks8s3d"); c.range = {topRange(.42), topRange(.45)}; c.stack = {97.5, 97.5}; c.pot = 5.5; c.memLimitMb = 1500;
    for (int p = 0; p < 2; p++) { c.sizes[0][p].bet = {.33, .75}; c.sizes[0][p].raise = {.6}; c.sizes[1][p].bet = {.75}; c.sizes[1][p].raise = {.6}; c.sizes[2][p].bet = {.75}; c.sizes[2][p].raise = {}; for (int s = 0; s < 3; s++) c.sizes[s][p].maxRaises = 2; }
    c.sizes[0][0].bet = {}; PostflopSolver S; S.init(c); printf("Flop: %d/%d Haende, %zu Knoten, %.0f MB\n", S.n[0], S.n[1], S.nodes.size(), S.memMb());
    if (S.memMb() < 1500) { auto t0 = std::chrono::steady_clock::now(); double ev[4]; for (int k : {20, 20, 20, 40, 40, 40}) { S.run(k); double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count(); double e = S.exploitability(ev); printf("  it %d  %.1f s  expl %.3f%%  ev %.3f %.3f\n", S.iter, sec, e, ev[0], ev[1]); } }
  }
  printf(fails ? "\n%d Pruefungen fehlgeschlagen\n" : "\nAlle Pruefungen bestanden\n", fails); return fails;
}
