# Release operations

Maintainer runbook. For downloading, installing or recovering firmware, use the [user guides](README.md#use-the-firmware).

## Release model

The permanent source branch is `main`. Use temporary branches and isolated worktrees for development, review and fixes. Releases are immutable snapshots of reviewed source.

| Channel | GitHub representation | Meaning |
| --- | --- | --- |
| Stable | Latest release, `vMAJOR.MINOR.PATCH` | Exact confirmed production firmware |
| Development | Prerelease, `vMAJOR.MINOR.PATCH-dev.N` | Single active candidate for testing |

Start candidate numbering at 1. Increase MAJOR for breaking device or upgrade changes, MINOR for substantial firmware features and PATCH for compatible fixes. A release version is not a package ABI guarantee: compatibility is determined by the build ID, architecture, full kernel package version, dependencies and signing trust.

The intended retained public set is one Stable and one active Development. During publication, testing or promotion, temporary overlap protects recoverability. Keep immutable source tags and exact local recovery assets.

## Maintainer setup

- Set `main` as the default branch. Require **Required repository checks**, protect against force pushes/deletions and protect version tags against mutation/deletion.
- Enable immutable releases. Configure the `firmware-release` environment for `main` with a required maintainer reviewer, self-approval allowed for a solo maintainer and bypass disabled.
- Set environment variable `JIDU6111_RELEASE_MAINTAINER` to the reviewer's login and repository variable `JIDU6111_FIRMWARE_KEY_SHA256` to the approved public PEM SHA-256.
- Install/authenticate GitHub CLI with maintainer access. Keep the unencrypted OpenWrt EC APK key private (mode 600) outside the repository. Back it up encrypted offline. Use a private account-owned build root (mode 700) on the Linux filesystem.
- Use the operator and protected workflow as the release writers. Do not edit staged assets or retire releases concurrently with publication.

See [GitHub environment protection](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) and [immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases).

## Build the Development candidate

After source review, CI and local prerequisites, select the exact commit reachable from `main`. Use an unused version tag. The following tag and paths are examples:

```sh
make build-firmware COMMIT=SOURCE_SHA SIGNING_KEY=/private/firmware.pem \
  OUTPUT=/linux/path/dev-assets
make release-dev COMMIT=SOURCE_SHA TAG=v1.1.0-dev.1 \
  OUTPUT=/linux/path/dev-assets NOTES=/path/dev-notes.md
```

`COMMIT` defaults to HEAD; substitute the exact full SHA in the examples. The output directory must not exist for the build, its parent must exist and its filesystem must match the build root. The release builder uses eight jobs, pinned GCC, both radio profiles, native incremental state and an uncached reference build by default. For qualification, `RELEASE_CCACHE=1` uses native OpenWrt ccache without changing the resolved firmware configuration; historical SDK reconstruction remains uncached. See [building](building.md) for host prerequisites and storage.

The seven canonical assets are:

| Asset | Purpose |
| --- | --- |
| `jidu6111-dual-band-sysupgrade.bin` | Dual-band firmware |
| `jidu6111-wcss-off-sysupgrade.bin` | 5 GHz-only firmware |
| `jidu6111-dual-band-initramfs.itb` | Dual-band recovery/RAM boot |
| `jidu6111-wcss-off-initramfs.itb` | 5 GHz-only recovery/RAM boot |
| `jidu6111-feed.tar.gz` | Shared signed APK feed |
| `jidu6111-buildinfo.json` | Pinned inputs, compiler, resolved configs, kernel capability assertions and package inventories |
| `release-manifest.json` | Artifact digests, build identity, compatibility and verification status |

Published candidates for this configuration must carry both the resolved Linux configuration and its kernel capability assertions. Missing or inconsistent metadata fails publication verification explicitly. Do not modify a verified artifact set to satisfy this check; build a new candidate with an unused tag. Existing offline recovery assets remain subject to their original manifest and digest checks.

The SDK is retained locally by build ID. Record known issues and actual hardware coverage in release notes.

The operator stages the exact assets as a draft and requests the protected workflow. Review hashes, notes and qualification evidence before approving the environment. Draft downloads require push access; the protected job checks maintainer approval, then independently verifies ancestry, hashes, device trees, kernel and signed APKs/index. A failure before publication prevents the draft from going public.

If staging is interrupted while the release is still a draft, inspect it and retry with the same tag and bytes. If verification of public downloads fails after publication, the release remains pending and is not eligible for activation or retirement of its predecessor. Do not run `make release-dev` or `make promote` again: staging refuses a published tag. Inspect the failed protected workflow and rerun its failed job using the original run (`gh run rerun RUN_ID --failed`), preserving the original inputs and obtaining maintainer approval again. The workflow rechecks the same manifest, source, receipt and current release eligibility before resuming. If the release or inputs differ, stop and investigate. Changed bytes require an unused tag.

## Hardware acceptance and Stable

Install the intended candidate with authorization. Record its exact sysupgrade digest, booted radio, build ID, complete kernel package version and [hardware evidence](hardware-testing.md). Preserve the known-good recovery image, signed feed and settings.

```sh
gh release download v1.1.0-dev.1 --dir /linux/path/dev-assets
make promote COMMIT=SOURCE_SHA TAG=v1.1.0 DEV=v1.1.0-dev.1 \
  OUTPUT=/linux/path/dev-assets EVIDENCE=/path/hardware-evidence.json \
  NOTES=/path/stable-notes.md
```

Download into a suitable directory or use the exact already verified Development assets. Promotion stages a separate asset set with evidence and manifest status. It does not recompile or replace firmware, recovery or APK bytes. The workflow compares them to the immutable Development release. Artifact verification uses the selected source commit’s verifier, not the mutable current checkout, so later changes to kernel capability or feed contracts do not invalidate a previously verified immutable candidate. Current source ancestry, provenance, approval and exact-byte promotion checks still apply. Approve Stable only after confirming the recorded production installation. The alternate radio remains `not-tested` if it has no production evidence.

## Retention and recovery

Before replacing Development, the operator archives or verifies the superseded candidate under the build root's `recovery/<tag>`. The approved workflow retires that exact candidate only after verification of the replacement's public downloads. Use `KEEP_DEVELOPMENT=1` when the candidate is still needed for testing or promotion. If backup or replacement verification fails, retain the candidate.

Preview manual retirement with the verified recovery directory:

```sh
python3 scripts/release_workflow.py retire --channel development \
  --tag v1.1.0-dev.1 --replacement v1.1.0-dev.2 \
  --directory /offline/dev.1
```

Repeat with `--apply` only after inspecting the plan. For Stable retirement, use `--channel stable` after confirming its replacement is production and GitHub Latest. A Development release may be retired against its own promoted Stable. Preserve the immutable source tag and offline assets; never reuse an immutable release tag. If post-publication retirement fails, inspect GitHub and retain the recovery copy.

## Rebuild and failure handling

Use `make build-firmware` with the same commit, host, key and output requirements to resume a failed persistent build. Use `CLEAN=1` for an independent workspace; `KEEP_FAILED=1` retains failed disposable work for diagnosis. The persistent build advances to descendant commits only. Incompatible inputs require a separate workspace or inspected explicit cleanup.

Independent builds receive separate build IDs. Exact-byte promotion avoids relying on fresh-build reproducibility. Keep the matching SDK and signed canonical feed for each active release. The [building guide](building.md) covers source refresh, cleanup and cache policies.

## Verification and review

GitHub Actions verifies source pins, repository regressions, shell/JavaScript syntax and scoped native preparation. Documentation-only changes skip native preparation when the PR diff contains no relevant implementation changes. The release workflow verifies locally built assets; it does not compile the firmware. The hosted artifact-verification step uses a pinned Alpine container, while local compilation requires no Docker.

Run:

```sh
make test-release
make patch-report
```

Request native preparation for relevant kernel/driver changes. Review CodeRabbit findings against the actual source. Report physical-router results separately and never publish without the required approval.

## Write release notes

For future releases, use a short user-facing summary before engineering detail:

- Supported model, intended channel and available radio variants (including WCSS-off's 43 MiB reservation trade-off).
- What changed for users and any migration or package-feed requirements.
- Asset purposes, checksums/manifest and exact build identity.
- Known limitations, hardware-tested profiles and untested cases.
- Installation and recovery links, preferably to documentation at the immutable source commit when available.

Distinguish published artifacts from source-only features and test-key qualification. Link the source comparison for detailed changes instead of pasting a development log. Do not edit already immutable release notes or replace published assets to match newer documentation.

A concise release note can use this outline (replace bracketed fields with verified information; do not publish placeholders):

```markdown
## Who should install
[Device, channel, available profiles and hardware verification]

## Changes
[User-visible fixes and important compatibility changes]

## Install or upgrade
[Exact installation documentation link, migration/backup requirements]

## Downloads and recovery
[Asset purposes, manifest/checksums and known-good recovery requirements]

## Known limitations
[Open issues, untested profiles, unavailable packages or recovery paths]

## Technical details
[Source revision, build identity, kernel, source comparison and verification]
```
