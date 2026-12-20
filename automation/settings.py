from dataclasses import dataclass, field
from os import getenv
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Endpoint:
    base_url: str
    model: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    database: Path = Path("data/pitay.sqlite3")
    operator_token: str = field(default="", repr=False)
    openclaw: Endpoint | None = None
    hermes: Endpoint | None = None

    def __post_init__(self):
        if (self.openclaw is None) != (self.hermes is None):
            raise ValueError("Both OpenClaw and Hermes endpoints must be configured for live mode.")
        if self.openclaw and not self.operator_token:
            raise ValueError("Set PITAY_OPERATOR_TOKEN for live mode.")

    @classmethod
    def from_env(cls):
        def read_endpoint(prefix: str, url: str, model: str):
            token = getenv(f"{prefix}_TOKEN", "")
            if not token:
                return None
            return Endpoint(getenv(f"{prefix}_BASE_URL", url), getenv(f"{prefix}_MODEL", model), token)

        return cls(
            database=Path(getenv("PITAY_DATABASE", "data/pitay.sqlite3")),
            operator_token=getenv("PITAY_OPERATOR_TOKEN", ""),
            openclaw=read_endpoint("OPENCLAW", "http://127.0.0.1:18789/v1", "openclaw/pitay-intake"),
            hermes=read_endpoint("HERMES", "http://127.0.0.1:8642/v1", "hermes-agent"),
        )
