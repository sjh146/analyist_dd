#!/usr/bin/env python3
"""CG191 회귀 — 승격 돈 게이트의 표본 정의(OOS vs 전체).

검증하는 것(전부 실측 assert):
 ① OOS 분해가 없는 옛 후보 파일 → 종전 동작과 **비트 동일**(전체 표본 사용)
 ② OOS 분해가 있고 oos_sessions=0 → '측정 불가'로 거부(음수 단정 금지)
 ③ OOS 표본이 사전등록 최소치(40세션) 미만 → 거부
 ④ OOS 표본이 충분하고 챔피언 대비 +0.1%p 이상 → 돈 게이트 통과(이유 없음)
 ⑤ _read_robust_oos 가 추가 필드를 요약에 옮긴다

실행: docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/_cg191_oos_sample_test.py'
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, "/app")

from app.training.champion_promote import _expectancy_verdict, _read_robust_oos  # noqa: E402

OK = 0
FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def verdict(cand, champ, **kw):
    args = dict(min_pct=0.0, min_sessions=40, min_trades=30, min_improvement=0.1)
    args.update(kw)
    return _expectancy_verdict(candidate=cand, champion=champ, **args)


def legacy(pct, sessions=113, trades=1771, stable="both_positive", front=0.1, back=0.2):
    return {"expectancy_pct": pct, "n_sessions": sessions, "n_trades": trades,
            "expectancy_t": 1.0, "source": "robust_oos.json",
            "halves": {"front_pct": front, "back_pct": back, "stable": stable}}


CHAMP = legacy(0.0)
# OOS 챔피언 기준선 — OOS 후보와 정의가 같아야 비교가 성립한다(2026-12-03 리뷰 반영).
CHAMP_OOS = legacy(0.05)
CHAMP_OOS.update({"train_end": "2026-10-01", "expectancy_in_sample_pct": 0.3,
                  "in_sample_sessions": 88, "expectancy_oos_pct": 0.05,
                  "oos_sessions": 25, "oos_trades": 75,
                  "oos_halves": {"front_pct": -0.2, "back_pct": 0.1, "stable": "unstable"}})
print("[1] OOS 분해 없는 옛 후보 — 종전 동작 유지")
s, why = verdict(legacy(0.5), CHAMP)
check("통과(이유 없음)", why is None, why)
check("sample_definition=all", s.get("sample_definition", "").startswith("all"), s)
s, why = verdict(legacy(0.05), CHAMP)
check("개선 부족 거부", why is not None and "개선 부족" in why, why)
s, why = verdict(legacy(0.5, stable="unstable"), CHAMP)
check("분할 불안정 거부", why is not None and "분할표본" in why, why)

print("[2] OOS 분해 + OOS 0세션 → 측정 불가")
cand = legacy(0.9)          # 전체 표본은 훌륭해 보이지만 전부 in-sample
cand.update({"train_end": "2026-11-16", "expectancy_in_sample_pct": 0.9,
             "in_sample_sessions": 113, "expectancy_oos_pct": None,
             "oos_sessions": 0, "oos_trades": 0, "oos_halves": None})
s, why = verdict(cand, CHAMP)
check("거부", why is not None and "OOS 표본이 0세션" in why, why)
check("판정값 비움(음수 단정 금지)", s.get("pct") is None, s)
check("구성 기록", s.get("in_sample_sessions") == 113 and s.get("train_end") == "2026-11-16", s)

print("[3] OOS 표본이 최소 세션 미만 → 거부")
cand = legacy(0.9)
cand.update({"train_end": "2026-11-13", "expectancy_in_sample_pct": 0.9,
             "in_sample_sessions": 105, "expectancy_oos_pct": 0.4,
             "oos_sessions": 8, "oos_trades": 24,
             "oos_halves": {"front_pct": 0.5, "back_pct": 0.3, "stable": "both_positive"}})
s, why = verdict(cand, CHAMP_OOS)
check("세션 부족 거부", why is not None and "세션 8" in why, why)
check("판정값=OOS", s.get("pct") == 0.4 and s.get("sessions") == 8, s)

print("[4] OOS 표본 충분·우수 → 돈 게이트 통과")
champ = legacy(0.1)
champ.update({"train_end": "2026-10-01", "expectancy_in_sample_pct": 0.3,
              "in_sample_sessions": 88, "expectancy_oos_pct": 0.05,
              "oos_sessions": 25, "oos_trades": 75, "expectancy_t": -0.13,
              "oos_halves": {"front_pct": -0.2, "back_pct": 0.1, "stable": "unstable"}})
cand = legacy(0.9)
cand.update({"train_end": "2026-09-15", "expectancy_in_sample_pct": 0.9,
             "in_sample_sessions": 60, "expectancy_oos_pct": 0.45,
             "oos_sessions": 53, "oos_trades": 159,
             "oos_halves": {"front_pct": 0.3, "back_pct": 0.6, "stable": "both_positive"}})
s, why = verdict(cand, champ)
check("통과", why is None, why)
check("챔피언도 OOS로 비교", s.get("champion_pct") == 0.05 and s.get("champion_sample_definition") == "oos", s)

print("[5] _read_robust_oos 가 OOS 분해를 옮긴다")
d = tempfile.mkdtemp()
with open(os.path.join(d, "robust_oos.json"), "w") as f:
    json.dump({"robust_auc": 0.47, "metric": "robust_auc", "expectancy_pct": 0.2,
               "n_sessions": 113, "train_end": "2026-11-13",
               "expectancy_oos_pct": None, "oos_sessions": 0}, f)
rec = _read_robust_oos(d)
check("oos_sessions 전달", rec.get("oos_sessions") == 0, rec)
check("train_end 전달", rec.get("train_end") == "2026-11-13", rec)
check("value 유지", rec.get("value") == 0.47, rec)

print("[6] 혼합 버전 — 표본 정의 불일치는 판정하지 않는다(2026-12-03 리뷰 지적)")
oos_champ = legacy(0.9)
oos_champ.update({"train_end": "2026-10-01", "expectancy_in_sample_pct": 0.3,
                  "in_sample_sessions": 88, "expectancy_oos_pct": 0.05,
                  "oos_sessions": 25, "oos_trades": 75,
                  "oos_halves": {"front_pct": 0.1, "back_pct": 0.0, "stable": "both_positive"}})
s_, why = verdict(legacy(0.9), oos_champ)          # legacy 후보 × OOS 챔피언
check("legacy 후보×OOS 챔피언 거부", why is not None and "표본 정의 불일치" in why, why)
cand_oos = legacy(0.9)
cand_oos.update({"train_end": "2026-09-15", "expectancy_in_sample_pct": 0.9,
                 "in_sample_sessions": 60, "expectancy_oos_pct": 0.45,
                 "oos_sessions": 53, "oos_trades": 159,
                 "oos_halves": {"front_pct": 0.3, "back_pct": 0.6, "stable": "both_positive"}})
s_, why = verdict(cand_oos, legacy(0.1))          # OOS 후보 × legacy 챔피언
check("OOS 후보×legacy 챔피언 거부", why is not None and "표본 정의 불일치" in why, why)

print("[7] OOS 필드가 있는데 학습경계가 없다 → 불완전 증거로 거부(legacy 경로 미끄러짐 차단)")
cand_nb = legacy(0.9)
cand_nb.update({"expectancy_oos_pct": None, "oos_sessions": 0})
s_, why = verdict(cand_nb, CHAMP)
check("경계 없음 거부", why is not None and "분해가 불완전" in why, why)

print("[8] oos_sessions>0 인데 OOS 순기대 값이 없다 → 거부(메시지 구분)")
cand_np = legacy(0.9)
cand_np.update({"train_end": "2026-09-15", "expectancy_oos_pct": None,
                "oos_sessions": 12, "oos_trades": 36})
s_, why = verdict(cand_np, oos_champ)
check("값 없음 거부", why is not None and "OOS 순기대 값이 없다" in why, why)

print(f"\n결과: {OK} PASS · {FAIL} FAIL")
sys.exit(0 if FAIL == 0 else 1)
