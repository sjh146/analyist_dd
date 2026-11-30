#!/usr/bin/env python3
"""CG597 등록 — 배포 챔피언(199피처·2026-11-27 승격) 돈 증거 재채점.

WHY: 틱 헤드라인의 '돈 기준(배포 챔피언)' 줄은 services/xgboost-ml/app/models/champion/robust_oos.json
을 읽는데, 그 파일은 2026-11-23 에 쓰인 **승격 이전 모델**의 값이다(robust_auc 0.4742 ·
순기대 -0.3431%p · 113세션). 11-27 22:30 에 199피처 챔피언으로 교체됐으므로 지금 인용 중인
돈 숫자는 현재 배포 모델의 성적이 아니다. 같은 프로토콜(--folds 5 --dates-per-fold 10
--stocks 80 --horizon 5 --label-kind rel --topk 3)으로 재채점해 증거를 현재 모델 것으로 갱신한다.

⚠ 승격 아님(측정정합). champion/ 아래 파일은 건드리지 않고 probe 경로(--robust-oos-out)에만
기록한다 — CG176 선례와 동일. 스코어보드 무개선 카운터도 오염시키지 않는다(metric_audit_pair 는
per_exp 를 만들지 않는다).
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, "/home/jhshi/analyist_dd/scripts")
import model_engineer_cycle as mec  # noqa: E402

CMD = (
    "docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=4 timeout 3600 "
    "python -u scripts/model_metric_protocol_audit.py "
    '--models "[[\\"champ\\",\\"app/models/champion\\"]]" '
    "--topk 3 --folds 5 --dates-per-fold 10 --stocks 80 --horizon 5 --label-kind rel "
    "--out /app/reports/overnight/cg597_champ_audit.json "
    "--robust-oos-out /app/reports/overnight/cg597_champ_robust.json'"
)

item = {
    "id": "CG597",
    "title": ("[측정정합성] 배포 챔피언(199피처·11-27 승격) 돈 증거 재채점 — 틱은 아직 "
              "교체 전 모델(11-23)의 -0.3431%p 를 인용 중"),
    "status": "pending",
    "priority": 1,
    "kind": "measurement_audit",
    "owner": "engineer",
    "affects_model": False,
    "metric": "metric_audit_pair",
    "hypothesis": (
        "11-27 22:30 챔피언 교체(173→199피처, robust_auc.json 0.5548) 이후 돈 증거 파일"
        "(champion/robust_oos.json)은 갱신되지 않았다. 그 값(0.4742 · -0.3431%p · 113세션)은 "
        "교체 전 모델의 것이므로, 현재 배포 모델을 같은 5폴드 프로토콜로 재채점하면 폴드 AUC 와 "
        "순기대가 달라져야 한다(scorecard 재채점은 2폴드 0.5169±0.0072 로 이미 다름을 보였다)."
    ),
    "command": CMD,
    "counterfactual": (
        "현행 인용값 champion/robust_oos.json(2026-11-23T12:23:49 · robust_auc 0.4742 · "
        "fold_mean 0.4742±0.0395 · 순기대 -0.3431%p t -1.72 · 113세션/1771거래 · 앞 -0.3129/뒤 -0.3727)"
        " — 11-27 승격 이전 아티팩트"
    ),
    "success": (
        "① rc=0 (요약 JSON mtime 갱신) ② 폴드별 AUC·평균±std·폴드 승률을 숫자로 기록 "
        "③ 순기대(%p/세션, 체결성 필터·수수료 왕복 0.21%p·표본 세션/거래수)와 t, 앞/뒤 절반 부호 기록 "
        "④ champion/ 기록은 불변(probe 경로만) — 승격 아님"
    ),
    "evidence": (
        "2026-11-30 17:1x 실측: champion_swaps 최신 = 2026-11-27T22:30:54(199피처, robust_auc 0.5548) · "
        "champion/robust_oos.json created_at = 2026-11-23T12:23:49(기능 173피처 시절) · "
        "scorecard 재채점 fold_stats 2폴드 0.5169±0.0072(2026-11-29T22:18:58, h=5) — 같은 모델·다른 값."
    ),
    "expected": "폴드 AUC 5개(또는 평가된 폴드 수)와 순기대 1개를 30~45분 내 산출 → 틱 헤드라인의 '돈 기준' 줄을 현재 모델 값으로 교체 판단.",
    "cost": "30~45분 · CPU 4스레드 1회(야간, 장중 아님)",
    "est_minutes": 45,
    "created_at": mec.now_kst().isoformat(timespec="seconds"),
    "note": (
        "2026-11-30 17:1x 엔지니어 자율(장외 틱·실행가능 pending 0건·규칙 4). 승격 아님 — "
        "champion/ 파일 무변경, probe 경로에만 기록(CG176 선례). 결과가 나오면 ① 현재 모델의 돈 기준선을 "
        "보고하고 ② champion/robust_oos.json 갱신 여부는 별도 판단(측정 증거 파일 교체는 자율 범위지만 "
        "기준선·게이트 숫자를 바꾸므로 이 항목에서는 하지 않는다)."
    ),
}

b = json.load(open(mec.BACKLOG, encoding="utf-8"))
ids = {it["id"] for it in b["items"]}
if "CG597" in ids:
    print("이미 등록됨 — 건너뜀")
else:
    b["items"].append(item)
    mec.save_backlog(b)
    print("등록 완료 CG597")
print("pending:", [it["id"] for it in b["items"] if it.get("status") == "pending"])
