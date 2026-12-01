import os
from dotenv import load_dotenv

load_dotenv()


def _flag(name: str, default: str = "off") -> bool:
    """환경변수 불리언. 기본값을 명시해 무회귀 배포가 가능하게 한다."""
    return os.getenv(name, default).strip().lower() in ("1", "true", "on", "yes")


class Config:
    POSTGRES_HOST = os.getenv("POSTGRES_HOST", "localhost")
    POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
    POSTGRES_DB = os.getenv("POSTGRES_DB", "stock_trading")
    POSTGRES_USER = os.getenv("POSTGRES_USER", "stock_user")
    POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")

    NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
    NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")

    REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")

    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    MODEL_VERSION = os.getenv("ML_MODEL_VERSION", "v1.0")
    # 단일 챔피언 계약: 모든 소비자(스크리너/백테스터/예측기)가 champion/ 사용.
    # saved_models/ 는 2026-08 제거됨 (버전별 실험 산출물 보존 정책 폐기).
    MODEL_PATH = "/app/app/models/champion"
    RETRAIN_INTERVAL_DAYS = int(os.getenv("ML_RETRAIN_INTERVAL_DAYS", "7"))
    # CG628: 서비스 내 주간 재학습은 기본 비활성. 서비스는 추론 전용이고,
    # 재학습은 wf_wave/wf_label_sweep 후보 파이프라인 + champion_promote 로만 한다.
    # (서비스 재학습은 3,985종목×226일 단일분할 ≈60시간 = 다중폴드 OOS 검증 없음)
    SERVICE_RETRAIN = _flag("ML_SERVICE_RETRAIN", "off")
    PREDICTION_CONFIDENCE_THRESHOLD = 0.0
