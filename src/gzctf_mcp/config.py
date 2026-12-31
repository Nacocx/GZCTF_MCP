import os
import re
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

AUTH_TRANSPORT_ERROR = "Use HTTPS for credentials and authenticated requests outside loopback"


def normalize_origin(value: str) -> str:
    value = value.strip()
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme in ("http", "https")
            and parsed.hostname
            and parsed.username is None
            and parsed.path in ("", "/")
            and not re.search(r"[\\?#\s\x00-\x1f\x7f]", value)
            and parsed.port != 0
        ):
            # Normalize the scheme before HTTPX applies default-port rules.
            url = httpx.URL(parsed.geturl())
            if url.host and not url.userinfo:
                return str(url).rstrip("/")
    except (ValueError, httpx.InvalidURL):
        pass
    raise ValueError("Provide an HTTP(S) site origin without credentials, path or query")


def transport_url(origin: str) -> httpx.URL:
    url = httpx.URL(origin)
    if url.scheme == "http" and url.host == "localhost":
        return url.copy_with(host="127.0.0.1")
    return url


def allows_auth(url: httpx.URL) -> bool:
    if url.scheme == "https":
        return True
    try:
        return url.scheme == "http" and ip_address(url.host).is_loopback
    except ValueError:
        return False


def default_wsrx_binary():
    source_root = Path(__file__).resolve().parents[2]
    name = "wsrx.exe" if os.name == "nt" else "wsrx"
    local = source_root / ".tools" / "wsrx" / "0.6.2" / name
    if (source_root / "pyproject.toml").is_file() and local.is_file():
        return str(local)
    return ""


@dataclass
class Settings:
    base_url: str = "http://localhost:8080"
    workspace: Path = field(default_factory=Path.cwd)
    admin_cookie: str = field(default="", repr=False)
    player_cookie: str = field(default="", repr=False)
    admin_username: str = field(default="", repr=False)
    admin_password: str = field(default="", repr=False)
    player_username: str = field(default="", repr=False)
    player_password: str = field(default="", repr=False)
    wsrx_binary: str = field(default_factory=default_wsrx_binary)
    wsrx_sha256: str = ""
    max_tunnels: int = 8
    timeout: float = 30
    max_file_bytes: int = 100 * 1024 * 1024
    platform_version: str | None = None
    source_commit: str | None = None

    def __post_init__(self):
        self.base_url = normalize_origin(self.base_url)
        self.validate_credentials()
        if self.timeout <= 0 or self.max_file_bytes <= 0:
            raise ValueError("Timeout and file size limit must be positive")
        if not 1 <= self.max_tunnels <= 32:
            raise ValueError("GZCTF_MAX_TUNNELS must be between 1 and 32")
        if self.platform_version and not re.fullmatch(
            r"v?\d+\.\d+\.\d+(?:\.\d+)?", self.platform_version
        ):
            raise ValueError("GZCTF_PLATFORM_VERSION must be a release version such as 1.10.2")
        if self.source_commit and not re.fullmatch(r"[a-fA-F0-9]{7,40}", self.source_commit):
            raise ValueError("GZCTF_SOURCE_COMMIT must be a Git commit hash")
        self.workspace = self.workspace.expanduser().resolve(strict=True)
        if not self.workspace.is_dir():
            raise ValueError("GZCTF_WORKSPACE must be a directory")

    def validate_credentials(self):
        if not allows_auth(transport_url(self.base_url)) and any(
            getattr(self, f"{role}_{key}")
            for role in ("admin", "player")
            for key in ("cookie", "username", "password")
        ):
            raise ValueError(AUTH_TRANSPORT_ERROR)

    @classmethod
    def from_env(cls):
        # Explicit path prevents accidental discovery of a parent project's secrets.
        if path := os.getenv("GZCTF_ENV_FILE"):
            load_dotenv(path, override=False)
        return cls(
            base_url=os.getenv("GZCTF_BASE_URL", "http://localhost:8080"),
            workspace=Path(os.getenv("GZCTF_WORKSPACE", ".")),
            admin_cookie=os.getenv("GZCTF_ADMIN_COOKIE", ""),
            player_cookie=os.getenv("GZCTF_PLAYER_COOKIE", ""),
            admin_username=os.getenv("GZCTF_ADMIN_USERNAME", ""),
            admin_password=os.getenv("GZCTF_ADMIN_PASSWORD", ""),
            player_username=os.getenv("GZCTF_PLAYER_USERNAME", ""),
            player_password=os.getenv("GZCTF_PLAYER_PASSWORD", ""),
            wsrx_binary=os.getenv("GZCTF_WSRX_BINARY") or default_wsrx_binary(),
            wsrx_sha256=os.getenv("GZCTF_WSRX_SHA256", ""),
            max_tunnels=int(os.getenv("GZCTF_MAX_TUNNELS", "8")),
            timeout=float(os.getenv("GZCTF_TIMEOUT", "30")),
            max_file_bytes=int(os.getenv("GZCTF_MAX_FILE_BYTES", str(100 * 1024 * 1024))),
            platform_version=os.getenv("GZCTF_PLATFORM_VERSION") or None,
            source_commit=os.getenv("GZCTF_SOURCE_COMMIT") or None,
        )
