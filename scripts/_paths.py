"""저장소 경로 해석 — 하드코딩된 ``/home/jhshi/analyist_dd`` 를 대체한다.

두 계열의 경로 해석을 함께 제공한다(2026-12-05 병합).

A) 저장소(analyist_dd) 내부 경로 — ``proj()`` / ``proj_dir()``
  * ``PROJ_DIR`` 환경변수가 있으면 그것을 쓴다(다른 머신·다른 체크아웃).
  * 없으면 이 파일의 위치에서 저장소 루트를 유도한다(``scripts/`` 의 부모).
  * 그 둘로도 안 되면 옛 운영 경로로 폴백한다(기존 크론이 깨지지 않게).

B) 라이브 트레이더 경로 — ``trader_home()`` / ``journal_path()`` / ``signal_path()``
  * 우선순위: TRADER_HOME → /mnt/c/Users/jhshi/trader-agent(WSL) → ~/trader-agent

왜 합쳤나(실측 2026-12-05 21:49): b668e52 가 이 파일을 B 전용 내용으로 덮어써
``from _paths import proj, proj_dir`` 를 쓰는 스크립트 30여 개와 researcher_cycle 이
ImportError 로 전부 죽었다. 두 계열은 이름이 겹치지 않으므로 한 파일에 두면 된다.

사용
    from _paths import proj, proj_dir
    FEED = proj("data", "feed", "screener_latest.json")
    os.chdir(proj_dir())

주의: 컨테이너 안에서는 ``/app`` 이 루트라 이 모듈을 쓰지 않는다(서비스 코드는 자체
설정을 따른다). 호스트 스크립트·크론 래퍼 전용이다.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Union

_LEGACY = "/home/jhshi/analyist_dd"

WSL_HOME = Path("/mnt/c/Users/jhshi/trader-agent")
LINUX_HOME = Path.home() / "trader-agent"


def proj_dir() -> str:
    """저장소 루트 절대경로."""
    override = os.environ.get("PROJ_DIR", "").strip()
    if override:
        return os.path.abspath(override)
    derived = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.path.isdir(os.path.join(derived, "scripts")):
        return derived
    return _LEGACY


def proj(*parts: Union[str, os.PathLike]) -> str:
    """저장소 루트 기준 경로."""
    return os.path.join(proj_dir(), *(os.fspath(p) for p in parts))


def trader_home() -> Path:
    """라이브 트레이더 홈."""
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
