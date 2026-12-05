"""krx_short_selling 붕괴가 패널 유니버스(200종목)를 덮는지 확인 — 읽기 전용."""
import os
import psycopg2

PANEL = "/app/scripts/data/panel_codes_v6o.txt"
codes = [ln.strip() for ln in open(PANEL) if ln.strip()]
print("panel codes:", len(codes))

conn = psycopg2.connect(
    host=os.environ.get("POSTGRES_HOST", "stock_postgres"),
    port=os.environ.get("POSTGRES_PORT", 5432),
    dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
    password=os.environ["POSTGRES_PASSWORD"])
cur = conn.cursor()

print("\n== 최근 15거래일: 전체행 / 전체코드 / 패널코드 커버")
cur.execute("""
 SELECT trade_date, count(*) rows, count(distinct stock_code) codes,
        count(distinct stock_code) filter (where stock_code = any(%s)) panel_covered
 FROM krx_short_selling
 WHERE trade_date >= '2026-11-14'
 GROUP BY trade_date ORDER BY trade_date""", (codes,))
for r in cur.fetchall():
    print(r)

print("\n== 최근일 코드 집합이 매일 같은 부분집합인가 (최근 3일 교집합/합집합)")
cur.execute("""
 WITH d AS (SELECT trade_date, stock_code FROM krx_short_selling
            WHERE trade_date >= '2026-11-30')
 SELECT trade_date, count(distinct stock_code) FROM d GROUP BY 1 ORDER BY 1""")
print(cur.fetchall())

print("\n== 최근일 누락 코드의 오늘 봉 존재 여부 (누락이 '무거래'인지 '수집 누락'인지)")
cur.execute("""
 WITH rec AS (SELECT distinct stock_code FROM krx_short_selling
              WHERE trade_date=(SELECT max(trade_date) FROM krx_short_selling))
 SELECT count(distinct p.stock_code) traded_today
 FROM stock_prices p
 WHERE p.date=(SELECT max(trade_date) FROM krx_short_selling)
   AND p.stock_code <> all((SELECT array_agg(stock_code) FROM rec))""")
print("최근일 봉은 있는데 공매도 표엔 없는 코드:", cur.fetchone())
