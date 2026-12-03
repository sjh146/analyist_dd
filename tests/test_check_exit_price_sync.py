"""R59 판정기 회귀 테스트 — '정정 0행'의 두 얼굴(정상 vs 미연결)을 로그로 구분한다."""
import os
import subprocess
import sys
import tempfile

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "scripts", "check_exit_price_sync.py")


def run(log_text):
    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as fh:
        fh.write(log_text)
        path = fh.name
    try:
        env = dict(os.environ, SYNC_EXIT_LOG=path, WINDOW_DAYS="3")
        p = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, env=env)
        return p.returncode, p.stdout.strip().splitlines()
    finally:
        os.unlink(path)


def _log(*blocks):
    return "\n".join(blocks) + "\n"


def test_clean_run_is_zero():
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    rc, out = run(_log(
        f"[{today} 15:47:01] sync_exit_prices 시작 (cwd=/x)",
        '  health: {"ok": true, "connected": true}',
        "fixed 0 of 7\r",
        "  rc=0",
    ))
    assert rc == 0
    assert out[-1] == "0", out


def test_error_block_counts_one():
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    rc, out = run(_log(
        f"[{today} 15:19:53] sync_exit_prices 시작 (cwd=/x)",
        '  health: {"ok": true, "connected": true}',
        "fixed 0 of 6\r",
        "  rc=0",
        f"[{today} 15:47:01] sync_exit_prices 시작 (cwd=/x)",
        "  health: NO_RESPONSE",
        "fixed 0 of 6\r",
        "  rc=0",
        '  WARN: 브로커 미연결 — 정정이 누락됐을 수 있다(16:20 재시도가 커버).',
        "  ERROR: 미연결 + 정정 0행 — 저널 청산가가 트리거가로 남아 있다.",
    ))
    assert rc == 0
    assert out[-1] == "1", out  # ERROR 블록 하나만 나쁨(중복 카운트 금지)


def test_missing_log_is_unmeasurable():
    env = dict(os.environ, SYNC_EXIT_LOG="/nonexistent/x.log")
    p = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, env=env)
    assert p.returncode == 1
    assert "측정 불가" in p.stdout
