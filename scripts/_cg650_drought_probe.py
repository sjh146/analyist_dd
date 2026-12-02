"""CG650 probe — 배포 신호 분포의 날짜별 실측(읽기 전용).

목적: CG633(원천 커버리지 미달 시 발행 보류) 승인 판단에 필요한 '신호 가뭄일 빈도'와
'가뭄일의 점수 분포'를 과거 서빙 이력에서 센다. 모델·DB 쓰기 없음.
"""
import os, json, datetime
import psycopg2

DB = dict(host=os.environ["POSTGRES_HOST"], port=os.environ["POSTGRES_PORT"],
          user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
          dbname=os.environ["POSTGRES_DB"])
OUT = "/app/reports/overnight/cg650_signal_drought.json"

Q = """
select prediction_date, model_version, count(*) n,
       round(max(confidence)::numeric,4) mx,
       round(avg(confidence)::numeric,4) mu,
       count(*) filter (where confidence>=0.55) ge55,
       min(created_at)::timestamp(0) first_at,
       max(created_at)::timestamp(0) last_at
from ml_predictions
group by 1,2 order by 1 desc
"""

def main():
    c = psycopg2.connect(**DB)
    cur = c.cursor()
    cur.execute(Q)
    rows = cur.fetchall()
    days = {}
    for d, v, n, mx, mu, ge55, first_at, last_at in rows:
        days.setdefault(str(d), []).append(
            dict(version=str(v), n=int(n), max_conf=float(mx), mean_conf=float(mu),
                 ge55=int(ge55), first_at=str(first_at), last_at=str(last_at)))
    out = []
    for d in sorted(days, reverse=True)[:120]:
        arms = days[d]
        n_tot = sum(a["n"] for a in arms)
        # 날짜 단위 지표: 판본별 최대값 중 최대(서빙된 신호), 그리고 판본 혼합 여부
        mx = max(a["max_conf"] for a in arms)
        ge55 = sum(a["ge55"] for a in arms)
        multi_run = any(
            (datetime.datetime.fromisoformat(a["last_at"]) -
             datetime.datetime.fromisoformat(a["first_at"])).total_seconds() > 3600
            for a in arms)
        out.append(dict(date=d, n_rows=n_tot, versions=[a["version"] for a in arms],
                        n_versions=len(arms), max_conf=mx, n_conf55=ge55,
                        mixed=len(arms) > 1, multi_run=multi_run))
    recent = [r for r in out if r["n_rows"] >= 500]
    drought = [r for r in recent if r["n_conf55"] == 0]
    mixed = [r for r in recent if r["mixed"]]
    res = dict(
        generated_at=datetime.datetime.now().isoformat(timespec="seconds"),
        n_dates=len(out), n_dates_full=len(recent),
        drought_days=[r["date"] for r in drought],
        drought_rate=round(len(drought) / len(recent), 4) if recent else None,
        mixed_version_days=[r["date"] for r in mixed],
        mixed_rate=round(len(mixed) / len(recent), 4) if recent else None,
        conf55_zero_but_rows=[r["date"] for r in recent if r["n_conf55"] == 0 and r["n_rows"] >= 500],
        tail=out[:40],
    )
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: res[k] for k in res if k != "tail"}, ensure_ascii=False, indent=1))
    for r in out[:25]:
        print(r["date"], "rows", r["n_rows"], "ver", r["versions"], "max", r["max_conf"], "ge55", r["n_conf55"])

if __name__ == "__main__":
    main()
