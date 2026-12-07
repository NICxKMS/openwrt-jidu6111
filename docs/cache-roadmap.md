# Build cache roadmap

This is a small personal firmware project. Prefer native OpenWrt Make and the
existing build/cache commands. Only add maintenance or optimization code when
it fixes a concrete defect or produces a worthwhile measured improvement.

## Status

- **Implemented:** code exists in the branch containing this document; not a
  claim of merge, deployment or hardware qualification.
- **Next:** concrete improvement worth implementing without new infrastructure.
- **Partial:** some fixes exist; remaining scope is explicit.
- **In review:** implementation exists in a linked independent PR; not merged or deployed.
- **Investigated:** checked; no repository change currently justified.
- **Measure first:** only implement after the stated evidence demonstrates value.
- **Keep:** existing behavior is appropriate.
- **Not planned:** complexity is disproportionate to current needs.

Update this table alongside implementation or decision. Independent PRs are linked here without stacking unrelated code; update their status when merged. A test
result is not a substitute for actual APK/firmware qualification.

## Correctness and reliability

| ID | Work | Status | Acceptance / reason |
| --- | --- | --- | --- |
| C01 | Full file-mode recipe fingerprints (PR #40) | Implemented | Mode-only changes select a different recipe digest. |
| C02 | Atomic AdGuard profile marker replacement and restoration | Implemented | Read-only markers work in both directions; disposable read-only recipe roots become owner-writable without modifying input roots or nested payload modes; no stale temporary files on handled failures. |
| C03 | Nested recipe directory modes and common profile comparison | Implemented | Both digests change on directory-mode changes; paired validation uses the same rules. Real APK fixture qualification remains pending. |
| C04 | Consistent source materialization and umask | Partial | LuCI AdGuard materializer now pins archive and patch permission behavior to 022; review remaining materializers and local preparation separately. |
| C05 | Canonical build-root configuration | Investigated | Fresh login and interactive Bash shells use the default; the connected process inherited an old override. Unset that override for ordinary builds; no shell startup edit justified. |
| C06 | Consistent cache path, ownership and overlap checks | Partial ([#41](https://github.com/NICxKMS/openwrt-jidu6111/pull/41)) | Local compiler-cache checks match release overlap and write-permission policy. Remaining cross-builder download-path audit pending. |
| C07 | Guard separately mounted compiler-cache filesystem | In review (#41) | Uses actual configured local cache directory; reserve unchanged. |
| C08 | Corrupt immutable download recovery | In review (#41) | One acquisition per invocation; old blob retained until verified replacement; reject unexpected entries. |
| C09 | Preserve ready SDK before any mutation | Next | Move preflight failures before readiness invalidation where possible; fail closed after mutation. |
| C10 | Recover native objects after interrupted compilation | Measure first | Only if recurring recoverable failures justify more state handling. |

## Performance and maintenance

| ID | Work | Status | Acceptance / reason |
| --- | --- | --- | --- |
| P01 | Configurable ccache size and 4 GiB trial | In review (#41) | Native CCACHE_MAXSIZE=4Gi; compiler flags and resolved Kconfig unchanged. Measure before 8 GiB. |
| P02 | Narrow package-level invalidation | Measure first | Demonstrate safe native rebuilding of an isolated userspace change, with correct APK and image output. Unknown changes keep conservative cleanup. |
| P03 | Application-only SDK reuse beyond AdGuard | Measure first | Only for an actual recurring build bottleneck (e.g. Router Monitor); retain exact SDK compatibility. |
| P04 | Narrow broad helper-script invalidation | Measure first | Identify a real needless rebuild and exclude only demonstrably non-native inputs. |
| P05 | Go cache namespace reuse | Measure first | Show avoidable compilation time; validate actual Go and CGO ABI compatibility. |
| P06 | Firmware AUTOREMOVE | Keep | Required by current prebuilt host-tool import contract; revisit only after measured warm-build evidence and prebuilt qualification. |
| P07 | Official host tools / external GCC | Keep | Verified pinned OCI layers and native stamps. |
| P08 | Supplemental native SDK sharing | Keep | Exact SDK identity; existing AdGuard sharing and signing separation. |
| P09 | CI Git bundle and OCI cache keys | Keep | Exact-pin caches are sufficient; revisit only if source acquisition becomes significant. |
| P10 | Existing native compatibility epoch | Keep | Bump when native preparation or compilation compatibility changes; no extra automatic engine. |
| P11 | Shared download lock and sequential builds | Keep | Personal single-build workflow; no concurrency redesign. |
| P12 | Rootfs cache disabled, GCC only, no LTO, Qualcomm BE | Keep | Preserve canonical build policy. |
| S01 | Improve storage-report and obsolete group visibility | Partial (#41) | Nested totals, external toolchain, protected archives and readiness labels added; do not infer obsolete/busy status from marker presence. |
| S02 | Advisory low-space warning | In review (#41) | Report warns below 20 GiB; existing reserve unchanged; no automatic deletion. |
| S03 | Explicit cleanup and exact SDK retention | Keep | Existing previews and release-aware pruning; preserve active firmware and recovery assets. |
| S04 | Cache reporting and documented defaults | Partial (#41) | Logs verified layer and compiler reuse, retained native host-tool state; remaining ccache statistics and invalidation reasons pending. Existing elapsed/disk logs retained. |
| S05 | Aggregate build memory | Measure first | Use a reliable existing measurement if available; do not confuse GNU time max RSS with aggregate peak. |
| S06 | Cache DB, daemon, remote cache, generic dependency graph, legacy migration, automatic destructive eviction | Not planned | No benefit proportional to complexity for this project. |

## Qualification

| ID | Check | Status |
| --- | --- | --- |
| T01 | Non-root marker and permission digest regressions | Implemented (52 package-builder tests under umask 077, including read-only recipe root) |
| T02 | Existing repository tests and patch inventory | Implemented (358 tests: 351 passed, 7 skipped under native umask 022; additional LuCI real-patch regression passed separately; CI at 29a8060 passed; new read-only-root tests passed locally; updated-head CI pending) |
| T02b | Independent reliability PR #41 | Implemented (359 tests: 352 passed, 7 skipped; patch inventory passed; CI pending) |
| T03 | Generated APK directory/file permissions and exact-base compatibility | Next |
| T04 | Next real cold firmware build and identical warm repeat | Next |
| T05 | Supplemental cold/warm build and paired profile reuse | Next |
| T06 | Compare independently verified outputs; record timing, jobs, cache state and disk use | Next |
| T07 | Adjust capacity or approve conditional changes using measurements | Measure first |

Do not delete useful caches just to benchmark. Start with the next normal build;
keep private logs, signing keys, SDKs and recovery artifacts outside Git. No
production signing, publication, installation or merge is implied by this plan.
