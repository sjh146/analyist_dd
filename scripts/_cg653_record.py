"""CG653 결과 기록 + 신규 항목 타임스탬프 정정(06:2x)."""
import json

P = "docs/QUANT_MODEL_BACKLOG.json"
d = json.load(open(P, encoding="utf-8"))
items = {i["id"]: i for i in d["items"]}
ts = "2026-12-03T06:24:00+09:00"

for iid in ("CG651", "CG652", "CG653"):
    it = items[iid]
    it["created_at"] = ts
    it["updated_at"] = ts
    if it.get("note"):
        it["note"] = it["note"].replace("07:1x", "06:2x")
    if iid == "CG638":
        pass

items["CG638"]["note"] = items["CG638"]["note"].replace("2026-12-03 07:1x", "2026-12-03 06:2x")

cg = items["CG653"]
cg["status"] = "done"
cg["est_minutes"] = 2
cg["updated_at"] = "2026-12-03T06:25:00+09:00"
cg["result"] = {
    "verdict": "노이즈 — 두 챔피언 구분 불가(16세션) · 방향은 신 모델 k3 열세(Δ−0.71 t−0.94)이나 유의성 없음",
    "detail": "20거래일 요청 → 가격조인 후 짝 세션 16 · 40종목/일 · exit next_open h1 · 체결성 ON · 수수료 왕복 0.400%p: "
              "k3 신 +0.388%p vs 구 +1.099 → Δ−0.711(t −0.94) · 양세션 50.0% · 분할 unstable [+0.845/−0.069]; "
              "k5 신 +1.160 vs 구 +1.127 → Δ+0.034(t 0.62) · 분할 both_positive. "
              "풀 대비 k3 Δ−0.683(t −1.38) · 상위3세션 제거 Δ−1.402(t −1.77). "
              "CG652(11세션 · k3 Δ−1.034 t−0.93)와 부호 일치하나 두 표본 모두 t<1 → 사전문턱(t≥2) 미달. "
              "→ '교체가 돈으로 정당화되지 않는다'까지만 확정하고, 롤백 근거로는 부족(롤백은 사람 승인·별건).",
    "delta": -0.711,
    "per_exp": None,
    "rc": 0,
}
cg["evidence"] = "data/reports/cg653_headtohead20.json · data/reports/cg653_money20.json · " \
                 "data/reports/me_cycle/logs/me_cycle_CG653_20261203-062218.log"

# 컨테이너 산출물을 추적 경로로 복사한 뒤 기록(파일은 셸에서 복사).
d["updated_at"] = "2026-12-03T06:25:00+09:00"
with open(P, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=1)
print("CG653 →", cg["status"], cg["result"]["verdict"][:40])
