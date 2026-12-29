// Postflop-Solver: vektorisiertes Discounted CFR ueber alle Handkombinationen.
// 2 Spieler: exakt (mit Card Removal). 3-4 Spieler: Card Removal zwischen den
// Gegnern untereinander wird vernachlaessigt (Card Removal zur eigenen Hand ist exakt).
#pragma once
#include <cstdint>
#include <functional>
#include <string>
#include <vector>
#include "cards.h"

constexpr int MAXP = 4;

struct Rake {
  double pct = 0, cap = 0, feeAt = 0, fee = 0;  // fee: Jackpot-Abzug ab Pot >= feeAt
  double of(double pot) const {
    double r = pct * pot; if (cap > 0 && r > cap) r = cap;
    if (fee > 0 && pot >= feeAt) r += fee;
    return r;
  }
};

struct StreetSizes { std::vector<double> bet, raise; int maxRaises = 2; double allinSpr = 0; };
struct LineAct { char t; double to; bool opp = false; };  // f x c b(bet/raise, to = Einsatz auf dieser Strasse gesamt)

struct PfConfig {
  std::vector<int> board;
  int np = 2;
  std::vector<std::vector<float>> range;   // je Spieler 1326 Gewichte, Reihenfolge = Postflop-Reihenfolge
  std::vector<double> stack;
  double pot = 0;
  std::vector<std::pair<double, int>> pots; // Haupt- und Nebenpots aus frueheren Strassen: Betrag, berechtigte Spieler (Bitmaske)
  StreetSizes sizes[3][MAXP];
  std::vector<LineAct> line;               // tatsaechlich gespielte Aktionen der ersten Strasse
  // Start mitten in der Strasse: bisherige Einsaetze, wer dran ist (nTo = wie viele Plaetze noch handeln)
  struct Mid { bool on = false; double com[MAXP] = {0, 0, 0, 0}; int folded = 0, toAct = 0, nTo = 0, raises = 0; double cur = 0, lastRaise = 0; } mid;
  Rake rake;
  int lastStreet = 2;                      // 0 Flop, 1 Turn, 2 River: letzte Strasse mit Einsaetzen
  double eps = 0.003;
  bool iso = true;
  double memLimitMb = 1200;
};

struct PfAction { char t; double to; int child; };
struct PfNode {
  enum K : uint8_t { ACT, CHANCE, FOLD, SHOW } kind;
  uint8_t player = 0, street = 0, nact = 0;
  uint8_t foldedMask = 0;
  bool eq = false;                         // Hilfsknoten fuer reine Equity (Pot 1, kein Rake)
  double contrib[MAXP] = {0, 0, 0, 0};
  double streetContrib[MAXP] = {0, 0, 0, 0};
  int64_t off = 0; int id = 0;              // Speicher je Board, laufende Nummer je Strasse
  std::vector<PfAction> acts;
};

class PostflopSolver {
 public:
  enum Mode { TRAIN, EVAL, BR };
  PfConfig cfg;
  std::vector<PfNode> nodes;
  int s0 = 0;                              // Startstrasse
  int n[MAXP];                             // Haende je Spieler
  std::vector<uint8_t> hc1[MAXP], hc2[MAXP];
  std::vector<int> hcombo[MAXP];
  std::vector<float> w0[MAXP];
  int iter = 0;

  void init(const PfConfig& c);            // wirft runtime_error, wenn Speicher nicht reicht
  double memMb() const { return mem_; }
  void run(int iterations);
  // Ausbeutbarkeit in Prozent vom Pot, dazu EV je Spieler
  double exploitability(double* ev);

  struct NodeInfo {
    int node; int bidx; int player;
    std::vector<int> board;
    std::vector<std::vector<float>> reach;  // je Spieler
    std::vector<std::vector<float>> strat;  // [a][h]
    std::vector<std::vector<float>> ev;     // [a][h], Fold = 0
    std::vector<std::vector<float>> equity; // je Spieler [h]
    std::vector<std::vector<float>> value;  // je Spieler [h], EV bei Durchschnittsstrategie, Bezug: Fold = 0
  };
  // Pfad: Aktionsindex >= 0 oder -(karte+1) fuer eine Karte
  // kappa > 0: Aktionen auf dem Pfad werden mit quantaler Mischung gewichtet (tau in bb)
  NodeInfo query(const std::vector<int>& path, bool withEv, bool brOwn, std::vector<double> kappa = {}, double tau = 1, bool withValue = false);

 private:
  struct Deal { int card; int child; std::vector<int> swaps; };
  struct ShowIdx { std::vector<uint16_t> idx[MAXP], str[MAXP]; };
  double mem_ = 0;
  std::vector<std::vector<Deal>> deals_[2];  // deals_[street][bidx]
  std::vector<int> boardCards_[3][2];        // Turn-/River-Karte je Boardindex
  int nb_[3] = {0, 0, 0};
  int64_t stride_[3] = {0, 0, 0};
  int nid_[3] = {0, 0, 0};
  std::vector<int16_t> reg_[3];
  std::vector<uint16_t> str_[3];
  std::vector<float> scR_[3], scS_[3];
  std::vector<ShowIdx> show_;
  std::vector<int16_t> same_[MAXP][MAXP];
  std::vector<int> perm_[MAXP][16];          // Farbtausch a*4+b
  std::vector<uint8_t> hasCard_[MAXP][52];
  double cPos_ = 1, cNeg_ = 1, cStr_ = 1;

  int build(PfNode st, int toAct, int nToAct, double cur, double lastRaise, int raises, int linePos);
  int closeStreet(PfNode st);
  bool allinDone(const PfNode& s) const;
  void mass(int p, int i, const float* r, float* out) const;
  void foldCfv(const PfNode& nd, int p, const float* const* reach, float* out) const;
  void showCfv(const PfNode& nd, int bidx, int p, const float* const* reach, float* out) const;
  void go(int node, int bidx, int p, const float* const* reach, const float* own, float* out, Mode m);
  void avgStrat(const PfNode& nd, int bidx, float* sig) const;
  void curStrat(const PfNode& nd, int bidx, float* sig) const;
  void quantal(const PfNode& nd, int b, const std::vector<std::vector<float>>& rc, std::vector<float>& sig, double kappa, double tau);
};
