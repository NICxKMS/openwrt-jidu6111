# Firmware releases

Use one permanent source branch, `main`, and temporary branches and worktrees for tasks. Stable is the exact production installation and appears as GitHub Latest. Development is the single active prerelease. Overlap is allowed while verifying replacement and retaining recovery files. Keep source tags immutable, including after retiring binary releases.

Use `vMAJOR.MINOR.PATCH` for Stable and `vMAJOR.MINOR.PATCH-dev.N` for its candidates, starting at 1. Increment MAJOR for a breaking device or upgrade change, MINOR for substantial firmware, kernel or driver features, and PATCH for smaller compatible fixes. APK compatibility uses actual build identity, architecture, kernel ABI where required, dependencies and signing trust.

## GitHub cutover

After merging the PR with source ancestry intact and verifying CI on `main`, make `main` the default. Require **Required repository checks** on `main`, block force pushes and deletions, and retain immutable releases. Protect updates and deletions of version tags, including during draft staging, while allowing the maintainer to create version tags. The current public repository can use required environment reviewers. Configure `firmware-release` for `main`, require the maintainer reviewer, allow self-approval for the solo maintainer, and disable bypass. Set environment variable `JIDU6111_RELEASE_MAINTAINER` to the reviewer's login and repository variable `JIDU6111_FIRMWARE_KEY_SHA256` to the exact approved public PEM SHA-256. [GitHub environment protection](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) · [Immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)

Use the operator commands and the protected workflow as the sole writers to managed releases. Keep manual draft edits and retirement out of a publication in progress. GitHub serializes the protected workflow and permits metadata edits after publication. Draft asset and source verification and the publication request use separate API calls. Remove unnecessary write integrations. Retire old source refs independently, only after checking their unique commits, open PRs and worktrees. Keep the `router` branch and its recovery artifacts.

## Build and publish Development

```sh
make build-firmware SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/dev-assets JOBS=4
make release-dev TAG=v1.1.0-dev.1 OUTPUT=/linux/path/dev-assets NOTES=/path/dev-notes.md
```

The build uses `COMMIT=HEAD` by default. Set `COMMIT` to the exact Git SHA when staging artifacts from an earlier checkout. Publication requires the source to be reachable from `main`. Build once for two sysupgrade images, two initramfs FITs, one signed feed, one manifest and build information. Record real hardware results and known issues in the notes and identify the exact image tested.

The authenticated GitHub CLI stages the complete asset set in a draft and dispatches the protected workflow. Review the notes and requested manifest hash before approving. The workflow verifies the Git source, artifact hashes, actual radio device trees, kernel, and signed APKs and index. It verifies the public downloads before making the release eligible. If a draft upload is interrupted, rerun with the same files and tag. If publication is pending after the public check fails, rerun that workflow with the same inputs. Use a fresh version tag when changing bytes.

Keep the source and manifest with the original verified bytes. The source pins, resolved configs, toolchain and signing information support rebuilding and diagnosis. The build identity is generated for each build and a byte-for-byte rebuild is unspecified.

## Promote the installed image to Stable

Install and test the intended candidate with authorization. Record the exact production image, observed build ID, full kernel package version and [hardware results](hardware-testing.md). Keep the current production and recovery assets locally before changing releases.

```sh
gh release download v1.1.0-dev.1 --dir /linux/path/dev-assets
make promote COMMIT=SOURCE_SHA TAG=v1.1.0 DEV=v1.1.0-dev.1 \
  OUTPUT=/linux/path/dev-assets EVIDENCE=/path/hardware-evidence.json NOTES=/path/stable-notes.md
```

Promotion stages a separate directory and adds evidence and manifest status. It keeps the exact Development firmware, recovery and APK bytes. The protected workflow verifies them against the immutable Development release. The produced manifest identifies the production radio and the alternate's actual status. Approve Stable only after confirming the recorded production installation. An available alternate with `not-tested` is a build-verified alternative.

### Retire a superseded release

If a candidate is installed, selected for promotion or needed for recovery, defer retirement or preserve its exact assets and source locally. Once a newer candidate is publicly verified, use this command to check retirement. Repeat with `--apply` to retire the exact release. Use `--channel stable` for retiring the previous Stable after confirming the replacement is production and GitHub Latest. Use `--channel development` with a Stable replacement only for that Stable's own promoted candidate. Keep the offline copy after retirement.

```sh
python3 scripts/release_workflow.py retire --channel development \
  --tag v1.1.0-dev.1 --replacement v1.1.0-dev.2 --directory /offline/dev.1
```

An unsuccessful retirement leaves the verified replacement available. GitHub keeps the tag locked while its immutable release exists. After retirement, retain the tag under tag protections. GitHub does not allow reuse of an immutable release's tag name. [GitHub release immutability](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)

## Installed production baseline

Keep the current 6.18.60 distribution on the [pinned router branch snapshot](https://github.com/NICxKMS/openwrt-jidu6111/tree/5172b4331899c176ccc9f67ae6f410be91b7b787) until the new production installation is verified. Its image is OpenWrt `r0+38470-c3af7ee2f2`, board `jiorouter,ax6000-jidu6111`, target `qualcommbe/ipq95xx`, architecture `aarch64_cortex-a53`, and kernel APK `6.18.60~eba97b3f0429a487f7b0fdcbc66d5e11-r1`. The image SHA-256 is `ed9a73340ef5450dd2dbc801c72478e0ec451bbf379093b821716a1c7cc919df`. The signed index SHA-256 is `155ffbfcf8c43aa472c336375ce940944e146e66d159bfb544ed6be5acb36877`. The embedded public PEM fingerprint is `61cefccbed48410fdff2fb4c3cad40e03676439b17ac9058ae71c6ec614b5420`.

The snapshot records image source `d2e7f9259b31074846f04d6de1970ac2b9600d1c` and the updated collectd APK source `738a13719aeba1853f693ddad84e176a74b3fb86`. Keep those sources and the snapshot for corresponding source and recovery. The installed baseline already has the current board ID. Start with the dual-band candidate and run the [installation checks](../README.md#install-on-the-router). For rollback, use the exact archived sysupgrade image and matching feed. Preserve the separately held board transition and RAM-boot files where needed.

## Build storage and maintenance

Use native Linux storage under WSL2. Local builds reuse the toolchain and package objects. Run concurrent changes in separate worktrees so their configurations and build outputs stay isolated. For release builds use a private `JIDU6111_BUILD_ROOT` and output on the same filesystem. Use `KEEP_FAILED=1` to retain failed intermediates without the signing-key link. For a local Git copy of upstream, set `JIDU6111_OPENWRT_REFERENCE` to a complete checkout containing the first pinned parent.

Use `make storage-report` for workspace usage and `make cleanup` to preview abandoned scratch removal. Run cleanup with `APPLY=1` only after inspecting the list. It skips locked builds. Keep original keys and recovery files outside scratch. For package changes, use `make package` and test dependency resolution. For device changes, rebuild the affected image. For kernel or configuration changes, rebuild firmware and matching modules and recheck ABI. Use `make patch-report` for provenance and the scoped patch preparation job for kernel and networking changes.
