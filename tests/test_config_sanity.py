# tests/test_config_sanity.py
"""Sanity checks for the shared MegaLinter config and its overrides.

Structural tests run everywhere (pure YAML). Descriptor-backed tests need the
pinned MegaLinter clone (task flavor:clone) and skip with a reason when it is
absent, so they gate the flavor-validation workflow without breaking the
clone-free unit gate.
"""

import importlib.util
import json
import re
import subprocess
import sys
import types
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent

script_path = REPO_ROOT / "scripts" / "validate_config.py"
spec = importlib.util.spec_from_file_location("validate_config", script_path)
validate_config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_config)

BASE_CONFIG = REPO_ROOT / ".mega-linter.yml"
LOCAL_CONFIG = REPO_ROOT / ".mega-linter.local.yml"
JSCPD_CONFIG = REPO_ROOT / ".mega-linter.d" / ".jscpd.json"
MARKDOWNLINT_CONFIG = REPO_ROOT / ".mega-linter.d" / ".markdownlint.json"
CHECKOV_ROOT_CONFIG = REPO_ROOT / ".checkov.yml"
CHECKOV_SHARED_CONFIG = REPO_ROOT / ".mega-linter.d" / ".checkov.yml"
EXTRACTOR = REPO_ROOT / ".taskfiles" / "scripts" / "changed-enable-linters.sh"
MEGALINTER_CONFIG_PY = (
    REPO_ROOT / ".cache" / "megalinter-v10.2.0" / "megalinter" / "config.py"
)
MEGALINTER_LINTER_PY = (
    REPO_ROOT / ".cache" / "megalinter-v10.2.0" / "megalinter" / "Linter.py"
)

# Upstream's DEFAULT_LINTER_TIMEOUT_SECONDS (megalinter/Linter.py). Copied
# rather than read from the clone so the timeout assertions stay in the
# clone-free structural gate; test_default_timeout_matches_upstream keeps the
# copy honest whenever the clone is present.
DEFAULT_LINTER_TIMEOUT_SECONDS = 300


def _load_megalinter_config():
    """Load the pinned MegaLinter config module in isolation.

    Importing `megalinter.config` normally triggers megalinter/__init__.py and
    pulls in the full linter runtime (many unvendored deps). config.py itself
    needs only stdlib + PyYAML + `requests`. The caller stubs `requests`
    (config.py uses it solely for remote `EXTENDS: https://...` configs, which
    the local-file tests here never exercise). This mirrors the importlib
    isolation this file already uses for the repo's own scripts.
    """
    spec = importlib.util.spec_from_file_location(
        "_megalinter_config", MEGALINTER_CONFIG_PY,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def base_config() -> dict:
    return validate_config.load_config(BASE_CONFIG)


@pytest.fixture(scope="module")
def descriptors_dir() -> Path:
    """Descriptors dir from the cached clone, or skip if unavailable."""
    found = validate_config.find_descriptors_dir(REPO_ROOT / ".cache")
    if found is None:
        pytest.skip(
            "MegaLinter clone not found; run 'task flavor:clone' to enable"
            " descriptor-backed linter-key validation.",
        )
    return found


@pytest.fixture(scope="module")
def valid_keys(descriptors_dir: Path) -> set[str]:
    return validate_config.load_valid_linter_keys(descriptors_dir)


@pytest.fixture(scope="module")
def descriptor_ids(descriptors_dir: Path) -> set[str]:
    return validate_config.load_descriptor_ids(descriptors_dir)


# ---------------------------------------------------------------------------
# Structural tests (no MegaLinter clone required)
# ---------------------------------------------------------------------------


def test_base_config_parses(base_config: dict):
    assert isinstance(base_config, dict)
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    assert enable, "ENABLE_LINTERS must not be empty"


def test_enable_linters_no_duplicates(base_config: dict):
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    assert validate_config.duplicate_keys(enable) == []


def test_disable_linters_no_duplicates(base_config: dict):
    disable = validate_config.linter_list(base_config, "DISABLE_LINTERS")
    assert validate_config.duplicate_keys(disable) == []


def test_no_enable_disable_overlap(base_config: dict):
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    disable = validate_config.linter_list(base_config, "DISABLE_LINTERS")
    assert validate_config.enable_disable_overlap(enable, disable) == []


def _extractor_linters() -> list[str]:
    out = subprocess.check_output(
        ["bash", str(EXTRACTOR), str(BASE_CONFIG)], text=True,
    ).strip()
    return out.split(",")


def test_extractor_matches_base_minus_repository(base_config: dict):
    """The awk extractor must equal a PyYAML parse of ENABLE_LINTERS minus
    REPOSITORY_* — the guard that a future reformat can't silently misfire."""
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    got = _extractor_linters()
    assert validate_config.override_invariant_errors(enable, got) == []


def test_extractor_output_has_no_repository_linters():
    leaked = [
        k for k in _extractor_linters()
        if k.startswith(validate_config.REPOSITORY_PREFIX)
    ]
    assert leaked == []


def test_kics_removed_from_enabled_linters(base_config: dict):
    """KICS must not be built or run after its upstream supply-chain compromise.

    The slim flavor is generated from ENABLE_LINTERS alone (see
    scripts/build_flavor_dockerfile.py), so absence here is what keeps the
    KICS binary out of the published image. IaC coverage is retained via
    REPOSITORY_CHECKOV and REPOSITORY_TRIVY.

    MegaLinter v10 removed REPOSITORY_KICS outright, so the former
    DISABLE_LINTERS entry is gone: it no longer names a linter that can
    run, and keeping it would cost a startup notice on every run without
    adding any defence. Absence from ENABLE_LINTERS is the assertion that
    still carries weight, and it is the one that was ever load-bearing.
    The rationale now lives as a comment in .mega-linter.yml.
    """
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    assert "REPOSITORY_KICS" not in enable


def test_rust_clippy_removed_from_enabled_linters(base_config: dict):
    """RUST_CLIPPY needs a full rustup toolchain the slim flavor can't build.

    The flavor generator emits a bare `cargo install` with no rustup bootstrap
    (scripts/build_flavor_dockerfile.py), so an enabled cargo-based linter
    breaks the image build with `cargo: not found`. RUST_CLIPPY is dropped from
    the shared profile; a consuming Rust repo can re-enable it and build its own
    flavor. See test_no_enabled_linter_requires_cargo_toolchain for the general,
    descriptor-backed guard against re-introducing this class of failure.
    """
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    disable = validate_config.linter_list(base_config, "DISABLE_LINTERS")
    assert "RUST_CLIPPY" not in enable
    assert "RUST_CLIPPY" in disable


@pytest.mark.parametrize(
    "config_path",
    [CHECKOV_ROOT_CONFIG, CHECKOV_SHARED_CONFIG],
    ids=["repo-root", "shared-template"],
)
def test_checkov_skips_github_configuration_framework(config_path: Path):
    """Checkov must skip the github_configuration framework.

    That framework scans GitHub org/branch-protection settings over the API
    (checkov/github/), not local files, and persists them to a transient conf
    dir resolved against the current working directory. MegaLinter runs Checkov
    with the workspace mounted read-only (.taskfiles/scripts/megalint-run.sh),
    so persist_all_confs() crashes with EROFS ("Read-only file system:
    '.megalinter_github_conf'"). MegaLinter v10.0.0's
    CheckovLinter.before_lint_files() overwrites the CKV_GITHUB_CONF_DIR_NAME
    env var the runner injects to redirect that dir onto the tmpfs, defeating
    the runner-level workaround, so the framework must be skipped in config.

    Both the repo-root override and the shared template carry the skip: a
    target repo (or this repo's release scan) that supplies its own
    .checkov.yml replaces the template rather than merging with it, so the
    skip has to be present in whichever file Checkov actually loads.
    """
    config = validate_config.load_config(config_path)
    skipped = config.get("skip-framework") or []
    assert "github_configuration" in skipped, (
        f"{config_path.relative_to(REPO_ROOT)} must skip-framework"
        " github_configuration to avoid the read-only-mount EROFS crash"
    )


def test_markdownlint_shared_config_disables_line_length():
    """MD013 (line-length) is off in the shared markdownlint config.

    Hard-wrapped prose is noise in an agent-authored docs world: tools emit
    whole paragraphs on one line, and enforcing an 80/100-column limit adds
    churn with no reader benefit (it was the alignment cousin MD060 that first
    surfaced this file's need). MegaLinter loads a repo's own `.markdownlint.json`
    INSTEAD of its bundled TEMPLATES/.markdownlint.json — the descriptor
    registers a single config_file_name and the file REPLACES rather than merges
    — so the disable has to live here to take effect.
    """
    config = json.loads(MARKDOWNLINT_CONFIG.read_text())
    assert config.get("MD013") is False


def test_markdownlint_shared_config_relaxes_heading_rules():
    """Duplicate/first-line/single-H1 heading rules are relaxed for generated docs.

    LLM-authored docs reuse section names ("Usage", "Example", "Options") under
    unrelated parents, lead with badges or tables rather than a top-level
    heading, and legitimately carry several H1 sections. `siblings_only` keeps
    MD024 catching TRUE duplicate headings within one section while allowing the
    cross-section reuse; MD041 (first-line-heading) and MD025 (single-title) are
    off.
    """
    config = json.loads(MARKDOWNLINT_CONFIG.read_text())
    assert config.get("MD024") == {"siblings_only": True}
    assert config.get("MD041") is False
    assert config.get("MD025") is False


def test_markdownlint_shared_config_preserves_template_disables():
    """The shared config re-declares MegaLinter's own template disables.

    MegaLinter stages its bundled TEMPLATES/.markdownlint.json to the workspace
    root ONLY when the repo supplies none; a repo-provided `.markdownlint.json`
    replaces it wholesale (markdownlint does not merge configs). So every rule
    the v9.6.0 template turned off — unordered-list-style (MD004),
    ordered-list-prefix (MD029), inline HTML (MD033), emphasis-as-heading
    (MD036) and the blank-line group — plus its MD007 indent must be repeated
    here, or those rules silently switch back on and flood existing docs.
    """
    config = json.loads(MARKDOWNLINT_CONFIG.read_text())
    assert config.get("MD004") is False
    assert config.get("MD029") is False
    assert config.get("MD033") is False
    assert config.get("MD036") is False
    assert config.get("blank_lines") is False
    assert config.get("MD007") == {"indent": 2}


def test_trufflehog_disables_verification(base_config: dict):
    """CI-safe default: TruffleHog must not verify results.

    Verification calls arbitrary external APIs (AWS STS, Slack, GitHub, ...)
    to confirm a discovered secret is live. Those endpoints can block GitHub
    Actions runner IPs and hang the run indefinitely, and MegaLinter has no
    per-linter timeout.

    --no-update is deliberately absent here: the descriptor's own
    cli_lint_extra_args already passes --no-update, and repeating it makes
    trufflehog exit with "flag 'no-update' cannot be repeated" (verified
    against trufflehog 3.95.6, the pinned descriptor version).
    """
    args = base_config.get("REPOSITORY_TRUFFLEHOG_ARGUMENTS", [])
    assert "--no-verification" in args
    assert "--no-update" not in args


def test_trufflehog_scans_git_history_not_filesystem(base_config: dict):
    """TruffleHog must scan committed git objects, not the raw filesystem.

    The descriptor defaults to `filesystem .`, which walks the working tree
    including gitignored/untracked content (.venv/, node_modules/, build
    output, ...). trufflehog's filesystem mode has no .gitignore support
    (upstream issue, unresolved: trufflehog#3356), so those directories
    become false positives with no generic way to exclude them across
    arbitrary target repos.

    "git file://." reads git objects directly, so anything not committed is
    invisible to it by construction. --branch=HEAD bounds the scan to the
    currently checked-out ref instead of every branch in the mounted .git.
    "filesystem" and "." are stripped via COMMAND_REMOVE_ARGUMENTS since the
    descriptor hardcodes them as the scan source.
    """
    args = base_config.get("REPOSITORY_TRUFFLEHOG_ARGUMENTS", [])
    assert args[:3] == ["git", "file://.", "--branch=HEAD"]
    remove_args = base_config.get(
        "REPOSITORY_TRUFFLEHOG_COMMAND_REMOVE_ARGUMENTS", [],
    )
    assert "filesystem" in remove_args
    assert "." in remove_args


def test_trufflehog_removes_only_verified(base_config: dict):
    """--only-verified is incompatible with --no-verification.

    The descriptor's cli_lint_extra_args passes --only-verified by default.
    Combined with --no-verification, nothing is ever "verified", so every
    result would be silently filtered out and --fail would never trigger
    even with real secrets present (verified against trufflehog 3.95.6).
    """
    remove_args = base_config.get(
        "REPOSITORY_TRUFFLEHOG_COMMAND_REMOVE_ARGUMENTS", [],
    )
    assert "--only-verified" in remove_args


def test_golangci_lint_emits_text_alongside_sarif(base_config: dict):
    """golangci-lint must print findings to stdout, not only into the SARIF file.

    MegaLinter runs golangci-lint with `--output.sarif.path <file>` because
    SARIF_REPORTER is on. In golangci-lint v2, naming an explicit
    `--output.<format>.path` REPLACES the default text formatter instead of
    adding to it, so every per-issue detail is written only to the SARIF file
    and stdout is empty. MegaLinter's TextReporter then surfaces that empty
    stdout as a blank `--Error detail:` block, which reads as truncated CI
    output even though nothing was truncated.

    Re-adding an explicit text->stdout formatter restores the human-readable
    console detail; the injected SARIF path still writes the report (both
    formats co-emit, verified against golangci-lint v2.11.4). The value is a
    two-token list so MegaLinter passes it as two argv elements.
    """
    args = base_config.get("GO_GOLANGCI_LINT_ARGUMENTS", [])
    assert args == ["--output.text.path", "stdout"]


def test_local_override_extends_shared_config():
    """The repo-local override inherits from the staged shared config name."""
    local = validate_config.load_config(LOCAL_CONFIG)
    assert validate_config.extends_errors(
        local, ".mega-linter.shared.yml",
    ) == []


@pytest.mark.skipif(
    not MEGALINTER_CONFIG_PY.exists(),
    reason="pinned MegaLinter source absent (run task flavor:clone)",
)
def test_env_enable_linters_wins_over_local_chain(tmp_path, monkeypatch):
    # config.py imports `requests` only for remote `EXTENDS: https://...`
    # configs, which this local-file test never exercises. Stub it via
    # monkeypatch so the import succeeds without depending on requests being
    # installed, and so the stub is restored after the test.
    monkeypatch.setitem(sys.modules, "requests", types.ModuleType("requests"))
    config = _load_megalinter_config()

    (tmp_path / ".mega-linter.shared.yml").write_text(
        "ENABLE_LINTERS:\n"
        "  - BASH_SHELLCHECK\n"
        "  - PYTHON_RUFF\n"
        "  - REPOSITORY_CHECKOV\n"
        "ADDITIONAL_EXCLUDED_DIRECTORIES:\n"
        "  - node_modules\n",
    )
    (tmp_path / ".mega-linter.local.yml").write_text(
        "EXTENDS: .mega-linter.shared.yml\n"
        "CONFIG_PROPERTIES_TO_APPEND:\n"
        "  - ADDITIONAL_EXCLUDED_DIRECTORIES\n"
        "ADDITIONAL_EXCLUDED_DIRECTORIES:\n"
        "  - custom-flavor\n",
    )

    request_id = str(uuid.uuid4())
    config.init_config(
        request_id,
        str(tmp_path),
        {
            "MEGALINTER_CONFIG": ".mega-linter.local.yml",
            "ENABLE_LINTERS": "BASH_SHELLCHECK,PYTHON_RUFF",
        },
    )
    enable = config.get_list(request_id, "ENABLE_LINTERS")
    excluded = config.get_list(request_id, "ADDITIONAL_EXCLUDED_DIRECTORIES")

    assert set(enable) == {"BASH_SHELLCHECK", "PYTHON_RUFF"}
    assert "REPOSITORY_CHECKOV" not in enable
    assert "custom-flavor" in excluded  # local override survived
    assert "node_modules" in excluded   # shared base survived


# ---------------------------------------------------------------------------
# Vendor-directory exclusion
# ---------------------------------------------------------------------------
#
# Go repos commit their module-root `vendor/` tree of third-party sources;
# consuming repos must not lint it. The exclusion is ROOT-ANCHORED on purpose:
# Go treats only `<module-root>/vendor/` (marked by vendor/modules.txt) as
# vendored — a `vendor` segment nested deeper (pkg/foo/vendor/impl.go) is an
# ordinary first-party package that `go build` and golangci-lint lint normally,
# so it must NOT be skipped.
#
# Two facts drive the mechanism:
#   - ADDITIONAL_EXCLUDED_DIRECTORIES matches by directory *basename* at every
#     depth and cannot be root-anchored, so `vendor` must NOT be listed there
#     (it would over-exclude nested first-party packages).
#   - Changed-files runs (task megalint:changed, VALIDATE_ALL_CODEBASE=false)
#     build the file list from `git diff`, which never consults
#     ADDITIONAL_EXCLUDED_DIRECTORIES anyway — only FILTER_REGEX_EXCLUDE filters
#     it. A root-anchored FILTER_REGEX_EXCLUDE covers every file/list_of_files
#     linter in both modes. Project-mode jscpd needs its own root-anchored glob.


def test_base_config_does_not_basename_exclude_vendor(base_config: dict):
    """`vendor` must not be in ADDITIONAL_EXCLUDED_DIRECTORIES: basename
    matching there would skip nested first-party `vendor` packages, not just
    the module-root vendored tree."""
    excluded = base_config.get("ADDITIONAL_EXCLUDED_DIRECTORIES", [])
    assert "vendor" not in excluded


def test_base_config_filter_regex_excludes_root_vendor_only(base_config: dict):
    """Root-anchored FILTER_REGEX_EXCLUDE skips the module-root vendored tree in
    both run modes, without swallowing nested or lookalike paths."""
    pattern = base_config.get("FILTER_REGEX_EXCLUDE")
    assert pattern is not None, "FILTER_REGEX_EXCLUDE must be set"
    compiled = re.compile(pattern)
    # Module-root vendored tree -> excluded.
    assert compiled.search("vendor/modules.txt")
    assert compiled.search("vendor/github.com/x/y.go")
    # Nested first-party `vendor` package -> MUST still be linted.
    assert not compiled.search("pkg/foo/vendor/github.com/x/y.go")
    assert not compiled.search("my/pkg/vendor/bobs_burgers.go")
    # Lookalikes / unrelated -> not matched.
    assert not compiled.search("src/app.go")
    assert not compiled.search("myvendor/x.go")
    assert not compiled.search("docs/vendor.md")


def test_jscpd_ignores_root_vendor_only():
    """COPYPASTE_JSCPD is project-mode: it walks the tree itself and ignores
    the MegaLinter file list, so vendor needs a native ignore glob. It is
    root-anchored (`vendor/**`, verified to skip only root vendor while still
    scanning nested/vendor) to match the FILTER_REGEX_EXCLUDE semantics."""
    ignore = json.loads(JSCPD_CONFIG.read_text()).get("ignore", [])
    assert "vendor/**" in ignore
    assert "**/vendor/**" not in ignore


# ---------------------------------------------------------------------------
# Descriptor-backed tests (require the pinned MegaLinter clone)
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_all_enabled_keys_are_real_linters(
    base_config: dict,
    valid_keys: set[str],
):
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    assert validate_config.unknown_linter_keys(enable, valid_keys) == []


@pytest.mark.integration
def test_all_disabled_keys_are_real_linters(
    base_config: dict,
    valid_keys: set[str],
):
    disable = validate_config.linter_list(base_config, "DISABLE_LINTERS")
    assert validate_config.unknown_linter_keys(disable, valid_keys) == []


@pytest.mark.integration
def test_all_enabled_keys_are_installable(
    base_config: dict,
    descriptor_ids: set[str],
):
    """Every enabled key must map to a descriptor the slim flavor can build."""
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    assert validate_config.uninstallable_linter_keys(
        enable, descriptor_ids,
    ) == []


@pytest.mark.integration
def test_no_enabled_linter_requires_cargo_toolchain(
    base_config: dict,
    descriptors_dir: Path,
):
    """No enabled linter may need `cargo install`.

    The slim flavor generator cannot bootstrap a Rust/cargo toolchain, so a
    cargo-based linter (e.g. RUST_CLIPPY) breaks the image build with
    `cargo: not found`. This guards the whole class, not just clippy.
    """
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    assert validate_config.cargo_toolchain_linters(
        enable, descriptors_dir,
    ) == []


# ---------------------------------------------------------------------------
# Negative tests (validators must reject bad input)
# ---------------------------------------------------------------------------


def test_unknown_linter_keys_flags_typo():
    valid = {"GO_GOLANGCI_LINT", "RUBY_RUBOCOP"}
    keys = ["GO_GOLANGCI_LINT", "GO_GOLANGCILINT", "RUST_CLIPPY"]
    assert validate_config.unknown_linter_keys(keys, valid) == [
        "GO_GOLANGCILINT",
        "RUST_CLIPPY",
    ]


def test_uninstallable_flags_schema_alias_without_descriptor():
    """OPENAPI_SPECTRAL passes the schema but has no descriptor; flag it."""
    ids = {"API", "MARKDOWN", "GO"}
    keys = ["API_SPECTRAL", "MARKDOWN_MARKDOWN_LINK_CHECK", "OPENAPI_SPECTRAL"]
    assert validate_config.uninstallable_linter_keys(keys, ids) == [
        "OPENAPI_SPECTRAL",
    ]


def test_duplicate_keys_detected():
    assert validate_config.duplicate_keys(
        ["A", "B", "A", "C", "B"],
    ) == ["A", "B"]


def test_enable_disable_overlap_detected():
    assert validate_config.enable_disable_overlap(
        ["A", "B", "C"], ["B", "D"],
    ) == ["B"]


def test_override_invariant_flags_repository_leak():
    base = ["BASH_SHELLCHECK", "REPOSITORY_TRIVY"]
    override = ["BASH_SHELLCHECK", "REPOSITORY_TRIVY"]
    errors = validate_config.override_invariant_errors(base, override)
    assert any("REPOSITORY_TRIVY" in e for e in errors)


def test_override_invariant_flags_missing_linter():
    base = ["BASH_SHELLCHECK", "PYTHON_RUFF", "REPOSITORY_TRIVY"]
    override = ["BASH_SHELLCHECK"]
    errors = validate_config.override_invariant_errors(base, override)
    assert any("PYTHON_RUFF" in e for e in errors)


def test_override_invariant_accepts_correct_override():
    base = ["BASH_SHELLCHECK", "PYTHON_RUFF", "REPOSITORY_TRIVY"]
    override = ["BASH_SHELLCHECK", "PYTHON_RUFF"]
    assert validate_config.override_invariant_errors(base, override) == []


def test_load_config_rejects_missing_file(tmp_path: Path):
    with pytest.raises(validate_config.ConfigError, match="not found"):
        validate_config.load_config(tmp_path / "nope.yml")


def test_load_config_rejects_non_mapping(tmp_path: Path):
    bad = tmp_path / "bad.yml"
    bad.write_text("- just\n- a\n- list\n")
    with pytest.raises(validate_config.ConfigError, match="must be a YAML mapping"):
        validate_config.load_config(bad)


def test_find_descriptors_dir_picks_highest_version(tmp_path: Path):
    # "1.0.0" is included because plain lexical sort ranks
    # "megalinter-v1.0.0" first (its "." byte sorts below "0"), which would
    # make a naive fix that only reorders "2"/"9.6.0"/"10.0.0" pass by luck.
    cache = tmp_path / ".cache"
    for ver in ("1.0.0", "2", "9.6.0", "10.0.0"):
        d = cache / f"megalinter-v{ver}" / "megalinter" / "descriptors"
        d.mkdir(parents=True)
    result = validate_config.find_descriptors_dir(cache)
    assert result == cache / "megalinter-v10.0.0" / "megalinter" / "descriptors"


def _write_descriptor(directory: Path, name: str, body: str) -> None:
    (directory / f"{name}.megalinter-descriptor.yml").write_text(body)


@pytest.mark.parametrize(
    "loader",
    ["load_descriptor_ids", "cargo_toolchain_linter_keys"],
)
def test_descriptor_loaders_reject_invalid_yaml(tmp_path: Path, loader: str):
    _write_descriptor(tmp_path, "broken", "descriptor_id: [unclosed\n")
    with pytest.raises(validate_config.ConfigError, match="broken"):
        getattr(validate_config, loader)(tmp_path)


def test_descriptor_loaders_skip_non_mapping_descriptors(tmp_path: Path):
    _write_descriptor(tmp_path, "list", "- not\n- a mapping\n")
    _write_descriptor(
        tmp_path,
        "rust",
        "descriptor_id: RUST\n"
        "install:\n  cargo: [clippy]\n"
        "linters:\n  - linter_name: clippy\n",
    )
    assert validate_config.load_descriptor_ids(tmp_path) == {"RUST"}
    assert validate_config.cargo_toolchain_linter_keys(tmp_path) == {
        "RUST_CLIPPY",
    }


def test_resolve_ref_strips_only_pointer_prefix():
    # A $ref pointing at a definitions key literally named "#foo".
    # lstrip("#/") would wrongly strip the leading '#' of that key too.
    schema = {"#foo": {"ok": 1}}
    result = validate_config._resolve_ref(schema, "#/#foo")  # noqa: SLF001
    assert result == {"ok": 1}


# Linters MegaLinter removed in v10.0.0, from upstream's
# megalinter/removed_linters.py (the single source of truth).
#
# The descriptor-backed tests only catch removed linters whose whole
# descriptor was deleted (MAKEFILE, API). v10 deliberately keeps every
# removed key valid in the JSON schema so existing configs still parse,
# so a linter like MARKDOWN_MARKDOWN_LINK_CHECK -- whose descriptor
# survives -- passes every other check while doing nothing but emitting
# a startup notice. This list is what catches those.
REMOVED_IN_V10 = frozenset({
    "API_SPECTRAL",
    "JSON_ESLINT_PLUGIN_JSONC",
    "LUA_SELENE",
    "MAKEFILE_CHECKMAKE",
    "MARKDOWN_MARKDOWN_LINK_CHECK",
    "MARKDOWN_REMARK_LINT",
    "PUPPET_PUPPET_LINT",
    "REPOSITORY_GITLEAKS",
    "REPOSITORY_KICS",
    "SALESFORCE_LIGHTNING_FLOW_SCANNER",
    "SALESFORCE_SFDX_SCANNER_APEX",
    "SALESFORCE_SFDX_SCANNER_AURA",
    "SALESFORCE_SFDX_SCANNER_LWC",
    "SQL_TSQLLINT",
    "TERRAFORM_TERRASCAN",
})


def test_no_removed_linters_referenced(base_config: dict):
    enable = validate_config.linter_list(base_config, "ENABLE_LINTERS")
    disable = validate_config.linter_list(base_config, "DISABLE_LINTERS")
    referenced = set(enable) | set(disable)
    assert not (referenced & REMOVED_IN_V10)


def test_disable_priority_is_set(base_config: dict):
    """Lets an EXTENDS consumer trim the inherited ENABLE_LINTERS list.

    Without this, DISABLE_LINTERS is ignored for anything the parent
    already enabled, and a consumer has to restate the whole list.
    """
    assert base_config.get("ENABLE_DISABLE_LINTERS_PRIORITY") == "DISABLE"


@pytest.mark.parametrize(
    "linter",
    [
        "REPOSITORY_TRIVY",
        "REPOSITORY_GRYPE",
        "REPOSITORY_CHECKOV",
        "REPOSITORY_TRUFFLEHOG",
        "GO_GOLANGCI_LINT",
        "SPELL_LYCHEE",
    ],
)
def test_slow_linters_have_explicit_timeouts(base_config: dict, linter: str):
    """v10 kills a linter at 300s by default and reports exit code 124.

    These scan the whole repository or download a vulnerability database
    on a cold cache, so the default would turn a healthy run red here and
    in every repository inheriting this config.
    """
    key = f"{linter}_TIMEOUT_SECONDS"
    assert key in base_config, key
    assert base_config[key] > DEFAULT_LINTER_TIMEOUT_SECONDS, key


@pytest.mark.skipif(
    not MEGALINTER_LINTER_PY.exists(),
    reason="pinned MegaLinter source absent (run task flavor:clone)",
)
def test_default_timeout_matches_upstream():
    """The copied default must track the pinned MegaLinter release.

    The overrides above are only meaningful as "longer than the default". If a
    version bump moves that default and this copy is not updated with it, the
    assertion keeps comparing against a stale number and proves nothing.
    """
    match = re.search(
        r"^DEFAULT_LINTER_TIMEOUT_SECONDS = (\d+)$",
        MEGALINTER_LINTER_PY.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert match, f"DEFAULT_LINTER_TIMEOUT_SECONDS not found in {MEGALINTER_LINTER_PY}"
    assert int(match.group(1)) == DEFAULT_LINTER_TIMEOUT_SECONDS
