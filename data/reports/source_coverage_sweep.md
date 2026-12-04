# 미배선 원천 전수 스윕 — 2026-12-04T15:37:09+09:00

- 스냅샷: `panel_prod200.npz` [54800, 213] · 279일 (2025-08-04~2026-09-23) · mtime 2026-10-02T18:25:21
- 게이트: 종목코드 + 날짜 컬럼 + 커버리지 ≥ 0.75 + 거래일 ≥ 250 (패널 유니버스 200)
- **결과: 신규 후보 없음 (BLOCKED 7 · CLOSED 10 · 시장레벨 20 → 남은 레버는 수집 데이터뿐)**

| 판정 | 테이블 | 행 | 종목 | 거래일 | 패널커버 | 사유 |
|---|---|---|---|---|---|---|
| BLOCKED | `stock_vectors` | 4355 | 4355 | 11 | 1.0 |  |
| BLOCKED | `stocks` | 4355 | 4355 | 11 | 1.0 |  |
| BLOCKED | `minute_bars_unified` | 3199897 | 929 | 28 | 0.41 |  |
| BLOCKED | `minute_close_bars` | 1883946 | 926 | 17 | 0.41 |  |
| BLOCKED | `news_mention_features` | 7562 | 194 | 68 | 0.11 |  |
| BLOCKED | `trade_loss_reviews` | 36 | 35 | 11 | 0.015 |  |
| BLOCKED | `etf_premium_snapshots` | 460428 | 102 | 13 | 0.0 |  |
| CLOSED | `krx_short_selling` | 268951 | 2630 | 169 | 1.0 | 수집 범위 11/200 — CG141 |
| CLOSED | `major_holders` | 6267 | 2632 | 486 | 0.845 | CG465 A/B 무효(2026-11-24): AUC 짝Δ −0.0028(1/5) · 순기대 Δ≤|0.20|(t≤1.12) |
| CLOSED | `foreign_institutional` | 205299 | 1195 | 317 | 0.47 | 커버리지 87/200 — 값 보유 338종목 · 단변량 IC +0.0045~+0.0082(t<0.7) = 무정보 실측 |
| CLOSED | `ownership` | 10240 | 1104 | 28 | 0.425 | 이력 9일 — 소스 미축적 |
| CLOSED | `sns_post_features` | 30321 | 761 | 254 | 0.3 | 위와 동일 원천의 피처 테이블 |
| CLOSED | `sns_posts` | 685288 | 767 | 1098 | 0.3 | 커버리지 22/200 · 이력 190일 — CG73/CG60 |
| CLOSED | `news_events` | 17697 | 638 | 219 | 0.23 | 커버리지 15/200 · 이력 192일 — CG73/CG60 |
| CLOSED | `minute_bars` | 1315951 | 474 | 27 | 0.2 | XR26 미수리(30봉 꼬리) — CG129/CG101 |
| CLOSED | `news_event_extraction` | 5704 | 396 | 21 | 0.16 | 이력 4일 — 신설 |
| CLOSED | `stock_sentiment` | 1054 | 350 | 20 | 0.13 | 이력 3일 — 신설 |
| WIRED | `market_data` | 3273790 | 3985 | 957 | 1.0 |  |
| WIRED | `ml_predictions` | 156438 | 4355 | 41 | 1.0 |  |
| WIRED | `stock_prices` | 3202013 | 3985 | 957 | 1.0 |  |
| WIRED | `supply_market_features` | 1254407 | 3963 | 361 | 1.0 |  |
| WIRED | `disclosures` | 232790 | 3084 | 469 | 0.955 |  |
| WIRED | `event_features` | 237699 | 2718 | 350 | 0.955 |  |
| WIRED | `event_rolling_features` | 850580 | 2718 | 317 | 0.955 |  |
| WIRED | `financial_ratio_features` | 891720 | 2589 | 361 | 0.95 |  |
| WIRED | `financial_statements` | 12948 | 2618 | 3 | 0.95 |  |
| STATIC | `stock_themes` | 1647 |  |  | 0.59 |  |
| STATIC | `institutional_ownership` | 1296 | 1296 | 1 | 0.44 |  |
| STATIC | `news_stock_mentions` | 13458 | 194 | 2 | 0.11 |  |
| STATIC | `trader_fills` | 64 |  |  | 0.045 |  |
| STATIC | `position_theses` | 2 | 2 | 1 | 0.0 |  |
| MARKET_LEVEL | `dq_runner_claim` | 5808 |  |  |  |  |
| MARKET_LEVEL | `economic_events` | 318 |  |  |  |  |
| MARKET_LEVEL | `feature_coverage` | 209 |  |  |  |  |
| MARKET_LEVEL | `futures_options` | 127 |  |  |  |  |
| MARKET_LEVEL | `index_daily` | 936 |  |  |  |  |
| MARKET_LEVEL | `krx_derivatives` | 3856 |  |  |  |  |
| MARKET_LEVEL | `krx_program_trading` | 260 |  |  |  |  |
| MARKET_LEVEL | `krx_trading` | 504 |  |  |  |  |
| MARKET_LEVEL | `macro_features` | 361 |  |  |  |  |
| MARKET_LEVEL | `macro_indicators` | 47127 |  |  |  |  |
| MARKET_LEVEL | `news_analysis` | 5088 |  |  |  |  |
| MARKET_LEVEL | `news_stock_match_failures` | 165 |  |  |  |  |
| MARKET_LEVEL | `strategy_config` | 6 |  |  |  |  |
| MARKET_LEVEL | `strategy_runs` | 90 |  |  |  |  |
| MARKET_LEVEL | `theme_daily` | 1280 |  |  |  |  |
| MARKET_LEVEL | `theme_index_daily` | 19060 |  |  |  |  |
| MARKET_LEVEL | `themes` | 20 |  |  |  |  |
| MARKET_LEVEL | `thesis_evidence` | 2 |  |  |  |  |
| MARKET_LEVEL | `thesis_verdicts` | 36 |  |  |  |  |
| MARKET_LEVEL | `us_market_data` | 226 |  |  |  |  |

판정 뜻: WIRED=이미 피처 배선 · CLOSED=실측 무정보/부분커버 확정 · MARKET_LEVEL=종목축 없음(횡단면 입력 불가) · STATIC=종목상수/메타 · BLOCKED=게이트 미달 · NEW_CANDIDATE=피처 배선 실험 등록 대상
