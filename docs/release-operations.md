# Firmware releases

Use one permanent source branch, `main`, and temporary branches and worktrees for tasks. Stable is the exact production installation and appears as GitHub Latest. Development is the single active prerelease. Overlap is allowed while verifying replacement and retaining recovery files. Keep source tags immutable, including after retiring binary releases.

Use `vMAJOR.MINOR.PATCH` for Stable and `vMAJOR.MINOR.PATCH-dev.N` for its candidates, starting at 1. Increment MAJOR for a breaking device or upgrade change, MINOR for substantial firmware, kernel or driver features, and PATCH for smaller compatible fixes. APK compatibility uses actual build identity, architecture, kernel ABI where required, dependencies and signing trust.

## GitHub cutover

After merging the PR with source ancestry intact and verifying CI on `main`, make `main` the default. Require **Required repository checks** on `main`, block force pushes and deletions, and retain immutable releases. Protect updates and deletions of version tags, including during draft staging, while allowing the maintainer to create version tags. The current public repository can use required environment reviewers. Configure `firmware-release` for `main`, require the maintainer reviewer, allow self-approval for the solo maintainer, and disable bypass. Set environment variable `JIDU6111_RELEASE_MAINTAINER` to the reviewer's login and repository variable `JIDU6111_FIRMWARE_KEY_SHA256` to the exact approved public PEM SHA-256. [GitHub environment protection](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) · [Immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)

Use the operator commands and the protected workflow as the sole writers to managed releases. Keep manual draft edits and retirement out of a publication in progress. GitHub serializes the protected workflow and permits metadata edits after publication. Draft asset and source verification and the publication request use separate API calls. Remove unnecessary write integrations. Retire old source refs independently, only after checking their unique commits, open PRs and worktrees.

## Build and publish Development

```sh
make build-firmware SIGNING_KEY=/private/firmware.pem OUTPUT=/linux/path/dev-assets JOBS=4
make release-dev TAG=v1.1.0-dev.1 OUTPUT=/linux/path/dev-assets NOTES=/path/dev-notes.md
```

The build uses `COMMIT=HEAD` by default. Set `COMMIT` to the exact Git SHA when staging artifacts from an earlier checkout. Publication requires the source to be reachable from `main`. Build once for two sysupgrade images, two initramfs FITs, one signed feed, one manifest and build information. Record real hardware results and known issues in the notes and identify the exact image tested.

The authenticated GitHub CLI stages the complete asset set in a draft. The read-only workflow job verifies the Git source, artifact hashes, actual radio device trees, kernel, and signed APKs and index. Review that job and the release notes before approving the separate publication job. It verifies the public downloads before making the release eligible. If a draft upload is interrupted, rerun with the same files and tag. If publication is pending after the public check fails, rerun that workflow with the same inputs. Use a fresh version tag when changing bytes.

Keep the source and manifest with the original verified bytes. The source pins, resolved configs, toolchain and signing information support rebuilding and diagnosis. A resumed workspace keeps its build identity. Independent builds receive a new identity. Preserve the original bytes for recovery.

## Promote the installed image to Stable

Install and test the intended candidate with authorization. Record the exact production image, observed build ID, full kernel package version and [hardware results](hardware-testing.md). Keep the current production and recovery assets locally before changing releases.

```sh
gh release download v1.1.0-dev.1 --dir /linux/path/dev-assets
make promote COMMIT=SOURCE_SHA TAG=v1.1.0 DEV=v1.1.0-dev.1 \
  OUTPUT=/linux/path/dev-assets EVIDENCE=/path/hardware-evidence.json NOTES=/path/stable-notes.md
```

Promotion stages a separate directory and adds evidence and manifest status. It keeps the exact Development firmware, recovery and APK bytes. The protected workflow verifies them against the immutable Development release. The produced manifest identifies the production radio and the alternate's actual status. Approve Stable only after confirming the recorded production installation. An available alternate with `not-tested` is a build-verified alternative.

### Retire a superseded release

`make release-dev` checks or saves the active candidate under `$JIDU6111_BUILD_ROOT/recovery/<tag>`. The approved job retires that exact release only after the replacement passes public download verification. Set `KEEP_DEVELOPMENT=1` if the previous candidate is still installed for testing, selected for promotion or otherwise needs to stay public. If the archive or retirement fails, the previous candidate remains available. Use this command to preview manual retirement or retry it after a failed cleanup. Repeat with `--apply` to retire the exact release. Use `--channel stable` for retiring the previous Stable after confirming the replacement is production and GitHub Latest. Use `--channel development` with a Stable replacement only for that Stable's own promoted candidate. Keep the offline copy after retirement.

```sh
python3 scripts/release_workflow.py retire --channel development \
  --tag v1.1.0-dev.1 --replacement v1.1.0-dev.2 --directory /offline/dev.1
```

An unsuccessful retirement leaves the verified replacement available. GitHub keeps the tag locked while its immutable release exists. After retirement, retain the tag under tag protections. GitHub does not allow reuse of an immutable release's tag name. [GitHub release immutability](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)

## Installed production baseline

Download the original 6.18.60 image and matching signed APK feed from [Stable v1.0.0](https://github.com/NICxKMS/openwrt-jidu6111/releases/tag/v1.0.0). Its image is OpenWrt `r0+38470-c3af7ee2f2`, board `jiorouter,ax6000-jidu6111`, target `qualcommbe/ipq95xx`, architecture `aarch64_cortex-a53`, and kernel APK `6.18.60~eba97b3f0429a487f7b0fdcbc66d5e11-r1`. The image SHA-256 is `ed9a73340ef5450dd2dbc801c72478e0ec451bbf379093b821716a1c7cc919df`. The signed index SHA-256 is `155ffbfcf8c43aa472c336375ce940944e146e66d159bfb544ed6be5acb36877`. The embedded public PEM fingerprint is `61cefccbed48410fdff2fb4c3cad40e03676439b17ac9058ae71c6ec614b5420`.

The [archived distribution](https://github.com/NICxKMS/openwrt-jidu6111/tree/archive/router-6.18.60) records image source `d2e7f9259b31074846f04d6de1970ac2b9600d1c` and the updated collectd APK source `738a13719aeba1853f693ddad84e176a74b3fb86`. Keep those sources and the snapshot for corresponding source and recovery. The installed baseline already has the current board ID. Start with the dual-band candidate and run the [installation checks](../README.md#install-on-the-router). For rollback, use the exact archived sysupgrade image and matching feed. Preserve the separately held board transition and RAM-boot files where needed.

## Build storage and maintenance

Use native Linux storage under WSL2 for compilation and caches. Keep backups and exported binaries on a Windows volume if needed. The previous clean GCC build consumed 23.5 GiB at its sampled high-water mark, including downloads and excluding SDK generation. Plan for over 25 GiB free for a fresh build, with additional room for the SDK. The launcher starts at four jobs and writes wall time and peak process RSS to the build log. Use `JOBS` to override. The 6- and 8-job settings have not been benchmarked against that baseline.

`make build` uses OpenWrt's existing stamps, compiler, host tools and Go build cache. Local builds use their configured tree. Run `make build-firmware` with the same build inputs, host and key after a failure to reuse the locked canonical workspace. Use `CLEAN=1` for a separate independent build, or `KEEP_FAILED=1` to preserve disposable failure diagnostics. Fresh release asset collection can be retried without discarding the completed compiler or kernel state. A commit containing only documentation or CI changes does not require a firmware build. If you explicitly build it, identical source, configuration and build-tool inputs can reuse the existing workspace; the resulting source commit and build ID are still distinct. When only the canonical package selection changes, the persistent builder resolves the next configuration before touching the active one. Pure userspace additions retain native target objects; removal, selection changes and kernel-related additions run native `clean` to avoid stale APKs while retaining the host tools and toolchain. Changes to other resolved settings, source pins, patches, build tooling, host or key still require a fresh workspace. Persistent workspaces advance only to descendant commits. A partially interrupted config refresh resumes with the same requested commit. Do not force incompatible outputs into the signed feed. Use the local builder for iterative package and configuration work; it retains native incremental state until explicitly cleaned. OpenWrt's `clean` removes target output, `targetclean` also removes the target toolchain, and `dirclean` also removes host tools. The repository does not strip toolchain intermediates or use `AUTOREMOVE` for the persistent firmware build.

The default private workspace is `~/.local/state/jidu6111/builds`. `JIDU6111_BUILD_ROOT` changes it and release output must be on the same filesystem. `JIDU6111_DOWNLOAD_CACHE` defaults to its `downloads` subdirectory. It shares downloaded archives and the Go module cache across the repository's local build commands, with one writer at a time. `JIDU6111_OPENWRT_REFERENCE` can reuse pinned Git objects from a complete OpenWrt checkout. Local `CCACHE=1` enables content-checked compiler caching with compression and a 2 GiB limit by default. Release generation and ordinary local builds skip saving the extra pair of rootfs cache copies, preserving the two live root filesystems OpenWrt uses for images. Local `ROOTFS_CACHE=1` opts back in. `make clean-local` invokes native OpenWrt `clean` under the checkout lock, removing generated target outputs while retaining sources, downloads, host tools and cross-toolchain. Export any needed local recovery images and APK feeds first.

Run `make storage-report` to see workspace, download and SDK usage. `make cleanup` previews abandoned scratch removal. Add `PRIMARY=1` when replacing a sealed canonical workspace and use `APPLY=1` only after inspecting the list. Cleanup skips locked workspaces and keeps SDKs, shared downloads and recovery copies. Normal release and supplemental package builds automatically reap only unlocked scratch explicitly marked disposable by the builder. Workspaces intentionally retained with `KEEP_FAILED=1` and older unmarked scratch are left for explicit cleanup. Keep required archives backed up independently of WSL. Use `make patch-report` and the scoped patch preparation job for kernel or networking changes. `make prune-sdk` previews SDKs for retired Development tags whose verified local recovery assets still exist; `make prune-sdk APPLY=1` removes only those archives. Public and draft releases, the active workspace, its last successful build and unknown unpublished candidates are protected. Run it after retiring a candidate you no longer use for testing. Native SDK compression for new builds is bounded to two threads at zstd level 8 rather than all threads at ultra level 20. This trades some compressed archive size for lower expected CPU and RAM use; actual build savings have not been benchmarked.


The GitHub workflow is intentionally verification-only: the prior 23.5 GiB clean build high-water mark exceeds the nominal 14 GB standard Linux runner storage. The repository has no Actions caches; a full build-tree cache would exceed the default 10 GB cache allowance and would add compression and restore work. Native local reuse is preferable. Documentation-only CI skips native tool installation and feed preparation; build-related changes retain the relevant checks. See [runner specifications](https://docs.github.com/en/actions/reference/runners/github-hosted-runners), [cache limits](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching), and [artifact retention](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository). No paid cache or runner is required.
