# 🚀 Release Management

The harness follows the `library` release scheme: each release is tagged with a SemVer version `vX.Y.Z` and published as a GitHub release.

## 🔢 Semantic versioning

Follow [semantic versioning](https://semver.org/):

- **Major** (1.0.0): Breaking changes to fixtures or API
- **Minor** (0.2.0): New features, backward compatible
- **Patch** (0.1.1): Bug fixes, backward compatible

Examples:

- Fixture signature changes: **Major**
- New fixture added: **Minor**
- Docker configuration improvements: **Minor**
- Bug fix in API client: **Patch**
- Documentation updates: **Patch**

## 📦 Creating a release

A maintainer cuts each release by hand with the `Create Release` workflow:

1. Go to Actions → "Create Release"
2. Click "Run workflow"
3. Enter the version number (for example `0.2.0`)
4. Choose whether to publish immediately or create a draft

The workflow then:

1. Updates the version in `pyproject.toml`
2. Regenerates `uv.lock` with the new version
3. Commits and pushes both files to `main` as the `headlesstarry-release-manager` App, the one actor the org checks ruleset lets bypass it
4. Creates the git tag `v<version>` and the GitHub release, with generated release notes

## 📥 After a release

Downstream projects install a specific release by pinning its tag:

```toml
[dependency-groups]
dev = [
    "ha-integration-test-harness @ git+https://github.com/HeadlessTarry/HomeAssistant-Test-Harness.git@v0.2.0",
]
```

## 🔄 Continuous integration

The CI workflow runs on every pull request and push to `main`. Its `✅ Checks` job runs `./run_checks.sh` and uploads `coverage.xml`, `🔍 SonarQube Scan` analyses it, and `🚦 Required Checks` is the gate the org checks ruleset requires.

On pull requests, the scan waits for the SonarQube quality gate, so `🚦 Required Checks` covers Sonar's verdict as well as the scan. The scan is capped at 5 minutes; if the verdict arrives later, use **Re-run failed jobs**. On pushes to `main` the scan does not wait, so a failed gate does not block later jobs.

The `🤖 Auto-Merge` job runs last. It needs `🚦 Required Checks` to succeed, then calls the reusable workflow in `HeadlessTarry/.github`, which approves and merges (or enables auto-merge on) a Dependabot pull request. It is skipped on human pull requests and on pushes to `main`.
