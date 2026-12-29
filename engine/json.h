// Kleiner JSON-Leser, genug fuer die Befehle des Servers.
#pragma once
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

struct Json {
  enum T { NUL, BOOL, NUM, STR, ARR, OBJ } t = NUL;
  double n = 0; bool b = false; std::string s;
  std::vector<Json> a; std::map<std::string, Json> o;

  bool has(const std::string& k) const { auto i = o.find(k); return i != o.end() && i->second.t != NUL; }
  const Json& operator[](const std::string& k) const {
    static Json nul; auto i = o.find(k); return i == o.end() ? nul : i->second;
  }
  double num(const std::string& k, double d) const { return has(k) ? (*this)[k].n : d; }
  int integer(const std::string& k, int d) const { return has(k) ? int((*this)[k].n) : d; }
  bool boolean(const std::string& k, bool d) const { return has(k) ? (*this)[k].b : d; }
  std::string str(const std::string& k, const std::string& d) const { return has(k) ? (*this)[k].s : d; }
  std::vector<double> nums(const std::string& k) const {
    std::vector<double> r; for (auto& x : (*this)[k].a) r.push_back(x.n); return r;
  }
  static Json parse(const std::string& x) {
    const char* p = x.c_str(); const char* e = p + x.size(); Json j = val(p, e, 0); ws(p, e);
    if (p != e) throw std::runtime_error("json: Rest hinter dem Wert"); return j;
  }
 private:
  static void ws(const char*& p, const char* e) { while (p < e && (*p == ' ' || *p == '\n' || *p == '\t' || *p == '\r')) p++; }
  static Json val(const char*& p, const char* e, int d) {
    if (d > 40) throw std::runtime_error("json: zu tief");
    ws(p, e); if (p >= e) throw std::runtime_error("json: Ende");
    Json j;
    if (*p == '{') {
      j.t = OBJ; p++; ws(p, e);
      if (p < e && *p == '}') { p++; return j; }
      for (;;) {
        Json k = val(p, e, d + 1); if (k.t != STR) throw std::runtime_error("json: Schluessel");
        ws(p, e); if (p >= e || *p++ != ':') throw std::runtime_error("json: ':'");
        j.o[k.s] = val(p, e, d + 1); ws(p, e);
        if (p >= e) throw std::runtime_error("json: Ende");
        if (*p == ',') { p++; continue; }
        if (*p == '}') { p++; return j; }
        throw std::runtime_error("json: '}'");
      }
    }
    if (*p == '[') {
      j.t = ARR; p++; ws(p, e);
      if (p < e && *p == ']') { p++; return j; }
      for (;;) {
        j.a.push_back(val(p, e, d + 1)); ws(p, e);
        if (p >= e) throw std::runtime_error("json: Ende");
        if (*p == ',') { p++; continue; }
        if (*p == ']') { p++; return j; }
        throw std::runtime_error("json: ']'");
      }
    }
    if (*p == '"') {
      j.t = STR; p++;
      while (p < e && *p != '"') {
        if (*p == '\\' && p + 1 < e) { p++; j.s += *p == 'n' ? '\n' : *p == 't' ? '\t' : *p; p++; }
        else j.s += *p++;
      }
      if (p >= e) throw std::runtime_error("json: String"); p++; return j;
    }
    if (*p == 't') { p += 4; j.t = BOOL; j.b = true; return j; }
    if (*p == 'f') { p += 5; j.t = BOOL; return j; }
    if (*p == 'n') { p += 4; return j; }
    char* q; j.t = NUM; j.n = strtod(p, &q); if (q == p) throw std::runtime_error("json: Zahl"); p = q; return j;
  }
};

struct Out {
  std::string s; bool first = true;
  void sep() { if (!first) s += ','; first = false; }
  void key(const char* k) { sep(); s += '"'; s += k; s += "\":"; first = true; }
  void open(char c) { sep(); s += c; first = true; }
  void close(char c) { s += c; first = false; }
  void num(double v) { sep(); if (!std::isfinite(v)) v = 0; char b[32]; snprintf(b, 32, "%.5g", v); s += b; }
  void str(const std::string& v) { sep(); s += '"'; for (char c : v) { if (c == '"' || c == '\\') s += '\\'; if (c == '\n') { s += "\\n"; continue; } s += c; } s += '"'; }
  void kv(const char* k, double v) { key(k); num(v); }
  void kv(const char* k, const std::string& v) { key(k); str(v); }
};
