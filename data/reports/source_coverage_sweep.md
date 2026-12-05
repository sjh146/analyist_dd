# 미배선 원천 전수 스윕 — 2026-12-05T21:13:46+09:00

- 스냅샷: `panel_prod200_v6o_mho.npz` [61640, 226] · 314일 (2025-08-04~2026-11-17) · mtime 2026-11-29T15:07:56
- 게이트: 종목코드 + 날짜 컬럼 + 커버리지 ≥ 0.75 + 거래일 ≥ 250 (패널 유니버스 200)
- **결과: 신규 후보 없음 (BLOCKED 7 · CLOSED 10 · 시장레벨 20 · 조기스크린 가능(이력만 미달) 2: minute_bars_unified, news_mention_features → 남은 레버는 수집 데이터뿐)**

| 판정 | 테이블 | 행 | 종목 | 거래일 | 패널커버 | 사유 |
|---|---|---|---|---|---|---|
| BLOCKED | `minute_bars_unified` | 3559842 | 1018 | 29 | 1.0 | 이력 29<250 |
| BLOCKED | `stock_vectors` | 4355 | 4355 | 11 | 1.0 | 이력 11<250 |
| BLOCKED | `stocks` | 4355 | 4355 | 11 | 1.0 | 이력 11<250 |
| BLOCKED | `minute_close_bars` | 2055820 | 938 | 19 | 0.99 | 이력 19<250 |
| BLOCKED | `news_mention_features` | 7562 | 194 | 68 | 0.97 | 이력 68<250 |
| BLOCKED | `trade_loss_reviews` | 38 | 37 | 12 | 0.01 | 커버 0.010<0.75 · 이력 12<250 |
| BLOCKED | `etf_premium_snapshots` | 460428 | 102 | 13 | 0.0 | 커버 0.000<0.75 · 이력 13<250 |
| CLOSED | `krx_short_selling` | 269170 | 2630 | 169 | 1.0 | 수집 범위 11/200 — CG141 |
| CLOSED | `minute_bars` | 1504022 | 567 | 28 | 1.0 | XR26 미수리(30봉 꼬리) — CG129/CG101 |
| CLOSED | `sns_posts` | 705114 | 775 | 1112 | 1.0 | 커버리지 22/200 · 이력 190일 — CG73/CG60 |
| CLOSED | `sns_post_features` | 30834 | 768 | 255 | 0.995 | 위와 동일 원천의 피처 테이블 |
| CLOSED | `major_holders` | 6267 | 2632 | 486 | 0.89 | CG465 A/B 무효(2026-11-24): AUC 짝Δ −0.0028(1/5) · 순기대 Δ≤|0.20|(t≤1.12) |
| CLOSED | `foreign_institutional` | 206150 | 1197 | 318 | 0.495 | 커버리지 87/200 — 값 보유 338종목 · 단변량 IC +0.0045~+0.0082(t<0.7) = 무정보 실측 |
| CLOSED | `ownership` | 10490 | 1106 | 29 | 0.46 | 이력 9일 — 소스 미축적 |
| CLOSED | `news_events` | 18039 | 644 | 220 | 0.245 | 커버리지 15/200 · 이력 192일 — CG73/CG60 |
| CLOSED | `news_event_extraction` | 6024 | 407 | 22 | 0.165 | 이력 4일 — 신설 |
| CLOSED | `stock_sentiment` | 1112 | 353 | 21 | 0.115 | 이력 3일 — 신설 |
| WIRED | `market_data` | 3277627 | 3985 | 958 | 1.0 |  |
| WIRED | `ml_predictions` | 159608 | 4355 | 42 | 1.0 |  |
| WIRED | `stock_prices` | 3205738 | 3985 | 958 | 1.0 |  |
| WIRED | `supply_market_features` | 1258132 | 3963 | 362 | 1.0 |  |
| WIRED | `disclosures` | 233257 | 3085 | 470 | 0.96 |  |
| WIRED | `event_features` | 237844 | 2718 | 350 | 0.96 |  |
| WIRED | `event_rolling_features` | 850580 | 2718 | 317 | 0.96 |  |
| WIRED | `financial_ratio_features` | 894164 | 2589 | 362 | 0.945 |  |
| WIRED | `financial_statements` | 12948 | 2618 | 3 | 0.945 |  |
| STATIC | `news_stock_mentions` | 13458 | 194 | 2 | 0.97 |  |
| STATIC | `stock_themes` | 1647 |  |  | 0.63 |  |
| STATIC | `institutional_ownership` | 1296 | 1296 | 1 | 0.42 |  |
| STATIC | `trader_fills` | 67 |  |  | 0.01 |  |
| STATIC | `position_theses` | 2 | 2 | 1 | 0.0 |  |
| MARKET_LEVEL | `dq_runner_claim` | 5844 |  |  |  |  |
| MARKET_LEVEL | `economic_events` | 318 |  |  |  |  |
| MARKET_LEVEL | `feature_coverage` | 209 |  |  |  |  |
| MARKET_LEVEL | `futures_options` | 128 |  |  |  |  |
| MARKET_LEVEL | `index_daily` | 938 |  |  |  |  |
| MARKET_LEVEL | `krx_derivatives` | 3885 |  |  |  |  |
| MARKET_LEVEL | `krx_program_trading` | 262 |  |  |  |  |
| MARKET_LEVEL | `krx_trading` | 504 |  |  |  |  |
| MARKET_LEVEL | `macro_features` | 362 |  |  |  |  |
| MARKET_LEVEL | `macro_indicators` | 47129 |  |  |  |  |
| MARKET_LEVEL | `news_analysis` | 5370 |  |  |  |  |
| MARKET_LEVEL | `news_stock_match_failures` | 173 |  |  |  |  |
| MARKET_LEVEL | `strategy_config` | 6 |  |  |  |  |
| MARKET_LEVEL | `strategy_runs` | 91 |  |  |  |  |
| MARKET_LEVEL | `theme_daily` | 1300 |  |  |  |  |
| MARKET_LEVEL | `theme_index_daily` | 19060 |  |  |  |  |
| MARKET_LEVEL | `themes` | 20 |  |  |  |  |
| MARKET_LEVEL | `thesis_evidence` | 2 |  |  |  |  |
| MARKET_LEVEL | `thesis_verdicts` | 38 |  |  |  |  |
| MARKET_LEVEL | `us_market_data` | 232 |  |  |  |  |

판정 뜻: WIRED=이미 피처 배선 · CLOSED=실측 무정보/부분커버 확정 · MARKET_LEVEL=종목축 없음(횡단면 입력 불가) · STATIC=종목상수/메타 · BLOCKED=게이트 미달 · NEW_CANDIDATE=피처 배선 실험 등록 대상

⚠ `패널커버` 는 **전 이력 기준**(그 표에 한 번이라도 등장한 패널 종목 비율)이다 — 최근 수집량·신선도는 재지 않는다(그건 source_freshness_gate 담당). 따라서 커버 1.00 이어도 최근 적재가끊겼을 수 있다. 반대로 이력 게이트(250거래일)는 신설 원천에 대해 1년 가까이 도달 불가이므로, 신규 원천은 이 스윕이 아니라 **단기창 조기 스크린**(CG643 방식)으로 먼저 판정한다.
