// Befehlsschleife: eine JSON-Zeile rein, eine JSON-Zeile raus.
#include <chrono>
#include <functional>
#include <iostream>
#include <memory>
#include "json.h"
#include "postflop.h"
#include "preflop.h"
static std::unique_ptr<PostflopSolver> PS; static std::unique_ptr<PreflopSolver> PR;
static double now() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
static Rake rakeOf(const Json& j) { Rake r; r.pct = j.num("pct", 0); r.cap = j.num("cap", 0); r.feeAt = j.num("feeAt", 0); r.fee = j.num("fee", 0); return r; }
static std::vector<LineAct> lineOf(const Json& j) { std::vector<LineAct> v; for (auto& x : j.a) v.push_back({x["t"].s.at(0), x.num("to", 0), x.boolean("opp", false)}); return v; }
template <class V> static void arr(Out& o, const V& v) { o.open('['); for (auto x : v) o.num(x); o.close(']'); }
static void actions(Out& o, const std::vector<PfAction>& A) { o.key("actions"); o.open('['); for (auto& a : A) { o.open('{'); o.kv("t", std::string(1, a.t)); o.kv("to", a.to); o.close('}'); } o.close(']'); }

static void postNode(Out& o, const Json& q) {
  if (!PS) throw std::runtime_error("Kein Spot geloest"); std::vector<int> path; for (auto& x : q["path"].a) path.push_back(x.t == Json::STR ? -parseCard(x.s) - 1 : int(x.n));
  auto r = PS->query(path, q.boolean("ev", true), q.boolean("br", true), q.nums("kappa"), q.num("tau", 1), q.boolean("value", false)); const PfNode& n = PS->nodes[r.node];
  static const char* K[] = {"act", "chance", "fold", "show"}; o.kv("kind", K[n.kind]); o.kv("player", r.player); o.kv("street", n.street); o.key("board"); o.open('['); for (int c : r.board) o.str(cardStr(c)); o.close(']');
  double pot = PS->cfg.pot; for (int i = 0; i < PS->cfg.np; i++) pot += n.contrib[i]; o.kv("pot", pot); o.key("contrib"); arr(o, std::vector<double>(n.contrib, n.contrib + PS->cfg.np)); o.key("streetContrib"); arr(o, std::vector<double>(n.streetContrib, n.streetContrib + PS->cfg.np)); o.kv("folded", n.foldedMask);
  if (n.kind == PfNode::ACT) actions(o, n.acts);
  bool eqs = q.boolean("equity", true);
  o.key("players"); o.open('['); for (int p = 0; p < PS->cfg.np; p++) { o.open('{'); o.key("combos"); arr(o, PS->hcombo[p]); o.key("reach"); arr(o, r.reach[p]); if (eqs) { o.key("equity"); arr(o, r.equity[p]); } if (!r.value.empty()) { o.key("value"); arr(o, r.value[p]); } o.close('}'); } o.close(']');
  if (r.player >= 0) { o.key("strat"); o.open('['); for (auto& v : r.strat) arr(o, v); o.close(']'); o.key("ev"); o.open('['); for (auto& v : r.ev) arr(o, v); o.close(']'); }
}
static void postSolve(Out& o, const Json& j) {
  PfConfig c; for (auto& x : j["board"].a) c.board.push_back(parseCard(x.s)); c.np = int(j["players"].a.size()); if (c.np < 2 || c.np > MAXP) throw std::runtime_error("2 bis 4 Spieler");
  for (auto& p : j["players"].a) { std::vector<float> r; for (auto& x : p["range"].a) r.push_back(float(x.n)); if (r.size() != NCOMBO) throw std::runtime_error("Range braucht 1326 Werte"); c.range.push_back(r); c.stack.push_back(p.num("stack", 100)); }
  c.pot = j.num("pot", 1); if (c.pot <= 0) throw std::runtime_error("Pot muss groesser 0 sein"); const Json& z = j["sizes"];
  double ps = 0; for (auto& x : j["pots"].a) { int e = 0; for (double i : x.nums("in")) e |= 1 << int(i); c.pots.push_back({x.num("amt", 0), e}); ps += c.pots.back().first; }
  if (!c.pots.empty() && std::abs(ps - c.pot) > .01) throw std::runtime_error("Nebenpots passen nicht zum Pot");
  for (int s = 0; s < 3; s++) for (int p = 0; p < c.np; p++) { const Json& q = z.a.at(s).a.at(p); auto& t = c.sizes[s][p]; t.bet = q.nums("bet"); t.raise = q.nums("raise"); t.maxRaises = q.integer("max", 2); t.allinSpr = q.num("allin", 0); }
  c.line = lineOf(j["line"]); c.rake = rakeOf(j["rake"]); c.lastStreet = j.integer("last", 2); c.memLimitMb = j.num("mem", 1200); c.eps = j.num("eps", 0.003); c.iso = j.boolean("iso", true);
  if (j.has("mid")) { const Json& m = j["mid"]; auto& t = c.mid; t.on = true; auto v = m.nums("com"); if (int(v.size()) != c.np) throw std::runtime_error("Startlage ungueltig"); for (int i = 0; i < c.np; i++) t.com[i] = v[i];
    for (double i : m.nums("folded")) t.folded |= 1 << int(i); t.toAct = m.integer("toAct", 0); t.nTo = m.integer("nTo", 1); t.raises = m.integer("raises", 0); t.cur = m.num("cur", 0); t.lastRaise = m.num("lastRaise", 0); }
  PS.reset(); PS = std::make_unique<PostflopSolver>(); double t0 = now(); PS->init(c); o.kv("mem", PS->memMb()); o.kv("nodes", double(PS->nodes.size()));
  if (PS->memMb() > c.memLimitMb || j.boolean("dry", false)) { bool big = PS->memMb() > c.memLimitMb; PS.reset(); if (big) o.kv("toobig", 1); return; }
  int it = j.integer("iterations", 100), chk = j.integer("check", 40); double tgt = j.num("target", 0.4), lim = j.num("seconds", 1e9), ex = 100; double ev[MAXP] = {0};
  for (int k = 0; k < it;) { int s = std::min(chk, it - k); PS->run(s); k += s; ex = PS->exploitability(ev); if (j.boolean("progress", false)) { printf("{\"progress\":%d,\"of\":%d,\"expl\":%.4f}\n", k, it, ex); fflush(stdout); } if (ex <= tgt || now() - t0 > lim) break; }
  o.kv("iterations", PS->iter); o.kv("exploitability", ex); o.kv("seconds", now() - t0); o.key("evs"); arr(o, std::vector<double>(ev, ev + c.np)); if (j.has("node")) postNode(o, j["node"]);
}
static void preNode(Out& o, const Json& q) {
  if (!PR) throw std::runtime_error("Kein Preflop-Spot geloest"); std::vector<int> path; for (auto& x : q["path"].a) path.push_back(int(x.n)); auto r = PR->query(path, q.num("kappa", 0), q.num("tau", .15)); int id = 0; for (int s : path) id = PR->nodes[id].acts[s].child;
  const PreNode& n = PR->nodes[id]; static const char* K[] = {"act", "fold", "show"}; o.kv("kind", K[n.kind]); o.kv("player", r.player); o.kv("raises", n.raises); o.kv("folded", n.folded); o.key("contrib"); arr(o, std::vector<double>(n.contrib, n.contrib + PR->cfg.n));
  if (n.kind == PreNode::ACT) actions(o, n.acts); o.key("reach"); o.open('['); for (auto& v : r.reach) arr(o, v); o.close(']'); if (r.player >= 0) { o.key("strat"); o.open('['); for (auto& v : r.strat) arr(o, v); o.close(']'); o.key("ev"); o.open('['); for (auto& v : r.ev) arr(o, v); o.close(']'); }
}
static void preSolve(Out& o, const Json& j) {
  PreCfg c; auto& P = j["players"].a; c.n = int(P.size()); if (c.n < 2 || c.n > MAXN) throw std::runtime_error("2 bis 10 Spieler");
  for (int i = 0; i < c.n; i++) { c.stack[i] = P[i].num("stack", 100); c.contrib[i] = P[i].num("contrib", 0); c.folded[i] = P[i].boolean("folded", false); c.vol[i] = P[i].boolean("vol", false); c.postRank[i] = P[i].integer("post", i); if (P[i].has("range")) for (auto& x : P[i]["range"].a) c.range[i].push_back(float(x.n)); else c.range[i].assign(NC, 1.f); }
  c.dead = j.num("dead", 0); c.cur = j.num("cur", 1); c.lastRaise = j.num("lastRaise", 1); c.toAct = j.integer("toAct", 0); c.nTo = j.integer("nTo", c.n); c.raises = j.integer("raises", 0); c.aggr = j.integer("aggr", -1);
  c.open = j.num("open", 2.5); c.openSb = j.num("openSb", 3); c.ip3 = j.num("ip3", 3); c.oop3 = j.num("oop3", 4); c.ip4 = j.num("ip4", 2.3); c.oop4 = j.num("oop4", 2.5); c.sbLimp = j.boolean("sbLimp", true); c.limpAll = j.boolean("limpAll", false); c.maxFlop = j.integer("maxFlop", 4);
  c.line = lineOf(j["line"]); c.rake = rakeOf(j["rake"]); c.rakePreflopFrom = j.num("rakePreflopFrom", 1e9); c.eps = j.num("eps", .002);
  PR.reset(); PR = std::make_unique<PreflopSolver>(); double t0 = now(); PR->init(c); o.kv("nodes", double(PR->nodes.size())); int it = j.integer("iterations", 300), chk = j.integer("check", 50); double tgt = j.num("target", .01), g = 0, lim = j.num("seconds", 1e9); double ev[MAXN];
  for (int k = 0; k < it;) { int s = std::min(chk, it - k); PR->run(s); k += s; g = PR->gain(ev); if (g <= tgt || now() - t0 > lim) break; }
  o.kv("iterations", PR->iter); o.kv("gain", g); o.kv("seconds", now() - t0); o.key("evs"); arr(o, std::vector<double>(ev, ev + c.n)); if (j.has("node")) preNode(o, j["node"]);
}
// Equity bekannter Haende: vollstaendig ab Flop, preflop per Zufallsboards
static void equity(Out& o, const Json& j) {
  std::vector<std::vector<int>> H; uint64_t dead = 0; auto rd = [&](const Json& a) { std::vector<int> v; for (auto& x : a.a) { int c = parseCard(x.s); if (c < 0 || (dead >> c & 1)) throw std::runtime_error("Karte ungueltig oder doppelt"); dead |= 1ull << c; v.push_back(c); } return v; };
  for (auto& h : j["hands"].a) H.push_back(rd(h)); auto B = rd(j["board"]); for (auto& c : j["dead"].a) { int k = parseCard(c.s); if (k >= 0) dead |= 1ull << k; }
  if (H.size() < 2 || B.size() > 5) throw std::runtime_error("equity: falsche Eingabe"); for (auto& h : H) if (h.size() != 2) throw std::runtime_error("equity: 2 Karten je Hand");
  std::vector<int> L; for (int c = 0; c < 52; c++) if (!(dead >> c & 1)) L.push_back(c); std::vector<double> w(H.size(), 0); double t = 0; int need = 5 - int(B.size()), full[7]; for (size_t i = 0; i < B.size(); i++) full[2 + i] = B[i];
  auto ev = [&]() { uint32_t best = 0; std::vector<uint32_t> s; for (auto& h : H) { full[0] = h[0]; full[1] = h[1]; s.push_back(eval7(full)); best = std::max(best, s.back()); } int k = 0; for (auto x : s) k += x == best; for (size_t i = 0; i < s.size(); i++) if (s[i] == best) w[i] += 1.0 / k; t++; };
  std::vector<int> ix; std::function<void(int, int)> rec = [&](int k, int from) { if (k == need) { ev(); return; } for (int i = from; i < int(L.size()); i++) { full[2 + B.size() + k] = L[i]; rec(k + 1, i + 1); } }; rec(0, 0);
  o.key("equity"); o.open('['); for (double x : w) o.num(x / t); o.close(']');
}
// Entscheidet, ob die Fassung mit AVX2 und FMA hier laeuft. Fragt den Prozessor und das Betriebssystem.
static bool cpuV3() {
#if defined(__x86_64__)
  __builtin_cpu_init();
  return __builtin_cpu_supports("avx2") && __builtin_cpu_supports("fma") && __builtin_cpu_supports("bmi") && __builtin_cpu_supports("bmi2");
#else
  return false;
#endif
}
int main(int argc, char** argv) {
  if (argc > 1 && std::string(argv[1]) == "--v3") { puts(cpuV3() ? "1" : "0"); return 0; }
  std::string dir = argc > 1 ? argv[1] : "."; preTables().load(dir); preTables().loadReal(dir + "/realization.txt"); std::string ln;
  while (std::getline(std::cin, ln)) {
    if (ln.empty()) continue; Out o; o.open('{');
    try { Json j = Json::parse(ln); std::string c = j.str("cmd", ""); if (j.has("id")) o.kv("id", j["id"].n);
      if (c == "post") postSolve(o, j); else if (c == "postnode") postNode(o, j); else if (c == "pre") preSolve(o, j); else if (c == "prenode") preNode(o, j); else if (c == "equity") equity(o, j);
      else if (c == "reload") preTables().loadReal(dir + "/realization.txt"); else if (c == "free") { PS.reset(); PR.reset(); } else if (c != "ping") throw std::runtime_error("Unbekannter Befehl"); o.kv("ok", 1); o.close('}'); }
    catch (const std::exception& e) { Out x; x.open('{'); x.kv("error", std::string(e.what())); x.close('}'); o = x; }
    puts(o.s.c_str()); fflush(stdout);
  }
}
