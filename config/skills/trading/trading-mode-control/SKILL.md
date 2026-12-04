---
name: trading-mode-control
description: "Use when switching a trader live↔dry-run↔halt."
---

# 라이브 트레이딩 모드 제어 (live ↔ dry-run ↔ halt)

실돈이 나가는 시스템에서 "모의로 바꿨다/멈췄다"는 말은 **검증 없이는 사실이 아니다.**
모드 변경은 ① 실행 인자 확인 ② 변경 ③ 재기동 ④ 저널·브로커 양쪽 증거 확인의 4단계로 한다.

## 1. 먼저 실행 인자를 읽는다 (config 를 믿지 않는다)

```bash
# 실행 중 프로세스의 실제 커맨드라인 (config 파일은 그 일부일 뿐이다)
powershell.exe -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \"ProcessId=<PID>\").CommandLine"
```

- 플래그가 config 를 이기는 구조가 흔하다: `--live` 가 있으면 config 의 `dry_run: true` 는 무시된다.
  런처(`loop_start_bg.bat`·스케줄러·systemd unit)가 어떤 인자를 넘기는지가 진짜 모드다.
- 그래서 **모드 전환은 config 편집이 아니라 런처 인자 편집 + 재기동**이다. config 만 고치고 보고하면
  다음 날 실주문이 나가고, 사용자는 그걸로 손실을 본다.
- 감독 프로세스가 죽은 루프를 **같은 인자로 재기동**한다면 루프만 죽여도 모드는 안 바뀐다 —
  반드시 런처를 고친 뒤 재기동한다.

## 2. 실포지션이 있을 때의 안전한 정지 (진입만 끊는다)

청산 경로를 끊으면 보유가 방치된다. 손절·목표·시간청산은 살려 두고 **신규 진입만** 막는다.

- 1순위: 설정으로 진입 상한을 0 으로 (`daily_max_trades=0`, `r2_max_entries_per_day=0`) → 재기동.
  로그에서 `daily trade count N >= max 0` 류의 차단 사유로 확인한다.
- 2순위: 파일 기반 halt(`kill_switch.txt`). 단 **청산까지 수행하는 kill switch 인지 먼저 확인**하고,
  청산형이면 보유가 있을 때는 쓰지 않는다.
- **halt 파일이 저장소 루트에 남아 있으면 엔진 테스트가 통째로 red 다.** halt 파일을 읽는 엔진은 테스트
  안에서도 진입 계획을 전부 `None` 으로 만들어 `plan.qty` 접근에서 `AttributeError` 로 죽는다 — 커밋 하나
  전후로 8건이 갑자기 실패하면 로직 회귀가 아니라 halt 상태를 먼저 의심한다. 판정: 저장소 루트의 halt 파일
  존재 확인 → 있으면 `journal/archive/` 등으로 **옮겨 보관**(기록은 남긴다) → 스위트 재실행 → 초록이면 원인 확정.
  정지가 계속돼야 하는 상황이면 halt 는 태스크 비활성화·프로세스 종료로 이미 보장되므로, 파일을 지우는 것이
  아니라 옮기는 것으로 충분하다.
- 보유 0 을 확인한 뒤에야 런처를 `--dry-run` 으로 바꾼다. 보유 중에 dry-run 으로 내리면
  청산 주문이 시뮬레이션되어 실포지션이 시장에 남는다 — 이 순서를 뒤집는 것이 가장 위험하다.

## 3. 전환이 실제로 적용됐는지 검증 (양쪽 증거)

```python
# 저널: 오늘 행의 주문 응답 — dry_run 이면 order_no=0, message 에 '접수되었습니다' 가 없다
import sqlite3, json
c = sqlite3.connect(r"C:\Users\jhshi\trader-agent\journal\trade_journal.sqlite3"); c.row_factory = sqlite3.Row
for r in c.execute("select code, qty, price, order_resp_json from trades where date(ts)=date('now','localtime')"):
    print(r["code"], json.loads(r["order_resp_json"] or "{}"))
```

```bash
curl -s --noproxy '*' http://127.0.0.1:8100/positions   # 브로커 보유
curl -s --noproxy '*' http://127.0.0.1:8100/balance     # equity·현금
```

판정 규칙
- **저널 행 존재 ≠ 주문 발생**과 **주문 발생 ≠ 체결**을 구분한다: ①행만 있음(dry-run/거부) ②주문 접수·미체결
  ③체결(브로커 보유·현금 감소). ②③은 실주문이다.
- `equity` 변화는 체결·수수료의 결과다. 어제 마감 equity 스냅샷(`objective_state.json` 의 `equity_krw`)과
  비교하면 그날 실손익이 나온다 — 손익을 물으면 이 델타를 먼저 계산하고, 저널 실현 합계와 **차이를 설명**한다.
- 차이가 나면 대개 **저널-브로커 불일치**다(브로커는 청산됐는데 저널 행이 `exit_ts NULL`). 그 행을
  브로커 체결(수량·평균단가)로 마감 보정하고, 미청산 행 수 대 브로커 보유 수를 정기 점검 항목에 넣는다.

## 4. 장중 급락 국면의 halt 판단

모드를 "정지"로 내릴지는 전략 파라미터가 아니라 **시장 방향**으로 판단한다(사용자 기준: 지수가 장중에
꺾이면 그날 단타 신규 진입은 하지 않는다).

- 전일 대비 등락만 보지 말고 **당일 시가 대비 이탈**을 같이 본다 — 지수가 시가 +0.2% 로 열고 고점을 찍은
  뒤 -1%대로 미는 날이 정확히 진입 손실 구간이다. 지수 vs 대형주(코스피) 디커플링도 같이 본다.
- 게이트는 **신규 진입에만** 걸고 청산·보유 관리는 그대로 둔다. 데이터가 없거나 낡으면 fail-open 하고
  그 사실을 로그·보고에 남긴다(무단 차단으로 매매가 0 이 되는 것도 사고다).
- 이 판단을 프롬프트·수동 판단으로 두지 말고 **상태 파일/게이트 코드**로 만든다(1분 주기 지수 스냅샷 →
  엔진이 읽고 차단 사유를 남김). 수동 판단은 다음 날 재발한다.

## 5. 보고 형식

모드·손익을 보고할 때는 **숫자와 증거를 함께**: 현재 모드(플래그 근거) · 오늘 실현/평가 · equity 델타
· 보유 종목 · 차단 사유 로그 1줄 · 남은 조치. "모의로 돌고 있습니다"만 쓰고 끝내지 않는다.
