# JIDU6111 engineering instructions

## Scope and workflow

- Maintain one permanent source branch, `main`. Use temporary branches and isolated worktrees. Preserve unrelated local edits. File reviewed changes as PRs; merge only with maintainer authorization.
- Keep the repository focused on JIDU6111 firmware, build tooling, signed APK distribution and the local package installer. Nicx Router Monitor owns its agent, LuCI application and hosted service; consume its pinned feed.
- Use the single canonical GCC configuration for dual-band and WCSS-off. Favor practical resource-efficient native builds over additional infrastructure. Keep persistent caches and release SDKs independent of disposable workspaces.

## Correctness and release safety

- Pin OpenWrt, feeds and official compiler/tool layers. Review effective source changes, patch order, board calibration, driver interfaces and recovery behavior. Maintain the patch inventory, [patch catalog](docs/patches.md) and upstream attribution.
- Preserve board, target, architecture, full kernel APK version, exact build identity and signing trust. Never disclose private keys or disable signature or board validation.
- Stable is the exact production installation; Development is the active prerelease. Promote tested bytes, not a rebuild. Preserve verified recovery assets and immutable source tags.
- Never flash, alter router settings or publish releases without authorization. Retain recoverability and public-safe evidence.

## Verification

Run `make test-release` and `make patch-report`. Exercise relevant native preparation, configuration, artifact checks and package behavior. State which checks actually ran; host tests do not establish physical-router performance. Record limitations and keep documentation aligned with the current implementation.

Read [building](docs/building.md), [packages](docs/packages.md), [release operations](docs/release-operations.md) and [hardware testing](docs/hardware-testing.md) for operational contracts.
