from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS_DIR = ROOT / "secrets"
TOKEN_PATH = SECRETS_DIR / "token.json"
CLIENT_SECRET_PATH = SECRETS_DIR / "client_secret.json"
DATA_DIR = ROOT / "data"
LOG_DIR = ROOT / "logs"


def ensure_project_dirs() -> None:
    for path in [
        SECRETS_DIR,
        DATA_DIR,
        LOG_DIR,
        ROOT / "reports",
        ROOT / "content" / "generated",
        ROOT / "content" / "ready" / "shorts",
        ROOT / "content" / "ready" / "videos",
        ROOT / "content" / "uploaded",
        ROOT / "content" / "failed",
    ]:
        path.mkdir(parents=True, exist_ok=True)
