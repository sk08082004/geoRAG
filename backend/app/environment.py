import os
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ENV_PATH = BACKEND_DIR / ".env"


def resolve_env_path(env_file: str | os.PathLike[str] | None = None) -> Path:
    selected_file = os.fspath(env_file) if env_file else ".env"
    path = Path(selected_file).expanduser()
    if not path.is_absolute():
        path = BACKEND_DIR / path
    return path.resolve()


ENV_PATH = resolve_env_path(os.environ.get("ENV_FILE"))


def load_environment() -> Path:
    load_dotenv(dotenv_path=ENV_PATH, override=False)
    return ENV_PATH


def get_database_url() -> str | None:
    load_environment()
    return os.getenv("DATABASE_URL")
