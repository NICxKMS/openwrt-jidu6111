# Build cache roadmap

This is a small personal firmware project. Prefer native OpenWrt Make and the
existing build/cache commands. Only add maintenance or optimization code when
it fixes a concrete defect or produces a worthwhile measured improvement.

## Status

- **Implemented:** code exists in the branch containing this document; not a
  claim of merge, deployment or hardware qualification.
- **Next:** concrete improvement worth implementing without new infrastructure.
- **Partial:** some fixes exist; remaining scope is explicit.
- **Investigated:** checked; no repository change currently justified.
- **Measure first:** only implement after the stated evidence demonstrates value.
- **Keep:** existing behavior is appropriate.
- **Not planned:** complexity is disproportionate to current needs.

Update this table alongside implementation or decision. The initial permission
fixes and reliability work are consolidated in [PR #40](https://github.com/NICxKMS/openwrt-jidu6111/pull/40), including the former #41 changes.
A test result is not a substitute for actual APK/firmware qualification.

The current handoff and remaining work after PR #43, including measured CI
bottlenecks and free-tier constraints, are maintained in [CI architecture
roadmap](ci-roadmap.md). Historical paired-profile qualification records below
are evidence only; compiling both AdGuard profiles is no longer planned.

## Correctness and reliability

| ID | Work | Status | Acceptance / reason |
| --- | --- | --- | --- |
| C01 | Full file-mode recipe fingerprints (PR #40) | Implemented | Mode-only changes select a different recipe digest. |
| C02 | Atomic AdGuard profile marker replacement and restoration | Implemented | Read-only markers work in both directions; disposable read-only recipe roots become owner-writable without modifying input roots or nested payload modes; no stale temporary files on handled failures. |
| C03 | Nested recipe directory modes and common profile comparison | Implemented | Both digests change on directory-mode changes; paired validation uses the same rules. Real APK fixture qualification remains pending. |
| C04 | Consistent source materialization and umask | Implemented for maintained supplements | Vantage archive directory modes and AdGuard Git recipe modes are independent of the caller umask; native package install modes remain authoritative. |
| C05 | Canonical build-root configuration | Investigated | Use the default build root for ordinary builds; explicitly select another root only when isolation is needed. |
| C06 | Consistent cache path, ownership and overlap checks | Implemented | Shared download validator across all managed builders; protects current and default roots, native checkout, exact SDK and recovery directories. Local compiler-cache overlap and write-permission checks match release policy. |
| C07 | Guard separately mounted compiler-cache filesystem | Implemented | Uses actual configured local cache directory; reserve unchanged. |
| C08 | Corrupt immutable download recovery | Implemented | One acquisition per invocation; old blob retained until verified replacement; reject unexpected entries. |
| C09 | Preserve ready SDK before any mutation | Implemented | Input provenance, canonical feed extraction and disk-reserve checks before and after extraction precede the native workspace transaction; post-mutation failures remain fail-closed. |
| C10 | Recover native objects after interrupted compilation | Measure first | Only if recurring recoverable failures justify more state handling. |

## Performance and maintenance

| ID | Work | Status | Acceptance / reason |
| --- | --- | --- | --- |
| P01 | Configurable ccache size and 4 GiB trial | Implemented | Native CCACHE_MAXSIZE=4Gi; compiler flags and resolved Kconfig unchanged. Measure before 8 GiB. |
| P02 | Narrow package-level invalidation | Measure first | Demonstrate safe native rebuilding of an isolated userspace change, with correct APK and image output. Unknown changes keep conservative cleanup. |
| P03 | Application-only SDK reuse beyond AdGuard | Partial | Narrow Vantage asset-only transitions use native package clean with unchanged recipe contract; unrelated dependency inputs remain isolated. A local test-only Vantage release bump/asset change and restoration passed with all sampled native object bytes unchanged. Other applications are not generalized. |
| P04 | Narrow broad helper-script invalidation | Partial | Optional Go resource consumer uses the original firmware OCI verifier without changing its bytes. General firmware identity migration remains conservative. |
| P05 | Go cache namespace reuse | Implemented for shared collections | Stable exact-base and native recipe contracts; primary output order and reviewed Vantage assets no longer fragment Go action cache. Unknown native recipes stay isolated. |
| P06 | Firmware AUTOREMOVE | Keep | Required by current prebuilt host-tool import contract; revisit only after measured warm-build evidence and prebuilt qualification. |
| P07 | Official host tools / external GCC | Keep | Verified pinned OCI layers and native stamps. |
| P08 | Supplemental native SDK sharing | Implemented | Compatible selected recipes compile in one native dependency graph; paired AdGuard profile pass keeps the complete selection. Exact SDK and signing checks retained. |
| P09 | CI Git bundle and OCI cache keys | Keep | Exact-pin caches are sufficient; revisit only if source acquisition becomes significant. |
| P10 | Existing native compatibility epoch | Keep | Bump when native preparation or compilation compatibility changes; no extra automatic engine. |
| P11 | Shared download lock and sequential builds | Keep | Personal single-build workflow; no concurrency redesign. |
| P12 | Rootfs cache disabled, GCC only, no LTO, Qualcomm BE | Keep | Preserve canonical build policy. |
| P13 | Official prebuilt Go | Implemented | Opt-in reviewed host distribution and native recipe, no historical bootstrap or redundant host source unpack. Resource acquisition uses the existing prebuilt verification helpers; the firmware importer remains unchanged. |
| S01 | Improve storage-report and obsolete group visibility | Partial | Nested totals, external toolchain, protected archives and readiness labels added; do not infer obsolete/busy status from marker presence. |
| S02 | Advisory low-space warning | Implemented | Report warns below 20 GiB; existing reserve unchanged; no automatic deletion. |
| S03 | Explicit cleanup and exact SDK retention | Keep | Existing previews and release-aware pruning; preserve active firmware and recovery assets. |
| S04 | Cache reporting and documented defaults | Partial | Logs verified layer and compiler reuse, retained native host-tool state; cumulative native release ccache statistics added; detailed per-build deltas and invalidation reasons require measured need. Existing elapsed/disk logs retained. |
| S05 | Aggregate build memory | Measure first | Use a reliable existing measurement if available; do not confuse GNU time max RSS with aggregate peak. |
| S06 | Cache DB, daemon, remote cache, generic dependency graph, legacy migration, automatic destructive eviction | Not planned | No benefit proportional to complexity for this project. |

## Qualification

| ID | Check | Status |
| --- | --- | --- |
| T01 | Non-root marker and permission digest regressions | Implemented (52 package-builder tests under umask 077, including read-only recipe root) |
| T02 | Combined repository tests and patch inventory | Implemented (367 tests: 360 passed, 7 skipped; patch inventory passed; updated-head CI pending) |
| T03 | Generated APK directory/file permissions and exact-base compatibility | Next |
| T04 | Next real cold firmware build and identical warm repeat | Next |
| T05 | Supplemental cold/warm build and paired profile reuse | Implemented | Eleven-package initial SDK build 380.44 s, identical warm build 43.92 s; twelve-feed paired warm build 99.83 s. 31 artifact hashes verified and 666 unrelated object hashes/timestamps unchanged. |
| T06 | Compare independently verified outputs; record timing, jobs, cache state and disk use | Implemented for the supplemental qualification | Eight jobs; combined offline APK solver passed with either AdGuard variant and all 199 installed base packages. Full firmware requalification remains separate. |
| T07 | Adjust capacity or approve conditional changes using measurements | Measure first |
| T08 | Atomic supplemental collection and combined solver | Passed | 69.39 s paired warm build; all 31 assets identical to previous 12-feed result. Both engine combinations preserve the exact base. |
| T09 | Native downstream feed configuration preview | Passed (configuration only) | 11 optional roots and two extra module dependencies; no installed package selections changed. Only feed registration differs outside package selections. Full image and ABI qualification is now recorded in T12. A later full source-feed scan exposed the relative Go include in AdGuard; export now uses native TOPDIR-relative Go and LuCI helpers, and the corrected feed scan passed. |
| T11 | Shared filtered APK index | Passed locally | Native offline benchmark with identical inputs: 5.977 s before, 4.973 s after. All 31 assets match in both profiles, combined solver and legacy non-exact path passed. |
| T10 | Standard collection launcher and canonical recipe modes | Passed locally | Cold collection 459.44 s; 12 feeds, 31 asset hashes, both combined solver checks. Independent native-feed snapshot matches materialized recipe hashes. Same-version artifact differences require release identity reconciliation before publication. APK metadata confirms older Vantage directory ACLs 0700 versus 0755; corrected Vantage materialization uses local r4 (r3 reserved by a local qualification fixture). Go binaries had identical content in all 34 ELF sections other than the native Go build-ID note; preserve existing signed artifacts rather than rewrite the note. |

| T12 | Full native firmware plus optional modules | Passed locally (test signer) | Native compilation 996.13 s at 8 jobs; prefetch 12.0 s; 269 feed packages versus 256, all 199 installed packages and resolved kernel config/ABI unchanged. Original feed names, versions, architectures and dependency lists preserved. Both sysupgrade/recovery pairs and signed feed passed existing image verifier. Official Go executable matched byte-for-byte. Native tree 7.6 GiB versus 7.1 GiB firmware plus 5.5 GiB shared SDK; frozen Vantage r2 and optimized AdGuard only. No production release or hardware test. |

| T13 | Native optional-feed SDK export and restore | Passed locally (test signer) | Actual SDK export contains physical downstream recipes, their original digests, and frozen LuCI versions. Reviewed prebuilt Go recipe accepted without a second patch. Restore normalizes inherited external Go bootstrap defaults. Managed NATIVE_FEED launcher remains opt-in pending end-to-end qualification. Initial managed launcher stopped before compilation because previously installed upstream AdGuard links took precedence. Native targeted uninstall and preferred downstream install corrected all 11 package origins in the actual isolated tree; full managed requalification required. |

Do not delete useful caches just to benchmark. Start with the next normal build;
keep private logs, signing keys, SDKs and recovery artifacts outside Git. No
production signing, publication, installation or merge is implied by this plan.

### Default experimental native feed and local updates

- The default managed Make entrypoint resolves a content-addressed native
  feed, latest stable Vantage, and experimental AdGuard. Optimized is an
  explicit alternative. A native engine mismatch is rejected by artifact
  collection and verification. The installer accepts the canonical signed
  engine and pins an explicitly selected alternate package version.
- Local update-package accepts a verified unpublished base (the firmware
  alias by default). The archived native feed's LuCI/Go helpers are indexed
  first; the native downstream feed retains recipe precedence.
- Actual exact-base experimental daemon update for build
  23ce886d77a046772fbedc8e37ef5958 passed with production signing,
  two verified feed assets, experimental payload marker, and unchanged
  canonical source seal. Native compilation 117.0 s, elapsed 177.55 s.
  The SDK metadata scan emitted a base bpf-headers diagnostic; the selected
  package and exact dependency closure passed. Full native experimental
  firmware still requires qualification. In-place changed-recipe updates
  and independent monitor compilation remain separate work.
- The monitor adapter still pins the older firmware public fingerprint;
  its independent release trust must be reconciled explicitly rather than
  bypassed. No monitor repository or router changes were made.


### Native incremental package update qualification

- Experimental remains the single default canonical daemon. Building
  both AdGuard profiles in one buildroot is removed from planned work.
- A local-only Vantage r99 fixture compiled in the sealed current tree:
  15.76 s native targeted preparation/compile, 22.97 s end-to-end trial.
  The exact-base solver passed, source seal and original APK hashes were
  restored, and the synthetic package was discarded.
- The actual scripts/update-package.py dispatcher repeated the real
  qualification successfully, with native guarded compilation 12.0 s.
  The journal enables interrupted-swap recovery; five focused tests pass.
  This deliberately qualifies asset-only Vantage changes, not arbitrary
  native dependencies or monitor recipes. The Makefile and firmware-critical
  build inputs remain unchanged to preserve the current workspace.
- Read-only router identification confirmed the installed WCSS-off firmware
  is e7be6d873f06d7422dcf7b0d036ab656 and trusts the current production key.
  Its exact archive remains retained. The monitor's older pin can now be
  reconciled against this directly observed trust rather than bypassed.

### Grouped native updates and single-profile default

- The standard native feed and collection launcher now materialize only the
  selected AdGuard profile, experimental by default. Dual-profile
  compilation is no longer planned; explicit alternatives remain optional.
- Vantage upstream v1.3.2 (7d29dc33f12070b9df1ebeb52ed855b17cdadd63)
  changed the five reviewed Vantage recipes without changing AdGuard,
  CAKE, status LEDs or the AdGuard LuCI recipe. All five compatible
  recipes compiled in one native dependency graph against
  f93d2a6cccc2f998f205821b58af89c8. Guarded compilation took 17.2 s;
  total elapsed time was 35.71 s. Five unique production-signed r4 APKs
  and all five feeds passed the combined exact-base solver and independent
  asset verification. The canonical firmware, kernel configuration, source
  seal and exact SDK archives were preserved. No firmware or AdGuard
  compilation or installation was performed.
- Grouped recovery validates all recipe backups before restoring any.
  The updater's full regression run passed 406 tests, with seven skipped.
  The separate updater command is qualified; the existing Makefile entry
  remains SDK-based until a compatible workspace transition is qualified.
  A changed latest-feed snapshot still requires an explicit full-build
  workspace compatibility transition rather than silently changing its seal.
- The monitor trust reconciliation (monitor commit 3092a0258fa142545bc998e02c78f13e1975d1ac)
  pins the directly observed current production public key. A separate
  offline test-key build of v2.1.0-alpha.1 against the installed firmware
  e7be6d873f06d7422dcf7b0d036ab656 completed in 643.39 s and passed
  the exact pair verifier. This is a non-installable qualification only;
  independent monitor native compilation and remote CI remain unqualified.

### Native-first Make entrypoint transition

- The Makefile now routes normal update-package invocations through the
  qualified dispatcher. The exact legacy base and full input hashes were
  reproduced from the completed source commit, frozen native feed,
  production signer and current host tools.
- The reviewed Makefile help and update-package rule were the only changed
  firmware identity inputs. Reconciliation was applied under package,
  workspace and download locks. Both new identity markers independently
  matched the unchanged firmware launcher's shell calculation. The
  completed build remains f93d2a6cccc2f998f205821b58af89c8, with original
  source commit 316625f and Vantage 1.3.1 frozen inputs.
- Actual make update-package rebuilt the Vantage 1.3.2-r4 theme in
  38.46 s (22.0 s guarded native stage); its APK was byte-identical to
  the already verified five-package collection. No firmware image,
  AdGuard compilation or installation took place. The duplicate test
  output was discarded after verification.
- The CI classifier now runs native configuration checks for changes
  to package_build.py, native feed preparation and Go acquisition inputs;
  host-only updater/reconciliation tests retain a host scope. The
  configuration job caches the exact pinned Go archive (not extracted
  executables), and acquisition still verifies every byte before use.
- A newly resolved feed still differs from the current frozen full-build
  input. A normal warm full build must explicitly select its matching
  snapshot until a compatible full-feed transition is qualified.

### PR 43 review and portability corrections

- Ubuntu GitHub Actions failed one of 417 repository tests because its
  GNU mv -nT reports an existing destination as an error, unlike the
  WSL host. Content-addressed feed publication now serializes the
  existing-directory check and rename under a directory lock, then
  validates the stored identity. Two live resolutions of Vantage
  v1.3.2 reused the same verified snapshot.
- Native updates check that the exact base contains a downstream feed
  and physical recipe directories before native metadata lookup. Legacy
  bases use the exact SDK fallback. Recipe restoration detaches temporary
  recipes by atomic rename, so interruption cannot leave a partly deleted
  live recipe. Regression tests cover resumption after detachment.
- Go acquisition precedes cold frozen-feed creation; a transient Go
  download error no longer leaves an incomplete frozen directory.
- SDK comparisons recognize exactly the generated local LuCI version
  prefix, while binding the remaining recipe bytes and modes to the
  saved original hash. A real LuCI-include fixture demonstrates
  compatible cache selection and rejection of altered assets or metadata.
- The combined solver failure test now exercises the actual publication
  gate, not just an existing destination collision.
- Latest stable Vantage remains the owner's rolling source policy.
  Version-normalized Makefile contracts from v1.3.1/v1.3.2 are checked
  before materialization, and new top-level recipe layouts require
  review. This does not constitute a full upstream payload security audit.
- Full local regression: 422 tests, 415 passed, 7 skipped, 0 failures.
  The completed production workspace and exact SDK still verify. The
  native preparation/package-builder scripts now have new byte hashes:
  do not silently rewrite the previous full-build input markers. A
  compatible full-feed and launcher transition remains unqualified.

### PR 43 upstream source approval

Latest-stable discovery continues, but automatic Vantage materialization now
requires a checked-in exact tag, tag object, commit, tree and archive approval.
The record binds the already build-qualified v1.3.2-r4 sources. Future upstream
releases require source review and an approval-record update before automated
compilation; a moved tag or mismatched archive is rejected. The real resolver
returned the same existing v1.3.2 snapshot, so this gate did not change the
frozen package inputs. Explicit local recipes and frozen inputs are still
operator-trusted. This is not a complete runtime security audit. The previous
rolling-trust policy described above is superseded by this approval gate.

### PR 43 second review and CI recovery

- The failed verify-feed job at 63a59ef stopped on an unauthenticated
  GitHub API 403 rate limit, not a failed package build. CI now requests
  the exact approved Vantage release without API discovery. The tag,
  commit, tree and archive checks are unchanged. Local latest discovery
  optionally accepts a read-only token.
- Native preparation journals the frozen input, verified Go provenance,
  upstream source seal, feed configuration and original links before
  modifying live preparation state. Complete recipe copies are published
  by rename, then indexed with native feeds. Recovery validates the same
  input and upstream sources, including the exact reviewed Go modification
  and expected generated link transitions, before resuming. A real isolated
  pinned-feed qualification injected failure after uninstalling the two
  overlapping recipes; retry, native configuration and warm preparation
  all passed without compiling firmware or AdGuard.
- Cold SDK groups may replace incompatible archived AdGuard recipes;
  warm profile transitions retain compatibility checks. Multi-package
  collections select one engine; no verification filter removes engine
  APKs that remain in published collections. Preflight output paths are
  retained independently of later signing metadata.
- Identity journal writes now sync the file and containing directory;
  native update cleanup retires the verified journal by rename first.
  The safe tar extraction feature is checked before native builds.
  SDK prerequisites, historical migration limits, and source-Go options
  are documented.
- Local full suite passed 428 tests (421 passed, 7 skipped); additional
  exact temporary-conflict-link recovery test passed under umask 077.
  No firmware rebuild, router installation, or current workspace
  identity override was performed.
