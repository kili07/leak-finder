// Preflop-Solver auf den 169 Starthandklassen, 2 bis 10 Spieler, beliebiger Startzustand.
// Flop-Endknoten: exakte Heads-up-Equity mal Realisierungsfaktor (aus Postflop-Loesungen kalibriert).
#pragma once
#include <string>
#include <vector>
#include "postflop.h"

constexpr int NC = 169, MAXN = 10;

struct PreTables {
  std::vector<float> w, we;                // [h*169+h'] Wahrscheinlichkeit, mal Equity
  float real[3][2][2][NC];                 // [Pottyp][in Position][Angreifer][Klasse]
  float combos[NC];
  float mw[4][NC];                         // Korrektur der Mehrwege-Formel je Gegnerzahl und Klasse
  void load(const std::string& dir);       // berechnet und speichert equity.bin beim ersten Mal
  void calcMw(const std::string& dir);
  void loadReal(const std::string& file);
  float eq(int a, int b) const { return w[a * NC + b] > 0 ? we[a * NC + b] / w[a * NC + b] : 0.5f; }
};
PreTables& preTables();

struct PreCfg {
  int n = 6;
  double stack[MAXN], contrib[MAXN]; bool folded[MAXN], vol[MAXN]; int postRank[MAXN];
  std::vector<float> range[MAXN];          // 169 Gewichte 0..1
  double dead = 0, cur = 1, lastRaise = 1; int toAct = 0, nTo = 6, raises = 0, aggr = -1, limpers = 0;
  double open = 2.5, openSb = 3, limpAdd = 1; double ip3 = 3, oop3 = 4, ip4 = 2.3, oop4 = 2.5;
  bool sbLimp = true, limpAll = false; int maxFlop = 4;
  std::vector<LineAct> line; Rake rake; double rakePreflopFrom = 1e9; double eps = 0.002;
  int maxNodes = 600000;
};
struct PreNode {
  enum K : uint8_t { ACT, FOLD, SHOW } kind; uint8_t player = 0, raises = 0; uint16_t folded = 0, vol = 0; int8_t aggr = -1;
  bool allin = false; double contrib[MAXN]; int64_t off = 0; int size = 1; std::vector<PfAction> acts;
};
class PreflopSolver {
 public:
  PreCfg cfg; std::vector<PreNode> nodes; int iter = 0;
  void init(const PreCfg& c);
  void run(int k);
  double gain(double* ev);                 // Summe der Verbesserungen durch beste Antwort, bb
  struct Info { int player; std::vector<std::vector<float>> reach, strat, ev; };
  Info query(const std::vector<int>& path, double kappa, double tau);
 private:
  std::vector<float> reg_, str_; int64_t tot_ = 0; double cPos_ = 1, cNeg_ = 1, cStr_ = 1;
  int build(PreNode st, int p, int nTo, double cur, double lastRaise, int linePos);
  void term(const PreNode& nd, int p, const float* const* reach, float* out) const;
  void go(int id, int p, const float* const* reach, const float* own, float* out, PostflopSolver::Mode m);
  void strat(const PreNode& nd, bool avg, float* sig) const;
};
