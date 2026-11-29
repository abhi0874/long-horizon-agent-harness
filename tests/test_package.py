import subprocess
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path

import long_horizon_agent_harness


def test_installed_package_imports_in_isolated_mode(tmp_path: Path) -> None:
    completed = subprocess.run(
        [sys.executable, "-I", "-c", "import long_horizon_agent_harness"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert completed.stdout == completed.stderr == ""
    assert list(tmp_path.iterdir()) == []


def test_installed_version_matches_project_metadata() -> None:
    project_file = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = tomllib.loads(project_file.read_text(encoding="utf-8"))["project"]
    installed = distribution(project["name"])

    assert installed.metadata["Name"] == project["name"]
    assert (
        long_horizon_agent_harness.__version__
        == installed.version
        == project["version"]
    )
