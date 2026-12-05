"""krx_short_selling 수집 붕괴(2026-11-18~) 원인 분해 — 읽기 전용.

행수 붕괴가 ①코드 누락(커버리지)인지 ②코드당 값(행) 누락인지 ③시장 분할인지 가른다.
CG464 성공조건 ⑤는 '코드 커버 180/200'만 보므로 ②를 통과시킬 수 있다.
"""
import os
import psycopg2

conn = psycopg2.connect(
    host=os.environ.get("POSTGRES_HOST", "stock_postgres"),
    port=os.environ.get("POSTGRES_PORT", 5432),
    dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
    password=os.environ["POSTGRES_PASSWORD"])
cur = conn.cursor()

print("== 일별 행수·코드수·값품질 (최근 30거래일)")
cur.execute("""
 SELECT trade_date, count(*) rows, count(distinct stock_code) codes,
        round(avg(short_ratio),3) avg_sr,
        sum(case when short_ratio is null then 1 else 0 end) null_sr,
        sum(case when coalesce(short_volume,0)=0 then 1 else 0 end) zero_sv,
        sum(coalesce(short_volume,0)) sv_sum
 FROM krx_short_selling
 GROUP BY trade_date ORDER BY trade_date DESC LIMIT 30""")
for r in cur.fetchall():
    print(r)

print("\n== 기준일(2026-11-17) 대비 최근 5거래일 코드 잔존")
cur.execute("""
 WITH base AS (SELECT distinct stock_code FROM krx_short_selling WHERE trade_date='2026-11-17'),
      rec AS (SELECT distinct stock_code FROM krx_short_selling
              WHERE trade_date=(SELECT max(trade_date) FROM krx_short_selling))
 SELECT (SELECT count(*) FROM base) base_codes, (SELECT count(*) FROM rec) rec_codes,
        (SELECT count(*) FROM base b JOIN rec r USING(stock_code)) both,
        (SELECT count(*) FROM base b WHERE NOT EXISTS (SELECT 1 FROM rec r WHERE r.stock_code=b.stock_code)) lost,
        (SELECT count(*) FROM rec r WHERE NOT EXISTS (SELECT 1 FROM base b WHERE b.stock_code=r.stock_code)) new""")
print(cur.fetchone())

print("\n== 시장 분할 추정 (코드 접두 1자리) — 기준일 vs 최근일")
cur.execute("""
 SELECT trade_date, left(stock_code,1) p, count(*) n
 FROM krx_short_selling
 WHERE trade_date IN ('2026-11-17',(SELECT max(trade_date) FROM krx_short_selling))
 GROUP BY 1,2 ORDER BY 1,2""")
for r in cur.fetchall():
    print(r)

print("\n== 최근일 short_ratio 분포 vs 기준일 (0/널 비율)")
cur.execute("""
 SELECT trade_date, count(*) n,
        sum(case when short_ratio is null then 1 else 0 end) nul,
        sum(case when short_ratio=0 then 1 else 0 end) zero,
        percentile_cont(0.5) within group (order by short_ratio) med
 FROM krx_short_selling
 WHERE trade_date IN ('2026-11-17',(SELECT max(trade_date) FROM krx_short_selling))
 GROUP BY 1 ORDER BY 1""")
for r in cur.fetchall():
    print(r)
