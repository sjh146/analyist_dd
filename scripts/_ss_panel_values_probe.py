"""패널 코드 한정 공매도 값 품질 확인 — 읽기 전용."""
import os
import psycopg2

codes = [ln.strip() for ln in open("/app/scripts/data/panel_codes_v6o.txt") if ln.strip()]
conn = psycopg2.connect(
    host=os.environ.get("POSTGRES_HOST", "stock_postgres"),
    port=os.environ.get("POSTGRES_PORT", 5432),
    dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
    password=os.environ["POSTGRES_PASSWORD"])
cur = conn.cursor()
print("== 패널 코드 한정 일별 값 품질 (최근 8거래일 + 기준일)")
cur.execute("""
 SELECT trade_date, count(*) n,
        sum(case when short_ratio is null then 1 else 0 end) null_sr,
        sum(case when coalesce(short_volume,0)=0 then 1 else 0 end) zero_sv,
        round(avg(short_ratio),3) avg_sr
 FROM krx_short_selling
 WHERE stock_code = any(%s) AND trade_date >= '2026-11-16'
 GROUP BY trade_date ORDER BY trade_date""", (codes,))
for r in cur.fetchall():
    print(r)
print("\n== 최근일 패널코드 중 공매도표에 없는 코드")
cur.execute("""
 SELECT array_agg(stock_code) FROM krx_short_selling
 WHERE stock_code = any(%s)
   AND trade_date=(SELECT max(trade_date) FROM krx_short_selling)""", (codes,))
have = set(cur.fetchone()[0] or [])
print("missing:", sorted(set(codes) - have))
