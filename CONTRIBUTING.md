# Contributing

This project maintains OpenWrt firmware for the JioRouter AX6000 JIDU6111. Prefer small, understandable changes that address a real problem. Preserve device compatibility, recovery and the lightweight base firmware.

## Start here

- [User documentation](docs/README.md) describes supported workflows.
- [Build guide](docs/building.md) covers Linux/WSL2 setup and compilation.
- [Patch catalog](docs/patches.md) and [platform provenance](sources/jidu6111-driver-audit.md) explain downstream changes.
- [Agent instructions](AGENTS.md) give scoped execution rules for automated contributors.

The permanent source branch is `main`. Fork the repository if you do not have write access, clone your fork (or the repository for local exploration), and create a topic branch from the current upstream main. Check open issues and PRs before starting an overlapping change. Keep your commits focused; use a separate worktree if working on multiple changes.

```sh
git switch -c my-change
```

Run this from a clean checkout of the intended base. The [build guide](docs/building.md) covers the initial clone and generated source tree.

## Repository layout

| Path | Purpose |
| --- | --- |
| `config/` | Canonical firmware configuration |
| `sources/` | Pinned OpenWrt, feed overlays, board files, patches and supplemental recipes |
| `Makefile`, `scripts/` | Build, installation, verification and release tooling |
| `scripts/tests/` | Regression tests |
| `docs/` | User guides and engineering reference |
| `.github/`, `.coderabbit/` | CI and review configuration |

Edit tracked inputs, not generated OpenWrt/SDK trees. Keep upstream revisions immutable and maintain patch dependencies and attribution. Use the existing build and package tooling instead of introducing parallel workflows.

## Build and test

Follow [local building](docs/building.md) for host prerequisites, storage, tools and configuration. A standard build uses `make host-deps`, `make feeds`, `make configure` and `make build`.

Before opening a PR, run the applicable checks:

```sh
git diff --check
make test-release
make patch-report
```

Use the validation guidance in the build, package or hardware guide for the affected component. State which tests were skipped and why. Compilation and fixtures do not establish physical-router behavior. Never claim hardware testing that was not performed.

## Submit a change

Open a focused draft PR with the problem, implementation, test results and compatibility/recovery implications. Link related changes and include the tested revision. Keep changes small enough to review (aim for at most 140 files), splitting at meaningful boundaries. Address review findings with evidence and avoid overwriting concurrent work.

Maintain user guidance when behavior changes. Write task-oriented guides and link technical details rather than duplicating them. Claims about a published firmware must match that release, not merely the current source.

Production signing, release publication, changes to trust, destructive cleanup and live router changes require specific authorization. Follow [release operations](docs/release-operations.md) for maintainer procedures; passing CI alone is not publication authority.

## Report bugs

Use [GitHub issues](https://github.com/NICxKMS/openwrt-jidu6111/issues) with the exact release/build, radio profile, reproduction steps, expected/observed behavior and relevant sanitized logs. For build failures, include host environment, source revision, command and first actionable error. Never post private keys, credentials, recovery data or private telemetry.
