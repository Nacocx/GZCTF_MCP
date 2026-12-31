"""One stdio process owns a set of isolated GZCTF origins."""

import asyncio
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

import httpx

from .client import Client, GZCTFError, normalize_cookie
from .config import Settings
from .proxy import ProxyManager


def origin(value: str) -> str:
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
            url = httpx.URL(value)
            if url.host and not url.userinfo:
                return str(url).rstrip("/")
    except (ValueError, httpx.InvalidURL):
        pass
    raise GZCTFError("Provide an HTTP(S) site origin without credentials, path or query")


@dataclass
class Site:
    api: Client
    name: str = ""
    proxies: ProxyManager = field(init=False)

    def __post_init__(self):
        self.proxies = ProxyManager(self.api)

    def summary(self):
        return {
            "name": self.name or None,
            "baseUrl": self.api.settings.base_url,
            "adminConfigured": self.api.configured("admin"),
            "playerConfigured": self.api.configured("player"),
        }

    async def close(self):
        try:
            await self.proxies.close()
        finally:
            await self.api.close()


class Sites:
    def __init__(self, initial: Client, factory=Client):
        settings = initial.settings
        # Only inherit local policy, never another origin's credentials or metadata.
        self.defaults = Settings(
            workspace=settings.workspace,
            timeout=settings.timeout,
            max_file_bytes=settings.max_file_bytes,
            max_tunnels=settings.max_tunnels,
            wsrx_binary=settings.wsrx_binary,
        )
        self.factory = factory
        self.current = Site(initial, "default")
        self.entries = {origin(settings.base_url): self.current}
        self.gate = asyncio.Lock()
        self.inflight = 0
        self.idle = asyncio.Event()
        self.idle.set()

    @asynccontextmanager
    async def call(self, exclusive=False):
        # A multi-request operation must finish on the site where it started.
        # Ordinary calls can overlap. A waiting switch blocks new calls, not completions.
        if exclusive:
            async with self.gate:
                await self.idle.wait()
                yield
            return
        async with self.gate:
            self.inflight += 1
            self.idle.clear()
        try:
            yield
        finally:
            self.inflight -= 1
            if not self.inflight:
                self.idle.set()

    @property
    def active(self) -> Site:
        if self.current is None:
            raise GZCTFError("No active site. Use site_connect or site_switch first")
        return self.current

    def lookup(self, site):
        key = site.strip()
        for item in self.entries.values():
            if key and item.name == key:
                return item
        if "://" in key:
            match = self.entries.get(origin(key))
            if match:
                return match
        raise GZCTFError("Unknown site. Use site_list or site_connect first")

    def listing(self):
        return {
            "sites": [dict(s.summary(), active=s is self.current) for s in self.entries.values()]
        }

    def switch(self, site):
        self.current = self.lookup(site)
        return self.current.summary()

    async def remove(self, site):
        item = self.lookup(site)
        del self.entries[origin(item.api.settings.base_url)]
        if item is self.current:
            self.current = None
        await item.close()
        return {"removed": True, "baseUrl": item.api.settings.base_url}

    async def close(self):
        items = list(self.entries.values())
        self.entries.clear()
        self.current = None
        await asyncio.gather(*(item.close() for item in items))

    async def connect(self, base_url, name, role, username, password, cookie, challenge):
        key = origin(base_url)
        name = name.strip()
        if name and not re.fullmatch(r"[\w.-]{1,64}", name):
            raise GZCTFError(
                "Use a site name of 1-64 letters, digits, dots, underscores or hyphens"
            )
        old = self.entries.get(key)
        if name and any(s.name == name and s is not old for s in self.entries.values()):
            raise GZCTFError("That site name belongs to a different origin")
        username = username.strip()
        if bool(username) != bool(password) or (cookie and (username or password)):
            raise GZCTFError("Provide either a username and password together or one Cookie")
        if challenge and not password:
            raise GZCTFError("A CAPTCHA response requires username and password")
        if cookie and (
            not cookie.isascii() or not cookie.isprintable() or not normalize_cookie(cookie)
        ):
            raise GZCTFError("Invalid Cookie")
        if old and not (cookie or password):
            old.name = name or old.name
            self.current = old
            return old.summary()

        config = replace(self.defaults, base_url=key)
        setattr(config, f"{role}_cookie", cookie)
        setattr(config, f"{role}_username", username)
        setattr(config, f"{role}_password", password)
        candidate = self.factory(config)
        try:
            try:
                if cookie or password:
                    if password:
                        await candidate.login(role, challenge or None)
                    await candidate.verify_session(role)
                    candidate.authenticated.add(role)
                elif not isinstance(await candidate.request("public", "GET", "/api/config"), dict):
                    raise GZCTFError("Unexpected site response")
            except GZCTFError as exc:
                # The remote may reflect input in its error body. Never forward that body.
                if str(exc).startswith("Captcha required"):
                    raise GZCTFError(
                        "Captcha required. Retry site_connect with a valid challenge"
                    ) from None
                status = f" (HTTP {exc.http_status})" if exc.http_status else ""
                raise GZCTFError(
                    f"Site verification failed{status}. Check origin, role and login"
                ) from None
            finally:
                for suffix in ("username", "password", "cookie"):
                    setattr(config, f"{role}_{suffix}", "")

            if old:
                # Replace only this identity, after verification. Close the displaced
                # session along with the unused clients in the candidate below.
                await old.proxies.close_role(role)
                old.api.replace_session(role, candidate)
                old.name = name or old.name
                self.current = old
            else:
                self.current = self.entries[key] = Site(candidate, name)
                candidate = None
            return self.current.summary()
        finally:
            if candidate is not None:
                await candidate.close()
