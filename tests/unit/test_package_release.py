"""Packaging / release integrity — versions + wheel surface vs checkout drift."""

from __future__ import annotations

import ast
import tarfile
import tomllib
import zipfile
from email.parser import Parser
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

REPO = Path(__file__).resolve().parents[2]
# Every distribution under packages/ is release-aligned; apps/ version independently.
PACKAGE_DIRS = sorted(path.parent for path in (REPO / "packages").glob("*/pyproject.toml"))


def _project_metadata(pkg_dir: Path) -> dict:
    return tomllib.loads((pkg_dir / "pyproject.toml").read_text(encoding="utf-8"))["project"]


PACKAGES = {_project_metadata(path)["name"]: path for path in PACKAGE_DIRS}


def _pyproject_version(pkg_dir: Path) -> str:
    return _project_metadata(pkg_dir)["version"]


def _assert_dependency_floor(
    dependencies: list[str], dependency: str, release: str, owner: str
) -> None:
    current = Version(release)
    floor = Version(f"{current.major}.{current.minor}.0")
    requirements = [Requirement(value) for value in dependencies]
    matches = [
        req for req in requirements
        if canonicalize_name(req.name) == canonicalize_name(dependency)
        and req.marker is None
    ]
    assert len(matches) == 1, f"{owner}: expected one unconditional {dependency} dependency"
    req = matches[0]
    assert req.specifier.contains(current, prereleases=True) and any(
        spec.operator == ">=" and floor <= Version(spec.version) <= current
        for spec in req.specifier
    ), f"{owner}: {req} must require at least {dependency}>={floor} and accept {release}"


def test_publishable_package_versions_aligned() -> None:
    assert len({canonicalize_name(name) for name in PACKAGES}) == len(PACKAGE_DIRS), (
        "duplicate package distribution name"
    )
    versions = {name: _pyproject_version(path) for name, path in PACKAGES.items()}
    unique = set(versions.values())
    assert len(unique) == 1, f"publishable package versions diverge: {versions}"
    assert next(iter(unique)), "empty version"


def test_sibling_dependency_floors_match_release_line() -> None:
    """CLI/adapters must not accept stale cores from earlier release lines."""
    release = _pyproject_version(PACKAGES["mutiny-core"])
    for name, path in PACKAGES.items():
        if name != "mutiny-core":
            dependencies = _project_metadata(path)["dependencies"]
            _assert_dependency_floor(dependencies, "mutiny-core", release, name)
            if name == "mutiny-ai":
                _assert_dependency_floor(dependencies, "mutiny-openai-agents", release, name)


def test_runtime_version_matches_mutiny_core_metadata() -> None:
    from mutiny_core import __version__

    assert __version__ == _pyproject_version(PACKAGES["mutiny-core"])
    # Must not be a stale hardcode when metadata differs
    assert not __version__.startswith("0.0.0+"), (
        "mutiny_core.__version__ fell back to local placeholder; "
        "install workspace packages (uv sync) so importlib.metadata resolves"
    )


def test_built_wheels_contain_current_surface(tmp_path: Path) -> None:
    """Build wheels and assert the stale-PyPI failure class cannot hide."""
    import subprocess

    out = tmp_path / "dist"
    release = _pyproject_version(PACKAGES["mutiny-core"])
    wheels = {}
    for name, pkg in PACKAGES.items():
        target = out / name
        target.mkdir(parents=True)
        subprocess.run(
            ["uv", "build", "--out-dir", str(target), str(pkg)],
            check=True,
            cwd=REPO,
        )
        built = list(target.glob("*-py3-none-any.whl"))
        assert len(built) == 1, f"{name}: expected one pure Python wheel, found {built}"
        wheels[name] = built[0]
        with zipfile.ZipFile(built[0]) as z:
            names = set(z.namelist())
            metadata_path = next(n for n in names if n.endswith(".dist-info/METADATA"))
            metadata = Parser().parsestr(z.read(metadata_path).decode("utf-8"))
            assert canonicalize_name(metadata["Name"]) == canonicalize_name(name)
            assert metadata["Version"] == release, f"{name}: stale wheel version"
            if name != "mutiny-core":
                dependencies = metadata.get_all("Requires-Dist", [])
                _assert_dependency_floor(dependencies, "mutiny-core", release, name)
                if name == "mutiny-ai":
                    _assert_dependency_floor(dependencies, "mutiny-openai-agents", release, name)
                else:
                    assert f"{pkg.name}/adapter.py" in names, f"{name}: adapter missing from wheel"

    core_whl = wheels["mutiny-core"]
    openai_whl = wheels["mutiny-openai-agents"]
    cli_whl = wheels["mutiny-ai"]
    pydantic_whl = wheels["mutiny-pydantic-ai"]
    langgraph_whl = wheels["mutiny-langgraph"]
    anthropic_whl = wheels["mutiny-anthropic"]

    with zipfile.ZipFile(pydantic_whl) as z:
        names = set(z.namelist())
        assert "mutiny_pydantic_ai/adapter.py" in names
        metadata_path = next(n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = z.read(metadata_path).decode("utf-8")
        assert "Requires-Dist: pydantic-ai-slim" in metadata
        assert not any(n.startswith("mutiny_api/") for n in names)

    with zipfile.ZipFile(langgraph_whl) as z:
        names = set(z.namelist())
        assert "mutiny_langgraph/adapter.py" in names
        assert "mutiny_langgraph/extract.py" in names
        metadata_path = next(n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = z.read(metadata_path).decode("utf-8")
        assert "Provides-Extra: langgraph" in metadata
        assert not any(n.startswith("mutiny_api/") for n in names)

    with zipfile.ZipFile(anthropic_whl) as z:
        names = set(z.namelist())
        assert "mutiny_anthropic/adapter.py" in names
        metadata_path = next(n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = z.read(metadata_path).decode("utf-8")
        assert "Provides-Extra: anthropic" in metadata

    with zipfile.ZipFile(core_whl) as z:
        names = set(z.namelist())
        assert "mutiny_core/redact.py" in names
        assert not any("__pycache__" in n for n in names)
        assert not any(n.endswith(".pyc") for n in names)

    with zipfile.ZipFile(cli_whl) as z:
        names = set(z.namelist())
        assert "mutiny_cli/db_cmd.py" in names
        assert "mutiny_cli/run_cmd.py" in names
        metadata_path = next(n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = z.read(metadata_path).decode("utf-8")
        assert "Classifier: Programming Language :: Python :: 3.13" not in metadata
        assert "Requires-Dist: mutiny-api" not in metadata
        assert not any(n.startswith("mutiny_api/") for n in names)
        run_src = z.read("mutiny_cli/run_cmd.py").decode("utf-8")
        # Compile catches SyntaxError class of stale release (historical PyPI gap)
        ast.parse(run_src)
        assert "population_size" in run_src
        assert "no_hosted" in run_src

    with zipfile.ZipFile(openai_whl) as z:
        names = set(z.namelist())
        assert "mutiny_openai_agents/adapter.py" in names
        assert not any(
            part in n for n in names for part in ("/tests/", "apps/", "examples/")
        )
        metadata_path = next(n for n in names if n.endswith(".dist-info/METADATA"))
        metadata = Parser().parsestr(z.read(metadata_path).decode("utf-8"))
        assert metadata["Description-Content-Type"] == "text/markdown"
        readme = PACKAGES["mutiny-openai-agents"] / "README.md"
        assert metadata.get_payload().strip() == readme.read_text(encoding="utf-8").strip()

    openai_sdist = next((out / "mutiny-openai-agents").glob("*.tar.gz"))
    with tarfile.open(openai_sdist, "r:gz") as archive:
        readme_member = next(
            member for member in archive.getmembers()
            if member.name.split("/", 1)[-1] == "README.md"
        )
        readme_file = archive.extractfile(readme_member)
        assert readme_file is not None
        assert readme_file.read() == readme.read_bytes()


def test_sample_project_root_requires_repo_when_not_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mutiny_openai_agents import sample as sample_mod

    fake = tmp_path / "site-packages" / "mutiny_openai_agents" / "sample.py"
    fake.parent.mkdir(parents=True)
    fake.write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(sample_mod, "__file__", str(fake))
    with pytest.raises(FileNotFoundError, match="repo_root"):
        sample_mod.sample_project_root()
