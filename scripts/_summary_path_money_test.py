"""summary_path('money_seed_family') 회귀 테스트 — CG459 실측(2026-12-02 21:07) 회귀 방지.

증상: 항목 metric=money_seed_family + summary_out=data/reports/overnight/x.json 인데
summary_path 가 '' 를 돌려줘 시작 로그에 '알 수 없는 metric' 경고 → 90분짜리 런이
끝나고 판정불가로 닫힌다(파서는 있는데 경로가 없어서).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model_engineer_cycle as mec  # noqa: E402

fails = []


def check(name, got, want):
    ok = os.path.normpath(str(got)) == os.path.normpath(str(want))
    print(("PASS " if ok else "FAIL ") + name + f" -> {got!r}")
    if not ok:
        fails.append((name, got, want))


# 1) 호스트 상대경로(=CG459 실제 형태) → PROJ 기준 절대경로
check("relative summary_out",
      mec.summary_path("money_seed_family", "python3 scripts/money_seed_family.py --out x",
                       "data/reports/overnight/cg459_seed_family_pool.json", quiet=True),
      os.path.join(mec.PROJ, "data/reports/overnight/cg459_seed_family_pool.json"))

# 2) /app 컨테이너 절대경로 → 호스트 매핑
got = mec.summary_path("money_seed_family", "docker exec x", "/app/reports/overnight/a.json",
                       quiet=True)
check("container summary_out", got, mec._container_path_to_host("/app/reports/overnight/a.json"))

# 3) summary_out 없음 + 명령에 --out → 그 경로
got = mec.summary_path("money_seed_family",
                       "python3 scripts/money_seed_family.py --out /app/reports/overnight/b.json",
                       None, quiet=True)
check("--out fallback", got, mec._container_path_to_host("/app/reports/overnight/b.json"))

# 4) 둘 다 없으면 빈 문자열(판정불가) — 조용히 통과
check("no path", mec.summary_path("money_seed_family", "true", None, quiet=True), "")

print("\n%d/%d PASS" % (4 - len(fails), 4))
sys.exit(1 if fails else 0)
