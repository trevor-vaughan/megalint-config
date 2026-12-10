# tests/test_parse_megalinter_config.py
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

# Import the renamed script file
script_path = (
    Path(__file__).parent.parent
    / "scripts"
    / "parse_megalinter_config.py"
)
spec = importlib.util.spec_from_file_location(
    "parse_megalinter_config", script_path,
)
parse_megalinter_config = (
    importlib.util.module_from_spec(spec)
)
spec.loader.exec_module(parse_megalinter_config)

parse_config = parse_megalinter_config.parse_config
ConfigError = parse_megalinter_config.ConfigError


def test_parse_valid_config(tmp_path):
    """Test parsing valid configuration."""
    config_content = """
ENABLE_LINTERS:
  - BASH_SHELLCHECK
  - PYTHON_PYLINT
  - YAML_YAMLLINT
DEFAULT_BRANCH: main
"""
    cfg = tmp_path / "config.yml"
    cfg.write_text(config_content, encoding="utf-8")

    result = parse_config(str(cfg))

    assert result["linters"] == [
        "BASH_SHELLCHECK",
        "PYTHON_PYLINT",
        "YAML_YAMLLINT",
    ]
    assert result["base_config"] == (
        config_content.strip()
    )


def test_parse_missing_file():
    """Test parsing non-existent file."""
    with pytest.raises(
        ConfigError,
        match="Configuration file not found",
    ):
        parse_config("nonexistent.yml")


def test_parse_invalid_yaml(tmp_path):
    """Test parsing invalid YAML."""
    cfg = tmp_path / "config.yml"
    cfg.write_text("invalid: yaml: content: [", encoding="utf-8")

    with pytest.raises(
        ConfigError, match="Invalid YAML",
    ):
        parse_config(str(cfg))


def test_parse_missing_enable_linters(tmp_path):
    """Test parsing config missing ENABLE_LINTERS."""
    config_content = """
DEFAULT_BRANCH: main
DISABLE_LINTERS:
  - BASH_SHFMT
"""
    cfg = tmp_path / "config.yml"
    cfg.write_text(config_content, encoding="utf-8")

    with pytest.raises(
        ConfigError,
        match="ENABLE_LINTERS not found",
    ):
        parse_config(str(cfg))


def test_cli_emits_success_output(tmp_path):
    cfg = tmp_path / ".mega-linter.yml"
    cfg.write_text("ENABLE_LINTERS:\n  - BASH_SHELLCHECK\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(script_path), str(cfg)],
        capture_output=True, text=True, check=True,
    )
    combined = proc.stdout + proc.stderr
    assert "Found 1 enabled linters" in combined
    assert "BASH_SHELLCHECK" in combined


def test_parse_empty_enable_linters(tmp_path):
    """Test parsing config with empty linters."""
    config_content = """
ENABLE_LINTERS: []
DEFAULT_BRANCH: main
"""
    cfg = tmp_path / "config.yml"
    cfg.write_text(config_content, encoding="utf-8")

    with pytest.raises(
        ConfigError,
        match="ENABLE_LINTERS cannot be empty",
    ):
        parse_config(str(cfg))
