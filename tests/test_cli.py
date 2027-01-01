import subprocess
import sys

from gzctf_mcp import __version__


def test_cli_help_version_and_transport_validation():
    for args, expected in [
        (["--help"], "--transport"),
        (["--version"], f"gzctf-mcp-nax {__version__}"),
    ]:
        result = subprocess.run(
            [sys.executable, "-m", "gzctf_mcp", *args], capture_output=True, text=True, check=True
        )
        assert expected in result.stdout and not result.stderr
    result = subprocess.run(
        [sys.executable, "-m", "gzctf_mcp", "--transport", "http"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2 and not result.stdout


def test_cli_missing_env_file_is_stderr_error(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "gzctf_mcp", "--env-file", str(tmp_path / "absent")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2 and not result.stdout
    assert "existing file" in result.stderr


def test_invalid_profile_is_rejected_before_startup():
    result = subprocess.run(
        [sys.executable, "-m", "gzctf_mcp", "--profile", "invalid"],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    assert result.returncode == 2 and not result.stdout
    assert "--profile" in result.stderr and "invalid" in result.stderr
