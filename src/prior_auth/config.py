"""Settings from the environment or a local .env file."""
import os
from pathlib import Path

DEFAULT_MODEL = "claude-sonnet-5-5"


def model() -> str:
    return os.environ.get("CLAUDE_MODEL", DEFAULT_MODEL)


def load_dotenv(path: str | Path = ".env") -> None:
    path = Path(path)
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))
