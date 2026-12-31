import os
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
DATA = Path(os.getenv("ARIA_DATA_DIR", BACKEND / "data"))


def _load_env_file() -> None:
    path = BACKEND / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env_file()


def database_url() -> str:
    DATA.mkdir(parents=True, exist_ok=True)
    url = os.getenv("DATABASE_URL")
    if not url:
        return f"sqlite:///{(DATA / 'aria.db').as_posix()}"
    # Hosts hand out postgres:// or postgresql://; SQLAlchemy needs the driver named.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def ai_settings() -> dict:
    return {
        "provider": os.getenv("AI_PROVIDER", "offline").lower(),
        "key": os.getenv("AI_API_KEY", ""),
        "model": os.getenv("AI_MODEL", ""),
        "base_url": os.getenv("AI_BASE_URL", ""),
    }


COOKIE_SECURE = os.getenv("COOKIE_SECURE") == "1"
