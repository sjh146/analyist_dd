# entry_pattern_audit_20261202

## generated_at
```json
"2026-12-02T10:36:49"
```
## window
```json
{
 "from": "2026-11-18",
 "to": "2026-12-02",
 "screener": "daytrading"
}
```
## overall
```json
{
 "n": 38,
 "fill_vs_ref": {
  "n": 4,
  "mean": 1.017,
  "median": 1.072,
  "min": 0.822,
  "max": 1.102,
  "n_over_05": 4,
  "n_over_10": 3
 },
 "fill_vs_open": {
  "n": 38,
  "mean": -0.324,
  "median": -0.113,
  "n_below_open": 19
 },
 "hold_sec": {
  "n": 38,
  "median": 921.2,
  "n_under_300": 15
 },
 "coverage": {
  "minute": 32,
  "open": 38,
  "pre1m": 32
 }
}
```
## rules
```json
{
 "r1_fill_ge_open": {
  "rule": "r1_fill_ge_open",
  "kept": {
   "n": 16,
   "net_sum": 2175.0,
   "net_mean": 135.9,
   "win_rate": 0.25,
   "fill_vs_ref_mean": 1.061
  },
  "excluded": {
   "n": 17,
   "net_sum": -1061.0,
   "net_mean": -62.4,
   "win_rate": 0.235,
   "fill_vs_ref_mean": 1.002
  },
  "undecidable": 0,
  "welch": {
   "t": 0.49,
   "p": 0.627
  }
 },
 "r2_after_0930": {
  "rule": "r2_after_0930",
  "kept": {
   "n": 17,
   "net_sum": -2695.0,
   "net_mean": -158.5,
   "win_rate": 0.176,
   "fill_vs_ref_mean": 1.081
  },
  "excluded": {
   "n": 16,
   "net_sum": 3809.0,
   "net_mean": 238.1,
   "win_rate": 0.312,
   "fill_vs_ref_mean": 0.952
  },
  "undecidable": 0,
  "welch": {
   "t": -0.96,
   "p": 0.338
  }
 },
 "r3_pre1m_up": {
  "rule": "r3_pre1m_up",
  "kept": {
   "n": 10,
   "net_sum": -690.0,
   "net_mean": -69.0,
   "win_rate": 0.2,
   "fill_vs_ref_mean": 1.061
  },
  "excluded": {
   "n": 17,
   "net_sum": -426.0,
   "net_mean": -25.1,
   "win_rate": 0.176,
   "fill_vs_ref_mean": 1.002
  },
  "undecidable": 6,
  "welch": {
   "t": -0.1,
   "p": 0.917
  }
 }
}
```
## r1_and_r2
```json
{
 "n": 8,
 "net_sum": -810.0,
 "net_mean": -101.2,
 "win_rate": 0.125,
 "fill_vs_ref_mean": 1.061
}
```
