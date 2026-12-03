"""Small, explicit .env configuration without shell evaluation or dependencies."""

import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .i18n import SUPPORTED_LANGUAGES, resolve_locale


class ConfigError(ValueError):
    """A configuration error whose message must not contain credential values."""


def _credential(value: str, setting: str) -> None:
    if not value.strip():
        raise ConfigError(f"Set {setting} in .env")
    if value != value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ConfigError(
            f"{setting} contains whitespace or control characters; copy only the token value"
        )


def load_env(path: Path = Path(".env")) -> dict[str, str]:
    values: dict[str, str] = {}
    if path.is_file():
        for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                raise ConfigError(f"{path.name}:{number}: expected KEY=value")
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                raise ConfigError(f"{path.name}:{number}: invalid setting name")
            if value[:1] in ("'", '"'):
                if len(value) < 2 or value[-1] != value[0]:
                    raise ConfigError(f"{path.name}:{number}: unclosed quote")
                value = value[1:-1]
            values[key] = value
    values.update(os.environ)
    return values


def _ids(value: str, setting: str) -> tuple[str, ...]:
    ids = tuple(dict.fromkeys(x.strip() for x in value.split(",") if x.strip()))
    if len(ids) > 100 or any(not re.fullmatch(r"[0-9]{17,20}", x) for x in ids):
        raise ConfigError(f"{setting} must contain at most 100 comma-separated Discord IDs")
    return ids


def _url(value: str, setting: str, *, local_http: bool = False) -> str:
    try:
        parts = urlsplit(value)
        valid = parts.scheme == "https" or (
            local_http
            and parts.scheme == "http"
            and parts.hostname in ("localhost", "127.0.0.1", "::1", "host.docker.internal")
        )
        _ = parts.port
    except ValueError:
        raise ConfigError(f"{setting} is not a valid URL") from None
    if (
        not valid
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ConfigError(
            f"{setting} must be HTTPS (local Ollama may use HTTP), with no credentials or query"
        )
    return value.rstrip("/")


@dataclass(frozen=True, repr=False)
class Config:
    source: str = "tracker"
    username: str = "thsottiaux"
    x_bearer_token: str = ""
    x_user_id: str = ""
    x_field_style: str = "post"
    discord_bot_token: str = ""
    discord_channel_id: str = ""
    mention_user_ids: tuple[str, ...] = ()
    mention_role_ids: tuple[str, ...] = ()
    translation_provider: str = "mymemory"
    default_language: str = "en"
    deepl_api_key: str = ""
    deepl_api_url: str = "https://api-free.deepl.com"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""
    poll_seconds: int = 60
    data_dir: Path = Path("data")
    project_url: str = "https://riyo.me"
    keywords: tuple[str, ...] = ("reset",)

    @property
    def user_agent(self) -> str:
        return f"tibot/1.0 (+{self.project_url})"

    @property
    def source_key(self) -> str:
        return f"{self.source}:{self.username.casefold()}:{self.discord_channel_id}"

    @classmethod
    def from_env(cls, path: Path = Path(".env")) -> "Config":
        env = load_env(path)
        default_language = resolve_locale(env.get("DEFAULT_LANGUAGE", "en"))
        if default_language is None:
            raise ConfigError("DEFAULT_LANGUAGE must be one of: " + ", ".join(SUPPORTED_LANGUAGES))
        try:
            poll = int(env.get("POLL_SECONDS", "60"))
        except ValueError:
            raise ConfigError("POLL_SECONDS must be a whole number") from None
        deepl_key = env.get("DEEPL_API_KEY", "")
        deepl_url = env.get("DEEPL_API_URL", "") or (
            "https://api-free.deepl.com"
            if not deepl_key or deepl_key.endswith(":fx")
            else "https://api.deepl.com"
        )
        config = cls(
            source=env.get("SOURCE", "tracker").lower(),
            username=env.get("X_USERNAME", "thsottiaux").lstrip("@"),
            x_bearer_token=env.get("X_BEARER_TOKEN", ""),
            x_user_id=env.get("X_USER_ID", ""),
            x_field_style=env.get("X_FIELD_STYLE", "post").lower(),
            discord_bot_token=env.get("DISCORD_BOT_TOKEN", ""),
            discord_channel_id=env.get("DISCORD_CHANNEL_ID", ""),
            mention_user_ids=_ids(env.get("MENTION_USER_IDS", ""), "MENTION_USER_IDS"),
            mention_role_ids=_ids(env.get("MENTION_ROLE_IDS", ""), "MENTION_ROLE_IDS"),
            translation_provider=env.get("TRANSLATION_PROVIDER", "mymemory").lower(),
            default_language=default_language,
            deepl_api_key=deepl_key,
            deepl_api_url=deepl_url.rstrip("/"),
            ollama_url=env.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_model=env.get("OLLAMA_MODEL", ""),
            poll_seconds=poll,
            data_dir=Path(env.get("DATA_DIR", "data")),
            project_url=_url(env.get("PROJECT_URL", "https://riyo.me"), "PROJECT_URL"),
            keywords=tuple(
                dict.fromkeys(
                    x.strip().casefold()
                    for x in env.get("KEYWORDS", "reset").split(",")
                    if x.strip()
                )
            ),
        )
        if config.source not in ("x", "tracker"):
            raise ConfigError("SOURCE must be x or tracker")
        if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", config.username):
            raise ConfigError("X_USERNAME must be a valid X handle")
        if config.x_user_id and not re.fullmatch(r"[0-9]{1,20}", config.x_user_id):
            raise ConfigError("X_USER_ID must be a numeric X user ID")
        if config.x_field_style not in ("post", "tweet"):
            raise ConfigError("X_FIELD_STYLE must be post or tweet")
        if not 60 <= config.poll_seconds <= 86400:
            raise ConfigError("POLL_SECONDS must be between 60 and 86400")
        if (
            not config.keywords
            or len(config.keywords) > 20
            or any(len(x) > 100 for x in config.keywords)
        ):
            raise ConfigError("KEYWORDS needs 1–20 nonempty terms, at most 100 characters each")
        if config.translation_provider not in ("mymemory", "none", "deepl", "ollama"):
            raise ConfigError("TRANSLATION_PROVIDER must be mymemory, none, deepl or ollama")
        if config.deepl_api_url not in ("https://api-free.deepl.com", "https://api.deepl.com"):
            raise ConfigError("DEEPL_API_URL must be an official DeepL API endpoint")
        _url(config.ollama_url, "OLLAMA_URL", local_http=True)
        return config

    def validate(
        self,
        *,
        source: bool = False,
        discord: bool = False,
        translation: bool = False,
        gateway: bool = False,
    ) -> None:
        if source:
            if self.source == "x" and not self.x_bearer_token:
                raise ConfigError(
                    "Set X_BEARER_TOKEN for the official X API; SOURCE=tracker is the limited free feed"
                )
            if self.source == "tracker" and self.username.casefold() != "thsottiaux":
                raise ConfigError("SOURCE=tracker only supports @thsottiaux")
            if self.source == "x":
                _credential(self.x_bearer_token, "X_BEARER_TOKEN")
        if gateway:
            _credential(self.discord_bot_token, "DISCORD_BOT_TOKEN")
            if self.discord_channel_id and not re.fullmatch(
                r"[0-9]{17,20}", self.discord_channel_id
            ):
                raise ConfigError("DISCORD_CHANNEL_ID must be a channel ID or blank")
        if discord:
            _credential(self.discord_bot_token, "DISCORD_BOT_TOKEN")
            if not re.fullmatch(r"[0-9]{17,20}", self.discord_channel_id):
                raise ConfigError("Set DISCORD_CHANNEL_ID to the destination channel's numeric ID")
            if not self.mention_user_ids and not self.mention_role_ids:
                raise ConfigError(
                    "Set MENTION_USER_IDS or MENTION_ROLE_IDS for the reset notification"
                )
            mention_length = sum(len(x) + 5 for x in self.mention_user_ids + self.mention_role_ids)
            if mention_length > 1850:
                raise ConfigError("Too many mention IDs to fit in one Discord notification")
        if translation:
            if self.translation_provider == "deepl":
                _credential(self.deepl_api_key, "DEEPL_API_KEY")
            if self.translation_provider == "ollama" and not self.ollama_model:
                raise ConfigError("Set OLLAMA_MODEL to an installed local model")
