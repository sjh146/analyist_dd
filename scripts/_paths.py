"""경로 해석 — 윈도우(WSL)와 리눅스 어디서든 같은 코드가 돌도록.

우선순위: TRADER_HOME 환경변수 → /mnt/c/Users/jhshi/trader-agent(WSL) → ~/trader-agent
"""
from __future__ import annotations

import os
from pathlib import Path

WSL_HOME = Path("/mnt/c/Users/jhshi/trader-agent")
LINUX_HOME = Path.home() / "trader-agent"


def trader_home() -> Path:
    env = os.getenv("TRADER_HOME")
    if env:
        return Path(env)
    if WSL_HOME.exists():
        return WSL_HOME
    return LINUX_HOME


def journal_path() -> Path:
    env = os.getenv("TRADER_JOURNAL")
    if env:
        return Path(env)
    return trader_home() / "journal" / "trade_journal.sqlite3"


def signal_path(tier: str = "strict") -> Path:
    name = "breakout_signals_rt.jsonl" if tier == "strict" else "breakout_near_rt.jsonl"
    return trader_home() / name
