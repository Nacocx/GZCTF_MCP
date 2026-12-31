import httpx
import pytest
import pytest_asyncio

from gzctf_mcp.client import Client
from gzctf_mcp.config import Settings
from gzctf_mcp.server import create_server


@pytest.fixture
def private_home(monkeypatch, tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return home


@pytest.fixture
def settings(tmp_path, private_home):
    return Settings(
        base_url="https://ctf.test",
        workspace=tmp_path,
        admin_cookie="admin-session=secret-a",
        player_cookie="player-session=secret-p",
    )


@pytest_asyncio.fixture
async def harness(settings):
    clients = []

    def make(handler):
        client = Client(settings, transport=httpx.MockTransport(handler))
        clients.append(client)
        return create_server(settings, client), client

    yield make
    for client in clients:
        await client.close()
