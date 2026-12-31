"""Generate local-only Docker fixture secrets without printing them."""

import argparse
from pathlib import Path
from secrets import token_urlsafe

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--compat", choices=["1.10.2", "1.9.0", "1.6.0"])
version = parser.parse_args().compat
root = Path(__file__).resolve().parents[1]
folder = root / ".local-test"
folder.mkdir(mode=0o700, exist_ok=True)
if version:
    folder /= f"compat-{version}"
    folder.mkdir(mode=0o700, exist_ok=True)
path = folder / "compose.env"
if not path.exists():
    values = {
        name: "Mcp1-" + token_urlsafe(24)
        for name in ("DB_PASSWORD", "XOR_KEY", "ADMIN_PASSWORD", "PLAYER_PASSWORD")
    }
    if version == "1.9.0":
        values.update(
            COMPAT_PORT="18084",
            COMPAT_IMAGE="gztime/gzctf@sha256:"
            "a87b286f0807cf29d04305a5e2e9b1f8dc0bb660ff98d3e1bf7e032bc969e2fc",
        )
    elif version == "1.6.0":
        values.update(
            COMPAT_PORT="18085",
            COMPAT_IMAGE="gztime/gzctf@sha256:"
            "6d52818ff64cd2f8f36bf49fdc5bd8f81ece4726d727c2110deb226d5ca1acfc",
        )
    with path.open("x") as file:
        path.chmod(0o600)
        file.write("".join(f"{key}={value}\n" for key, value in values.items()))
print(f"Local fixture configuration is ready ({path.relative_to(root)}).")
