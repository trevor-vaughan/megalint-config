# Shared MegaLinter configuration

---

> 🤖 LLM WARNING 🤖
>
> This project was written with LLM (AI) assistance.
>
> 🤖 LLM WARNING 🤖

---

A curated [MegaLinter](https://megalinter.io/) profile, plus the Taskfile glue for running it locally in a container and the SARIF-chunking scripts that make findings tractable for both humans and LLM-driven remediation.

The canonical artifact is `.mega-linter.yml` — designed to be consumed by other repositories via MegaLinter's `EXTENDS:` directive, so multiple projects can share one linting policy.

## What's in here

| Path                                           | Purpose                                                                                                                                                                                                                                           |
|------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `.mega-linter.yml`                             | The shared MegaLinter profile. Linters enabled, disabled, and configured.                                                                                                                                                                         |
| `.mega-linter.d/`                              | Drop-in directory for shared sub-configs (`.markdownlint.json`, `.devskim.json`, `.jscpd.json`, `.grype.yaml`, …). Anything here is auto-mounted into target repos at the workspace root, unless the target already supplies a file of that name. |
| `Taskfile.yml`                                 | Top-level task entrypoint.                                                                                                                                                                                                                        |
| `.taskfiles/megalint.yml`                      | Tasks for running MegaLinter locally.                                                                                                                                                                                                             |
| `.taskfiles/scripts/megalint-run.sh`           | The linter runner. Bind-mounts target + shared configs into the container.                                                                                                                                                                        |
| `.taskfiles/scripts/megalinter-sarif-chunk.sh` | Splits SARIF into per-linter markdown for LLM-driven remediation.                                                                                                                                                                                 |
| `.github/workflows/megalinter.yml`             | CI workflow that runs MegaLinter on every push and PR.                                                                                                                                                                                            |

> **Note — KICS removed for supply-chain safety.** `REPOSITORY_KICS` was dropped from the shared profile after a reported upstream supply-chain compromise. It is absent from `ENABLE_LINTERS`, so the slim flavor image no longer builds or ships the KICS binary. MegaLinter 10 has since removed the linter entirely, so it is no longer listed under `DISABLE_LINTERS` either — there is nothing left to disable. Infrastructure-as-code misconfiguration coverage is retained via `REPOSITORY_CHECKOV` and `REPOSITORY_TRIVY`.
>
> **Note — linters withdrawn in MegaLinter 10.** Upstream removed 14 linters and deleted the `API`, `MAKEFILE` and `PUPPET` descriptors. Three affected this profile:
>
> - `MAKEFILE_CHECKMAKE` — **Makefile linting is no longer available** from MegaLinter at all. No replacement exists.
> - `API_SPECTRAL` — **OpenAPI/AsyncAPI spec linting is no longer available.** No replacement exists.
> - `MARKDOWN_MARKDOWN_LINK_CHECK` — replaced by `SPELL_LYCHEE`, which is enabled in its place. Note that link checking makes outbound network requests, so it is subject to rate limits and third-party outages. It also reads links literally, so URLs built from `${{ ... }}` or `${VAR}` placeholders are checked unexpanded and fail — the shared `.lycheeignore` excludes those; see "Link-check exclusions" below.
>
> If you relied on the first two, the capability went away upstream rather than being dropped from this profile. See [Removed linters](https://megalinter.io/latest/removed-linters/).

## Custom flavor image

This repo also publishes a **custom MegaLinter flavor image** to `ghcr.io/trevor-vaughan/megalinter-custom-flavor`, built from `.mega-linter.yml`.

### Image tags — read this before you pin

| Tag                  | Meaning                                                                                                                                                                   | Use it when                                                               |
|----------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------|
| `:latest`            | **Always the freshest build.** Moved by every release _and_ by the weekly refresh that rebuilds on the newest upstream MegaLinter. **Not stable** — it changes under you. | You want the newest linters and CVE data and do not need reproducibility. |
| `:X.Y.Z-mlA.B.C`     | **Immutable release.** `X.Y.Z` is this repo's release; `mlA.B.C` is the exact upstream MegaLinter it wraps. Never moves.                                                  | You need a reproducible, auditable scan. **Pin this** (or a digest).      |
| `:X.Y.Z-rcN-mlA.B.C` | Pre-release. Immutable and pullable for testing. **Never** becomes `:latest`.                                                                                             | You are validating a release candidate.                                   |
| `:sha-<commit>`      | The exact build for a commit. Immutable.                                                                                                                                  | You need to trace an image to its source commit.                          |

> **Reproducibility:** `:latest` is intentionally a moving target so security scans get the newest rules by default. For repeatable results, pin a digest (`...@sha256:…`) or an immutable composite tag — never `:latest`.

### Cutting a release

```bash
task release:bump           # prompts, defaulting to what git-cliff derives
task release:bump -- 0.6.0  # or state the version outright
```

That bumps `pyproject.toml` and `uv.lock`, regenerates `CHANGELOG.md` from the Conventional Commits since the last release, commits, and creates an annotated tag. Conventional Commit bullets in a commit _body_ count as entries too, which is how a squash-merged branch still lists its individual changes — see [docs/dev/releasing.md](docs/dev/releasing.md). Nothing is pushed — review the commit, then:

```bash
git push --follow-tags
```

The tag push builds the multi-platform image, publishes `:0.6.0-ml<upstream>` and `:sha-<commit>`, moves `:latest` (non-pre-releases only), attaches SLSA provenance + SBOM attestations, and creates a GitHub release whose notes are this version's `CHANGELOG.md` section.

Pre-releases publish a composite image but never move `:latest`:

```bash
task release:bump -- 0.6.0-rc1   # tags v0.6.0-rc1
```

The weekly cron rebuilds `:latest` only, to absorb upstream patches between releases.

`task release:current` prints the version currently committed. Requires [uv](https://docs.astral.sh/uv/); `git-cliff` is fetched on demand via `uvx`. Maintainer notes on how this works live in [docs/dev/releasing.md](docs/dev/releasing.md).

## Running MegaLinter

This repo is a _linter runner_: clone it once, then point it at any directory. Configs stay here — nothing needs to be vendored into the target repository.

Requires [Task](https://taskfile.dev) and either Podman or Docker (Podman is preferred and auto-detected).

```bash
# List available tasks
task

# Lint this repo's working tree
task megalint:run

# Lint only files changed vs. the default branch (HEAD diff). Repository-scoped
# linters (Checkov, Trivy, secret scanners, ...) are stripped for faster
# feedback; your .mega-linter.local.yml overrides — including
# ADDITIONAL_EXCLUDED_DIRECTORIES — still apply. This path shells out to `uv`
# to derive the directory exclusions, so `uv` must be on PATH (the GitHub
# Action installs it automatically; GitLab CI uses the full `megalint:run`).
task megalint:changed

# Lint a different repo using these shared configs
task megalint:run TARGET=/path/to/other/repo

# From outside this repo
task -d /path/to/this/repo megalint:run TARGET=$PWD

# Apply auto-fixes (writes changes to the target)
task megalint:run APPLY_FIXES=all

# Pre-pull the image (~3 GB). Asks for confirmation.
task megalint:pull
```

The runner supports two staging modes. The default is the fast, zero-prep path; an opt-in mode trades a small bit of prep for isolation.

### Default mode: in-target staging

The shared configs are copied directly into the target's workspace root, the target is bind-mounted into the container, and an EXIT trap removes the staged copies after the run finishes. No prep cost beyond a handful of `cp` operations.

- **`APPLY_FIXES=none`:** target mounted **read-only** with a nested read-write mount of `<target>/megalinter-reports/` (pre-created) so the linter can write findings without being able to modify anything else. MegaLinter's updated-sources reporter is switched off (`UPDATED_SOURCES_REPORTER=false`): no linter rewrites files here, and the work-tree diff it runs needs write access inside the read-only `.git/` — which aborts the whole run in repos that use git-lfs.
- **`APPLY_FIXES=all`:** target mounted read-write so MegaLinter can rewrite source files in place.

Trade-offs: the staged config files briefly appear in your target during the run (they show in `git status`, IDE file trees, etc., until the EXIT trap removes them). Two concurrent `task megalint:run` invocations against the same target will collide on the staged files.

### Opt-in mode: tempdir staging (`MEGALINT_TMPDIR=1`)

Set `MEGALINT_TMPDIR` to any non-empty value and the runner:

1. Creates a private staging directory adjacent to your target — `<parent>/.megalint_<rand>_<target-basename>/`, mode `0700`, dot-prefixed so it stays out of `ls` and `git status`.
1. Hardlink-clones the source tree into staging via `rsync --link-dest`, skipping `.git/` (the largest single contributor to prep time on any real repo).
1. Drops the shared configs into staging as real copies.
1. Bind-mounts `<target>/.git` into the staging mount read-only, so linters have full git access without per-file prep work.
1. Mounts staging into the container, runs the lint, copies reports back to `<target>/megalinter-reports/`, and removes the staging dir.

The target tree itself is never modified — staged configs never appear inside it. Each run gets a unique random suffix, so concurrent runs against the same target are safe.

```bash
# One-off
MEGALINT_TMPDIR=1 task megalint:run

# Persistently for your shell
export MEGALINT_TMPDIR=1
```

Trade-off: rsync walk of the source tree (sub-second on typical repos since `.git/` is excluded; longer on very large source trees). The `.git/` bind mount is read-only regardless of `APPLY_FIXES` — fixes should affect tracked files, not the git database — except on changed-files runs (`VALIDATE_ALL_CODEBASE=false`), where MegaLinter writes `.git/FETCH_HEAD` while resolving the diff base.

### Common to both modes

All mounts use the `z` SELinux relabel flag. The EXIT trap also handles SIGINT, SIGTERM, and SIGHUP, so the staging is cleaned up even when you Ctrl-C mid-run or your terminal disconnects.

**Requires:** Task, Podman or Docker. Tempdir mode additionally requires `rsync` (preinstalled on every major Linux distro and macOS; on minimal containers you may need `apt install rsync` or `dnf install rsync`).

The container image defaults to `ghcr.io/trevor-vaughan/megalinter-custom-flavor:latest` — override with `MEGALINTER_IMAGE=...` if you need a different image or tag.

### Vulnerability-DB caching

Trivy and grype download vulnerability databases on each run. By default the runner persists these databases in a host-side cache directory so they survive between runs. The cache directory is bind-mounted into the container at the `XDG_CACHE_HOME` target.

**Default path:** `${XDG_CACHE_HOME:-$HOME/.cache}/megalint/vuln-db`

Override with the `MEGALINT_VULN_CACHE` environment variable:

```bash
# Use a custom cache location
MEGALINT_VULN_CACHE=/var/cache/megalint task megalint:run

# Disable caching (old ephemeral behavior — fresh download every run)
MEGALINT_VULN_CACHE="" task megalint:run
```

In CI, the GitHub Actions composite action exposes a `vuln-cache-dir` input (defaults to `~/.cache/megalint/vuln-db`). Pair it with `actions/cache` for persistence across workflow runs — see the dogfooding workflow in `.github/workflows/megalinter.yml` for an example.

### Attestation verification

After pulling, the runner verifies image attestations using a mixed strategy — [cosign](https://docs.sigstore.dev/cosign/system_config/installation/) for SBOM, vulnerability scan, and repository scan attestations, and the [GitHub CLI](https://cli.github.com/) (`gh`) for SLSA provenance.

This split exists because the release pipeline uses two attestation backends: `cosign attest` writes OCI attestations to the container registry (verifiable with cosign anywhere), while `actions/attest-build-provenance` stores SLSA provenance in GitHub's Artifact Attestation API (only queryable with `gh attestation verify`). SLSA provenance uses the GitHub-native action because it generates the provenance predicate internally — there is no standalone predicate file to pass to `cosign attest`.

**Behavior by image origin and tool availability:**

| Image                      | cosign found                          | cosign missing              |
|----------------------------|---------------------------------------|-----------------------------|
| `ghcr.io/trevor-vaughan/*` | Hard-fail on any verification failure | Hard-fail (cosign required) |
| Any other image            | Warn on verification failure          | Warn and skip               |

When `gh` is not available, SLSA provenance verification is skipped (not counted as a failure). The three cosign attestations still provide strong supply-chain coverage. `gh` is pre-installed on GitHub Actions runners; in other environments, install it separately or accept the SLSA skip.

Override with environment variables:

```bash
# Skip verification entirely
MEGALINT_VERIFY=skip task megalint:run

# Force hard-fail for any image (not just trevor-vaughan)
MEGALINT_VERIFY_STRICT=true task megalint:run
```

In GitHub Actions, cosign is installed automatically by the composite action. Pass `verify: skip` to the action input to bypass verification (useful when bootstrapping before the first attested image is published):

```yaml
- uses: trevor-vaughan/megalint-config@latest # zizmor: ignore[unpinned-uses]
  with:
    verify: skip
```

In GitLab CI, set the `MEGALINT_VERIFY` variable on the job:

```yaml
megalint:
  extends: .megalint
  variables:
    MEGALINT_VERIFY: skip
```

For other environments, install cosign in your runner image or job setup — the verification script warns gracefully when cosign is not found (unless the image is `ghcr.io/trevor-vaughan/*`).

## Config Inheritance

This runner supports **MegaLinter config inheritance** using the `EXTENDS` directive to reduce maintenance overhead.

### Changed-files mode

`task megalint:changed` lints only the files changed vs. the default branch and skips repository-scoped linters (Checkov, DevSkim, Grype, Betterleaks, Secretlint, Trivy, TruffleHog) — they scan the whole repo regardless of the changed set, so they add no incremental value on a per-PR run.

There is no separate changed-files config file. The reduced linter set is derived at run time from `.mega-linter.yml` by `.taskfiles/scripts/changed-enable-linters.sh` (the enabled linters minus the `REPOSITORY_*` entries) and injected as an `ENABLE_LINTERS` environment variable, which MegaLinter merges last so it wins over the config chain. Because the normal config entry is still used, a target's `.mega-linter.local.yml` overrides continue to apply on changed runs.

### Creating a custom linter set

A target repo customises linting by shipping its own `.mega-linter.local.yml` that extends the shared config (see "Per-target overrides" below).

**To drop a few linters, subtract with `DISABLE_LINTERS`.** The shared config sets `ENABLE_DISABLE_LINTERS_PRIORITY: DISABLE`, so a disable wins over an inherited enable:

```yaml
EXTENDS: .mega-linter.shared.yml
DISABLE_LINTERS:
  - RUBY_RUBOCOP
  - SPELL_LYCHEE
```

**To define the set from scratch, replace `ENABLE_LINTERS` wholesale:**

```yaml
EXTENDS: .mega-linter.shared.yml
ENABLE_LINTERS:
  - LINTER_ONE
  - LINTER_TWO
```

> **Changed in MegaLinter 10.** Previously `DISABLE_LINTERS` had no effect on anything the parent config already enabled — MegaLinter checked `ENABLE_LINTERS` first and never evaluated `DISABLE_LINTERS` for those linters — so restating the whole list was the only option. The `ENABLE_DISABLE_LINTERS_PRIORITY` setting (new in v10) removes that limitation. Note the flip side: a linter named in _both_ lists is now silently switched **off**.

CI validates the shared config on every change (`tests/test_config_sanity.py`, run via `task dev:test:config`): every enabled/disabled key must be a real MegaLinter linter our slim flavor can install, and the changed-files extractor's output is pinned to `.mega-linter.yml` minus the `REPOSITORY_*` entries so a reformat can't silently change it. Run it locally with `task flavor:clone && task dev:test:config`.

## Per-target overrides

A target repo can supply its own files at the workspace root to override the shared defaults:

- **`.mega-linter.local.yml`** — recommended. The runner mounts this as the MegaLinter entry point and exposes the shared config alongside it as `.mega-linter.shared.yml`. Your local file must extend the shared one:

  ```yaml
  # .mega-linter.local.yml in the target repo
  EXTENDS: .mega-linter.shared.yml

  # To remove a few linters, subtract them. The shared config sets
  # ENABLE_DISABLE_LINTERS_PRIORITY: DISABLE, so this wins over the
  # inherited ENABLE_LINTERS.
  DISABLE_LINTERS:
    - RUBY_RUBOCOP

  # Or, to define the set from scratch, replace ENABLE_LINTERS wholesale:
  # ENABLE_LINTERS:
  #   - BASH_SHELLCHECK
  #   - BASH_SHFMT
  ```

- **`.mega-linter.yml`** — if the target already has its own top-level config, the runner respects it and skips mounting the shared one.

- **Sub-configs** (anything in `.mega-linter.d/`) — same rule: if the target supplies its own copy at its repo root, the runner uses the target's; otherwise the shared copy from `.mega-linter.d/` is overlaid.

Adding a new shared sub-config: drop the file into `.mega-linter.d/`. The runner auto-discovers everything in that directory — no code or Taskfile changes required.

### Link-check exclusions

`SPELL_LYCHEE` reads links literally, which produces failures for URLs that cannot resolve as written:

- URLs assembled at runtime. A shell `${VAR}` is never substituted, and a GitHub Actions `${{ ... }}` expression truncates at the `$` because `{` is not a valid URL character — so `https://github.com/${{ github.repository }}` is checked as `https://github.com/$` and 404s.
- Namespace identifiers that look like links, such as the in-toto predicate type URIs passed to `cosign attest --type=`. `cosign.sigstore.dev` has no DNS record at all.
- Local and non-routable addresses in example URLs: `localhost`, loopback and unspecified (`127.0.0.0/8`, `0.0.0.0`, `[::1]`, `[::]`), private and link-local ranges (RFC 1918, `169.254.0.0/16`, IPv6 `fc00::/7` and `fe80::/10`), and reserved TLDs (`.test`, `.example`, `.invalid`, `.local`, `.internal`, `.home.arpa`). Nothing answers for these in the linter container.

The shared `.mega-linter.d/.lycheeignore` excludes all three classes. Each line is a regular expression matched against the extracted URL.

Note the override semantics differ from the other sub-configs in one respect: lychee reads a single `.lycheeignore`, so a target repo that ships its own **replaces** the shared one rather than extending it. Copy the shared entries across before adding your own — this repo's root `.lycheeignore` is an example of that pattern.

## Working with SARIF output

`SARIF_REPORTER: true` is enabled by default, so every run emits `megalinter-reports/megalinter-report.sarif`. Two helpers are available:

```bash
# Strip empty runs — keep only linters that actually reported findings
task megalint:sarif-open

# Split the SARIF into one markdown file per linter, plus an AGENTS.md
# briefing for LLM-driven remediation
task megalint:sarif-chunk

# Both honour TARGET when you've linted a different repo:
task megalint:sarif-chunk TARGET=/path/to/other/repo
```

The chunked output lands in `megalinter-reports/llm-sarif/`. Each file is self-contained and can be handed to a worker (sub-agent, parallel job, or sequential pass — whatever your agent harness supports) for fix-up — see `.taskfiles/scripts/templates/megalinter-agents.md` for the recommended workflow.

## Continuous integration

`.github/workflows/megalinter.yml` runs the same linter in CI on PRs targeting `main` and on a weekly schedule. The workflow consumes the local composite action at `action.yml` — making the repo its own first consumer.

The workflow:

- Lints the diff on pull requests (`validate-all-codebase: false`) and the full tree on the weekly schedule (`validate-all-codebase: true`), which refreshes the Code Scanning baseline for `main`. There is no push trigger: a feature-branch push is already covered by its pull request, and pushes to `main` or tags would lint zero changed files (diff base == head).
- Uploads `megalinter-reports/` (which contains `mega-linter.log`) as a workflow artifact for download.
- Uploads the SARIF report to GitHub Code Scanning so findings appear in the Security tab and as inline PR annotations, gated on the run's `sarif-has-results` output (an empty-runs SARIF is rejected by the upload API).
- Verifies image attestations (SLSA provenance, SBOM, vulnerability scan, repository scan) via cosign and the GitHub CLI before running the linter.

### Using in another GitHub repo

Add to your `.github/workflows/megalinter.yml`:

```yaml
jobs:
  megalinter:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write
      pull-requests: write
    steps:
      - uses: actions/checkout@v6
        with: { fetch-depth: 0 }

      - id: megalint
        uses: trevor-vaughan/megalint-config@latest # zizmor: ignore[unpinned-uses]
        with:
          validate-all-codebase: ${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}

      - uses: actions/upload-artifact@v7
        if: ${{ success() || failure() }}
        with:
          name: megalinter-reports
          path: |
            ${{ steps.megalint.outputs.reports-dir }}
            mega-linter.log

      # Gate on sarif-has-results: the upload API rejects a SARIF with an
      # empty `runs` array, which happens when a changed-files run matches
      # no lint-relevant files.
      - uses: github/codeql-action/upload-sarif@v4
        if: ${{ (success() || failure()) && steps.megalint.outputs.sarif-has-results == 'true' }}
        with:
          sarif_file: ${{ steps.megalint.outputs.sarif-file }}
```

Inputs: `working-directory`, `validate-all-codebase`, `megalinter-image`, `reports-dir`, `pull-policy`, `verify`, `vuln-cache-dir`, `github-comment`, `extra-env-vars`, `timeout-minutes` (default 45). Outputs: `reports-dir`, `sarif-file`, `sarif-has-results`. See `action.yml` for defaults.

`extra-env-vars` lets you forward additional host environment variable **names** into the container on top of the built-in allowlist — whitespace-, comma-, or newline-separated (e.g. `GOPROXY GONOSUMCHECK`). Set the values themselves at the job or workflow level; only the listed names that are actually set are forwarded. Names only — `NAME=VALUE` pairs are intentionally unsupported so secrets stay out of workflow YAML.

Go modules that require a newer Go than the image ships work out of the box: the flavor image defaults to `GOTOOLCHAIN=auto`, so golangci-lint fetches the required toolchain on demand. Override it (e.g. `GOTOOLCHAIN=local`) by adding `GOTOOLCHAIN` to `extra-env-vars` and setting it in your job env.

### Using in a GitLab repo

See [`ci/gitlab/README.md`](ci/gitlab/README.md) for the full recipe.

Short form:

```yaml
include:
  - remote: "https://raw.githubusercontent.com/trevor-vaughan/megalint-config/latest/ci/gitlab/megalint.yml"

megalint:
  extends: .megalint
  variables:
    MEGALINT_REF: "latest"
    # Optional: cache via GitLab Dependency Proxy
    MEGALINTER_IMAGE: "${CI_DEPENDENCY_PROXY_GROUP_IMAGE_PREFIX}/trevor-vaughan/megalinter-custom-flavor:latest"
```

## Custom Flavor Image

This repo builds a custom MegaLinter flavor image and publishes it to the GitHub Container Registry. The image is a thin layer on top of the upstream `ghcr.io/oxsecurity/megalinter:v10` base, with the linter selection from `.mega-linter.yml` baked in.

### Image location

```
ghcr.io/trevor-vaughan/megalinter-custom-flavor
```

### Tagging scheme

Each release publishes three tags:

| Tag            | Example          | Meaning                                                  |
|----------------|------------------|----------------------------------------------------------|
| `latest`       | `latest`         | Most recent build from `main`                            |
| `<semver>`     | `10.2.0`         | Matches the upstream MegaLinter version used as the base |
| `sha-<commit>` | `sha-abc1234...` | Pinned to the exact commit that triggered the build      |

Pin to a semver tag for reproducibility; use `latest` only in development or when you want automatic upstream tracking.

### When the image is built

| Trigger  | Branch | Condition                                            |
|----------|--------|------------------------------------------------------|
| Push     | `main` | Changes to `.mega-linter.yml`                        |
| Schedule | `main` | Weekly (Sunday 6 AM UTC)                             |
| Manual   | any    | `workflow_dispatch` with optional `base_image` input |

### Supply-chain attestation

Every published image includes:

- **SLSA provenance** (`actions/attest-build-provenance`) — records the build inputs, runner environment, and source commit. Stored in GitHub's Artifact Attestation API (verified with `gh attestation verify`).
- **SBOM** (`anchore/sbom-action` + `cosign attest`) — SPDX-JSON inventory of all packages in the image. Attested via cosign with a signing config that excludes Rekor tlog URLs (the SBOM exceeds Rekor's 16 MiB limit, so it skips the transparency log but is still cryptographically signed and pushed to the OCI registry).
- **Image vulnerability scan** (`aquasecurity/trivy-action` + `cosign attest`) — scans the published image for OS and language-level CVEs. Critical and high severity findings fail the build. The SARIF result is attested to the image digest via cosign with the same no-tlog signing config.
- **Repository scan** (MegaLinter + `cosign attest`) — runs the full MegaLinter suite against the repository source and attests the SARIF output to the image digest via cosign with the same no-tlog signing config.

Verify SLSA provenance with the GitHub CLI:

```bash
gh attestation verify \
  oci://ghcr.io/trevor-vaughan/megalinter-custom-flavor:latest \
  --owner trevor-vaughan
```

Verify cosign-attested attestations (SBOM, vuln scan, repo scan):

```bash
# SBOM
cosign verify-attestation \
  --certificate-identity-regexp='https://github.com/trevor-vaughan/megalint-config/.*' \
  --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
  --type='https://spdx.dev/Document' \
  ghcr.io/trevor-vaughan/megalinter-custom-flavor:latest

# Vulnerability scan
cosign verify-attestation \
  --certificate-identity-regexp='https://github.com/trevor-vaughan/megalint-config/.*' \
  --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
  --type='https://cosign.sigstore.dev/attestation/vuln/v1' \
  ghcr.io/trevor-vaughan/megalinter-custom-flavor:latest

# Repository scan
cosign verify-attestation \
  --certificate-identity-regexp='https://github.com/trevor-vaughan/megalint-config/.*' \
  --certificate-oidc-issuer='https://token.actions.githubusercontent.com' \
  --type='https://megalinter.io/attestation/repo-scan/v1' \
  ghcr.io/trevor-vaughan/megalinter-custom-flavor:latest
```

### Pulling the image

Pull the image directly:

```bash
docker pull ghcr.io/trevor-vaughan/megalinter-custom-flavor:latest
```

Or reference it in a CI workflow:

```yaml
container: ghcr.io/trevor-vaughan/megalinter-custom-flavor:10.2.0
```

### Validation workflow

PRs that touch `.mega-linter.yml`, `scripts/**`, `tests/**`, `pyproject.toml`, or `uv.lock` trigger the validation workflow, which generates the flavor, builds a test Docker image, and runs a smoke test — all without pushing to the registry.

## Contributing

Before opening a PR, run the linter locally:

```bash
task megalint:run
```

Fix what you can with `APPLY_FIXES=all`, address the rest by hand, and commit. The CI workflow runs the same configuration, so a clean local run is a strong signal that CI will pass.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
