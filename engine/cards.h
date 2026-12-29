// Karten, Kombos und 7-Karten-Bewertung.
#pragma once
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

// Karte = rang*4 + farbe, rang 0=2 .. 12=A, farbe c d h s
static const char* RANKS = "23456789TJQKA";
static const char* SUITS = "cdhs";
constexpr int NCOMBO = 1326;

inline int rankOf(int c) { return c >> 2; }
inline int suitOf(int c) { return c & 3; }
inline int comboIndex(int a, int b) { if (a > b) std::swap(a, b); return b * (b - 1) / 2 + a; }

struct ComboTable {
  uint8_t a[NCOMBO], b[NCOMBO];
  uint8_t cls[NCOMBO];
  ComboTable() {
    for (int y = 1; y < 52; y++)
      for (int x = 0; x < y; x++) {
        int i = comboIndex(x, y);
        a[i] = x; b[i] = y;
        int hi = std::max(rankOf(x), rankOf(y)), lo = std::min(rankOf(x), rankOf(y));
        // Klasse im 13x13-Raster: Zeile/Spalte mit A zuerst, suited oben rechts
        int r = 12 - hi, c = 12 - lo;
        cls[i] = (suitOf(x) == suitOf(y)) ? r * 13 + c : c * 13 + r;
      }
  }
};
inline const ComboTable& combos() { static ComboTable t; return t; }

inline int parseCard(const std::string& s) {
  if (s.size() != 2) return -1;
  const char* r = strchr(RANKS, s[0]); const char* u = strchr(SUITS, s[1]);
  if (!r || !u || !*r || !*u) return -1;
  return int(r - RANKS) * 4 + int(u - SUITS);
}
inline std::string cardStr(int c) { return std::string() + RANKS[rankOf(c)] + SUITS[suitOf(c)]; }

inline int straightHigh(unsigned m) {  // m: 13 bit; liefert hoechsten Rang oder -1
  unsigned w = (m << 1) | ((m >> 12) & 1);
  unsigned s = w & (w >> 1) & (w >> 2) & (w >> 3) & (w >> 4);
  if (!s) return -1;
  return (31 - __builtin_clz(s)) + 3;
}
inline unsigned topBits(unsigned m, int k) {
  while (__builtin_popcount(m) > k) m &= m - 1;
  return m;
}
// suitmasken s[4] mit je 13 bit. Hoeher ist besser.
inline uint32_t evalMasks(const unsigned* s) {
  for (int i = 0; i < 4; i++)
    if (__builtin_popcount(s[i]) >= 5) {
      int h = straightHigh(s[i]);
      if (h >= 0) return (8u << 26) | h;
      // Vierling oder Full House sind neben einem Flush bei 7 Karten unmoeglich
      return (5u << 26) | topBits(s[i], 5);
    }
  unsigned any = s[0] | s[1] | s[2] | s[3];
  unsigned x2 = s[0] ^ s[1] ^ s[2] ^ s[3];               // ungerade Anzahl: 1 oder 3
  unsigned four = s[0] & s[1] & s[2] & s[3];
  unsigned three = ((s[0] & s[1]) | (s[2] & s[3])) & ((s[0] ^ s[1]) | (s[2] ^ s[3])) & x2 & any;
  three = 0;
  for (int i = 0; i < 4; i++) three |= s[(i + 1) & 3] & s[(i + 2) & 3] & s[(i + 3) & 3];
  three &= ~four;
  unsigned pairs = any & ~x2 & ~four;
  if (four) {
    int r = 31 - __builtin_clz(four);
    return (7u << 26) | (r << 13) | topBits(any & ~(1u << r), 1);
  }
  if (three) {
    int r = 31 - __builtin_clz(three);
    unsigned rest = (three & ~(1u << r)) | pairs;
    if (rest) return (6u << 26) | (r << 13) | (31 - __builtin_clz(rest));
  }
  int h = straightHigh(any);
  if (h >= 0) return (4u << 26) | h;
  if (three) {
    int r = 31 - __builtin_clz(three);
    return (3u << 26) | (r << 13) | topBits(any & ~(1u << r), 2);
  }
  if (pairs) {
    if (__builtin_popcount(pairs) >= 2) {
      unsigned p = topBits(pairs, 2);
      return (2u << 26) | (p << 13) | topBits(any & ~p, 1);
    }
    int r = 31 - __builtin_clz(pairs);
    return (1u << 26) | (r << 13) | topBits(any & ~pairs, 3);
  }
  return topBits(any, 5);
}
inline uint32_t eval7(const int* c, int n = 7) {
  unsigned s[4] = {0, 0, 0, 0};
  for (int i = 0; i < n; i++) s[suitOf(c[i])] |= 1u << rankOf(c[i]);
  return evalMasks(s);
}
