# CI architecture and remaining work

Recorded 2026-12-08. Owner policy: a personal public OpenWrt repository,
GitHub Student Pro, zero paid CI/storage usage. Prefer native OpenWrt
behavior and measured improvements over another custom build framework.
This is an audit and implementation roadmap, not evidence that the
proposed workflow has been implemented.

## Handoff checkpoint

- PR #43 was squash-merged to main at 9cbe26f. Its exact tree passed
  required checks in run 48062034585; all 18 review threads were resolved.
- Local main and origin/main were synchronized. The previous integration
  branch is retained because existing firmware provenance references its
  historical commits.
- The production experimental-default firmware remains build
  f93d2a6cccc2f998f205821b58af89c8, source 316625f. Its existing workspace,
  signature, exact SDK, firmware artifacts and retained historical SDKs
  verify. The current router was last observed on build e7be6d873f06d7422dcf7b0d036ab656.
  Do not silently change the completed workspace identity to main.
- Vantage v1.3.2-r4 has five qualified production-signed update APKs in
  outputs/packages/vantage-1.3.2, bound to the experimental firmware.
  They have not been installed. Latest discovery requires exact approved
  upstream source; CI uses the approved source without API discovery.
- Independent monitor branch codex/current-firmware-trust at 3092a02:
  trust pin reconciled, offline test-key pair qualified against the
  installed historical SDK. This is not an installable release.
- Experimental is the one normal AdGuard profile. Do not add work to
  compile both experimental and optimized engines.
- No new firmware compilation, package installation, release publication,
  local cache deletion or router modification is part of this audit.

## Outstanding work register

| ID | Priority | Work | Acceptance |
| --- | --- | --- | --- |
| CI-00 | P0 | Investigate status LED fixture race on main | Reproduce or isolate failure; mock actual sysfs trigger semantics, check complete output without masking genuine faults; repeat targeted tests and full suite; main required check green. |
| CI-01 | P0 | Cache native patch source archives | Explicit native DL_DIR, verified source manifest, immutable cache keys, cold and warm runs; corrupted cache falls back safely or fails closed; all eight prepare targets and prepared-source tests pass. |
| CI-02 | P0 | Classify changed inputs by affected verification groups | Known docs/host/config/native recipes and each patch family map to exact groups; unknown or structural changes retain full checks; base lookup failure, deletion, rename, workflow changes and cross-group dependencies tested. |
| CI-03 | P1 | Run independent patch groups and native configuration concurrently | Separate disposable workspaces, no shared mutable stamps, stable required gate, all original checks represented; benchmark parallel group sizing. |
| CI-04 | P1 | Remove redundant acquisition/setup on hot paths | Measure exact feed bundles, native source archive prefetch, configuration calls and checkout depth; keep native source and patch verification. |
| CI-05 | P1 | Cache hygiene and observability | Record wall time, critical path, queue time, cache hit/size, source download time, runner CPU/RAM/disk and group outcome; keep usage under free allowance. |
| CI-06 | P2 | Benchmark post-merge repeat and test sharding | Preserve required PR/push gates; only consider eliminating equivalent work with exact tree and input evidence. Unit suite currently not the critical path. |
| FW-01 | P1 | Compatible full-feed/launcher transition | Prove exact source, recipe changes and compiler compatibility; safe native invalidation, atomic transition and recovery; compare both firmware variants, installed inventory, kernel ABI, signatures and exact SDK. Never re-label incompatible workspace. |
| FW-02 | P1 | Latest main full firmware qualification | Build with reviewed experimental feed once FW-01 is safe, or use an isolated root; retain prior verified output and SDK until verification succeeds. Test warm repeat. |
| PKG-01 | P2 | Broader native package-only update eligibility | Extend only reviewed build contracts with real dependency, source restoration, solver and signing qualification. Retain exact SDK fallback. Do not require dual AdGuard profiles. |
| MON-01 | P1 | Monitor shared buildroot integration | Separate independent release output; qualified native build only for compatible exact firmware, SDK fallback otherwise; verify telemetry and LuCI pair and signing policy. Coordinate with active Monitor redesign before modifying its branch. |
| MON-02 | P2 | Monitor CI audit | Inspect actual recent timing and current redesign branch, reuse findings where relevant, preserve database and UI verification. Current CI already has multiple jobs/matrices. |
| REL-01 | P1 | Runtime/release qualification | Explicit owner-controlled install/rollback on actual router; observe DNS, Wi-Fi, memory, LED and CAKE behavior. Build qualification alone is not deployment approval. |

## Measured CI baseline

Workflow: .github/workflows/firmware-checks.yml.
Run 48062034585 (PR #43, ef807db, success): total 772 s.
Run 48064598448 (main, 9cbe26f): total 367 s; native feed passed;
repository-tests failed independently. The merged tree equals the PR tree.

| Step | PR #43 seconds | Main seconds |
| --- | ---: | ---: |
| Scope job (whole job) | 13 | 4 |
| Repository tests job (whole job) | 84 | 85 |
| Source/bootstrap/apt overlap | 17 | 29 |
| Pinned feed preparation | 68 | 51 |
| Canonical GCC/radio config | 39 | 27 |
| Prebuilt tools/cross-toolchain | 24 | 17 |
| All patch preparation targets | 505 | 162 |
| Native optional feed verification | 72 | 49 |

PR patch preparation GNU time: 505.69 s elapsed, 21.26 s user,
19.13 s system, 7% CPU, maximum single-process RSS 245776 KiB.
Timestamp gaps after target starts: mac80211 roughly 259 s; hostapd
roughly 187 s; kernel roughly 12 s; procd roughly 18 s. Gaps are not
instrumented network-only timings: download/mirror waits and preparation
I/O must be measured separately. Main repeated the same inputs much
faster, supporting variable acquisition latency as a major hypothesis.

Runner log: 4 CPUs, 15 GiB reported RAM, 3 GiB swap, filesystem 145G total,
85G free at setup. GitHub documents standard Linux public runner specs
as 4 vCPU/16 GB RAM/14 GB SSD; rely on measured free space each run, not
the observed larger capacity as a guaranteed entitlement.

Main failure: test_status_leds.StatusLedRules.test_false_service_switches_claimed_led_off.
Expected ('default', 'none', '0'), observed ('default', '', '0').
The fixture uses regular files for sysfs and replaces the poll interval
with 20 ms. The real active_trigger parser expects bracketed trigger
readback, while mocked echo writes leave only the trigger name. This
can force repeated writes, including a truncation/read race. This is a
plausible test-fixture explanation, not yet a proven root cause. Fix and
stress-test without weakening the assertion; inspect production behavior
separately. Native configuration/patch preparation passed.

Evidence:
- https://github.com/NICxKMS/openwrt-jidu6111/actions/runs/48062034585
- https://github.com/NICxKMS/openwrt-jidu6111/actions/runs/48064598448

## Free-tier resource budget

Official GitHub docs checked 2026-12-08:
- https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job
- https://docs.github.com/en/actions/reference/limits
- https://docs.github.com/en/billing/concepts/product-billing/github-actions
- https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching
- https://docs.github.com/en/education/about-github-education/github-education-for-students

Public standard hosted runner compute is free; Pro standard concurrent
jobs limit is 40 (subject to availability and account-wide usage).
Pro included cache storage is 10 GB per repository and artifact storage
1 GB. Private-repo minutes are a different allowance, not the limiting
resource here. Paid larger runners, increased paid storage, additional
billing methods and external compute services are out of scope.
Use ubuntu-24.04 x64 for pinned AMD64 native host tools and Go. Arm64 is
not a shortcut to cross-compile these x64-qualified inputs. The slim
runner is a possible low-priority scope/gate optimization, only after
confirming tool availability and queue/runtime benefit.

Measured cache API after main run: 2,491,715,599 bytes, 10 entries.
Current main entries total 659,639,320 bytes (OpenWrt bundle ~293 MB,
OCI layers ~296 MB, Go archive ~70 MB). Historical branch/PR entries
account for about 1.83 GB, including obsolete duplicate bundles/layers.
Do not delete them until refs and active run ownership are checked.
Cache storage/retention settings API returned HTTP 402 requiring a valid
payment method; do not change billing or attempt to expand those limits.
Use included default allowance, target 6-8 GB operational maximum with
headroom and measure actual entries. GitHub PR merge-ref caches are not
shared forward into unrelated PRs; prefer trusted default-branch cache
population and restore-only PR consumers. Never cache signing keys,
secrets, credentials, or mutable release artifacts. Retain upstream
checksum, Git pin and signature verification on every applicable restore.

## Proposed implementation order

### 1. Patch download cache and observability (largest immediate gain)

The current workflow caches the OpenWrt Git bundle, official compressed
OCI layers and Go archive. It passes the private DL_DIR to toolchain
install but not the eight-target patch prepare command. Those targets
use the default OpenWrt dl directory, uncached between hosted jobs.

Historical pre-rebase measurement: eight relevant local archive sizes total 169,030,439 bytes (~161 MiB):
linux-6.18.65.tar.xz, backports-7.2.tar.zst,
hostapd-2026.08.07~831364bf.tar.zst, procd-2026.11.03~fb611687.tar.zst,
dnsmasq-2.93.tar.xz, iw-6.17.tar.xz, libiwinfo-2026.05.26~66bdd1a0.tar.zst,
libubox-2026.11.03~a396f38a.tar.zst. This is a measured local subset, not
a complete transitive download manifest.

Create a dedicated private cache for native source archives, explicitly
pass its DL_DIR to the native download/prepare targets. Prefer OpenWrt's
native download targets and source/mirror hash checks. Record actual
required archives and native hashes from the pinned recipes; ensure
cached bytes are verified before consumption even if native Make skips
download on an existing file. Scope keys to reviewed source identity
and archive contract, not every PR SHA or a patch-only diff. Do not
cache unpacked patched sources, stamps, .config or build_dir as trusted
verification results. Test corrupted cache handling. Save only validated
archives from trusted main runs; PRs restore and independently validate.
Start with <=0.5 GB archive budget; grow based on measured contents.

Benchmark native download then prepare separately (one log/time per
group); compare current cold preparation to warm archive restore.
Prefetch independent missing archives in parallel only through native
verified download rules, preserving per-file locking. Do not add a new
download manager or bypass native source hashes. The patch command is
currently serial and the pinned include/toplevel.mk has .NOTPARALLEL:
adding -j4 alone cannot guarantee parallel target preparation.

### 2. Scope separation without weaker checks

The current scalar docs/host/config/full classifier defaults unknown
files to full. PR #43 had 4 docs, 6 host, 6 config and 20 individually
full-classified paths, despite no kernel/network patch modifications.
Workflow changes, Makefile, native helper/test files, recipe materializer
and a supplement README triggered all patch targets.

Replace the scalar escalation with a small reviewed set of booleans or
a validated job plan: host, config/native, toolchain, kernel, mac80211,
hostapd, networking, procd. Keep shared inputs conservative:
OpenWrt pin/patch, feed pins, overlay/prepare helpers, unknown changes,
and changes to workflow/classifier select all groups as appropriate.
Native helpers and supplemental recipe updates must check the native
configuration path, and shared prepare logic must still select dependent
patch groups. Known test-only changes run relevant tests plus host suite.
Known documentation paths can avoid native work, including explicitly
reviewed supplemental README paths. Treat missing base/renames/deletes/
unrecognized changes fail-closed; do not trust manual dispatch inputs
to override PR scope. Use fixtures for real PR #43 path set, individual
patch groups, cross-group changes, and gate failure/skips.

### 3. Parallelize independent expensive work

Start with six concurrently scheduled ordinary x64 jobs:
host tests, native configuration, kernel, wireless (mac80211/hostapd),
networking (dnsmasq/iw/iwinfo/libubox), system/procd and toolchain as
appropriate. Benchmark separate mac80211 and hostapd shards if still the
critical path. The scope and final gate jobs are short and can remain.
All patch groups keep actual native prepare and respective prepared-source
regressions. DHCP hook check remains after appropriate source setup.
Use a small reusable local CI preparation helper or composite action
only if duplication becomes material. Each job reconstructs its own
private source tree from exact cached objects; do not share mutable
OpenWrt stamps or build directories across jobs. Never use a broad
restore-key to trust an incompatible source or prepared result.

The required check retains the stable name Required repository checks,
runs even on failure, and checks every declared required group.
Skipped is permitted only when the validated plan says it is unnecessary.
Missing output, cancelled required job or unexpected failure must fail.
Do not use continue-on-error for required work. Keep least privileges,
pinned actions, read-only checkout credentials, and cache trust boundaries.

### 4. Secondary optimizations

- Measure caching pinned feed Git objects. Current 51-68 s includes fetch,
  patching and indexing; cache exact feed objects only, not stale index.
  Bundle identity must include pins and submodule state; reapply patches.
- Native configuration currently repeats five config resolves (39 s PR).
  Keep both radio variants, explicit ccache on/off and package selection
  coverage. Remove repetition only by proving identical asserted results;
  one clean native config job can avoid rebuilding source tools.
- Scope checkout takes seconds; avoid speculative shallow history changes
  until classifier/base diff and full-history test dependencies are known.
- Repository-tests ~85 s including apt. Retain preinstalled-tool check,
  measure apt misses and test-family timings. Shard into a small matrix
  only if it becomes critical; confirm no missing tests and isolate races.
- Existing concurrency cancellation already removes superseded PR work;
  retain it. Add sensible measured per-job timeouts, bounded download
  retries and clear failure logs. Keep manual cold benchmarks isolated.
- Main push repeats verification after squash merge. Do not skip it now:
  observed post-merge LED failure demonstrates why exact source tree alone
  is not proof of deterministic execution. Later consider evidence-based
  reuse only for exact immutable inputs and preserved required-check policy.
- Do not add ccache for patch-only CI: it cannot accelerate network fetch
  or source unpacking. Do not use a full firmware build cache, Docker image,
  custom runner, or cross-repo artifact server until a measured need.
- Monitor CI already uses parallel jobs and matrices. Audit actual run
  timings separately against the current redesign, not by copying firmware
  workflow blindly. Release workflow is explicit workflow_dispatch;
  do not mix release publication with pull-request verification.

## Acceptance / benchmark matrix

Compare the same source tree, runner label and scope, using at least
three representative runs each for cold and warm paths where practical.
Measure queue time separately from execution, total wall clock, critical
path, aggregate runner time, cache bytes/hits, per-group download time,
patch time, CPU utilization, disk/free RAM, and exact assertions run.
Use manual benchmark_scope and bypass_cache controls; do not relax
production gates. Targets are hypotheses, not promised results:
docs/host <=2 min; warm config <=3 min; warm full <=4 min; cold full
<=6 min where network allows. Improve p50 and tail latency, not only
a single best run. Keep no paid consumption, cache <10 GB, stable
required check, no missed assertions, no signing or release change.
Stop adding complexity if duplication/restore overhead erases the gain.

Update this register and measured evidence after each PR. Link actual
run IDs and record regressions, decisions and outstanding work. Preserve
the current firmware workspace until FW-01/02 are independently qualified.

## Implementation checkpoint: PR #44

- CI-00: the sysfs fixture observes a complete policy iteration before
  reading the rule and LED files. The actual daemon is unchanged.
  Forty repeated five-test suites passed locally; the first parallel
  PR repository-tests job also passed.
- CI-01: archive cache manifest binds eight source archives to their
  current native recipe/kernel SHA-256. Cache contents are copied into
  private native DL_DIR only after verification. Missing/changed recipe
  hashes use ordinary native download; corrupted or linked archives fail
  closed. Real local round trip: 169,030,439 bytes across eight archives
  in 1.35 s. Hosted warm-cache qualification remains pending.
- CI-02/03: the conservative scope classifier emits the exact ordered
  verification matrix. Full/manual patch verification selects config,
  kernel, mac80211, hostapd, networking and system; known patch families
  select dependent groups. Unknown/structural changes select all. The
  stable required gate validates the plan and aggregate matrix result;
  invalid, missing or unexpected skipped results fail. All original
  eight prepare targets and prepared-source tests remain.
- CI-04: cache only exact shallow feed Git object packs. A plain Git
  bundle from a shallow checkout could not be imported into an empty
  repository because of missing parents. The replacement uses fresh
  git init, explicit pin as shallow boundary, strict index-pack, fsck,
  exact detached checkout and native patch/index processing. No cached
  config, credentials, worktree, hooks, indexes or prepared stamps are
  restored. All three current feeds total 28,370,753 bytes; local pack
  save 0.29 s, restore 3.13 s. A real isolated make source/feed run
  successfully restored pins, applied patches and passed --check.
  Feed pins with submodules or unsupported shallow history continue
  through native acquisition.
- CI-05: PRs restore caches; only main push or explicit manual dispatch
  saves. One configuration shard writes shared OpenWrt/OCI/Go/feed
  caches, and each patch group saves its own verified archives. This
  avoids simultaneous duplicate writes by the six jobs. Cache keys
  remain exact source-input keys. Existing cache retention/billing
  settings and historical cache entries are unchanged.

Initial hosted run 48068914065 (29edc50) started all seven execution
jobs at 13:19:46 UTC. Completed durations: repository 92 s; config
182 s; kernel 163 s; networking 137 s; system 141 s; mac80211 262 s.
Hostapd was still running at the last observation. These are job
durations, not final workflow elapsed time or controlled speedup.
The first review thread about manual patch_apply was answered and
resolved; the classifier and its regression explicitly confirm that
FULL=true overrides configuration-only manual scope.

Final local suite for the feed-object follow-up: 435 tests, 428 passed,
7 skipped, 0 failed. Current firmware and exact SDK still verify.
Temporary qualification trees used for feed/archive tests were removed
by their own scoped cleanup. No firmware compilation, dual AdGuard
compilation, router modification or paid runner was used.

Remaining acceptance: remote CI on latest PR head, review, cold cache
population and repeat warm full benchmark, representative host/config
scope runs, post-merge main gate. CI-06 and deeper config/index
deduplication remain pending measured results. FW/PKG/MON/REL work
register remains unchanged.

## Hosted log and warm-cache audit (179f341)

Audited four complete runs (106,184 log lines, 36 workflow jobs):
- 48068914065: initial parallel PR, 522 s, all passed.
- 48070569013: latest PR at 179f341, 283 s, all passed.
- 48070554260: manual cache-populating run, 207 s, all passed.
- 48071730357: same-head manual warm run, 254 s, all passed.

The first two 179f341 runs started concurrently, before the new cache
entries were published. All six OpenWrt bundle and OCI layer lookups
and the config Go archive lookup hit the prior exact main keys; the
new feed packs and five patch archive caches missed initially. The
manual run populated all six new entries. The warm repeat restored
all 24 requested cache entries (6 OpenWrt + 6 OCI + 6 feed + 5 patch
+ 1 Go), with zero misses. Each of six jobs independently restored
three exact feed commits (18 strict object validation/checkouts).
The five patch groups restored eight source archives, a verified
169,030,439 bytes total, into their private DL_DIR. OCI logs show
verified layer reuse and GCC 15.3.0 toolchain import. The native config
selected only experimental AdGuard and the expected optional modules.

| Verification group | First parallel job s | Populate job s | Warm job s |
| --- | ---: | ---: | ---: |
| repository-tests | 92 | 69 | 67 |
| config | 182 | 187 | 233 |
| kernel | 163 | 145 | 152 |
| mac80211 | 262 | 180 | 104 |
| hostapd | 506 | 113 | 119 |
| networking | 137 | 140 | 153 |
| system | 141 | 124 | 122 |

Native hostapd preparation fell from 367 s on the initial cold
parallel run to 2.62 s on the warm run. mac80211 fell from 132 s to
3.43 s. Warm kernel preparation took 9.80 s plus cache handling.
The whole warm run is 47 s slower than the unusually fast cache-
population run: its config job was 46 s longer (233 vs 187). This
does not indicate a cache miss. No controlled multi-run p50/tail
claim is made. The caches remove download variability from the five
patch groups; the config job is now the dominant warm critical path.

Warm native feed patch/index step elapsed 45.58–66.07 s, with
89–100% CPU. The three packs reconstructed in 2–3 s; no remote
feed fetch is needed for already restored exact pins. Remaining
time is native patch/index/install work. Config's optional native
feed verification alone took 74 s versus 49 s on the populate run.
Investigate detailed native indexing and optional Vantage/Go
materialization timings next; consider separate radio/toolchain and
native-option checks if duplicate setup is outweighed by critical
path savings. Do not cache a mutable worktree or prepared stamp as
proof of a passed assertion. Further optimize only with measured
results. Retain official native source verification.

All native jobs used 4 CPU runners and had about 14 GiB RAM and
85–88 GiB free disk at setup. No actual runner OOM occurred.
The OOM fallback and make clean error lines in repository-tests are
intentional negative test fixtures. The native logs contain the
same 15 distinct dependency-warning messages; warm run had 135
warning rows. Examples: libpam/libtirpc, bluez-utils, liblzma,
libzstd, libnetsnmp, libmesa/libwayland/libgraphene. None of these
optional package symbols or the warned optional consumers was
enabled in the retained production config. Continue to review
warnings on source changes; do not suppress or install unused
packages merely to make the logs quiet.

435 repository tests ran with seven skips. Six prepared-source
tests ran and passed in their designated shards (DHCP 1, dnsmasq
and libubox 3, ath11k 1, hostapd 1). The seventh was an actual
coverage gap: ccache absent on the repository-tests runner.
Add it to the conditional native test tool installation, require
gcc and ccache, and keep the test's cold/warm objects in temporary
fixture directories. Local real ccache test passed in 0.136 s and
scope/gate tests passed. Hosted confirmation on the follow-up
head is still required.

Cache listing (16 entries) totaled 2,688,930,536 bytes, including
197,214,937 bytes across the six new branch-local entries,
659,639,320 bytes of current main shared caches, and approximately
1.83 GB historical entries. The aggregate usage endpoint briefly
lagged the per-entry listing during publication. No cache deletion
or billing changes. New cache entries are on the qualification
branch; unrelated PRs need trusted main cache population after merge.
Keep PRs restore-only and measure post-merge main hit rate before
retiring redundant historical entries. Existing branch cache
population cannot establish cross-branch cache reuse.

PR #44 at 179f341 had all required checks and Revix Security passing,
one review thread resolved and none open. Keep draft until current
head and remaining scope/cache acceptance checks are reviewed.
Firmware f93d2a6cccc2f998f205821b58af89c8 and exact SDK reverified.
CI-01 hosted warm acceptance passed; CI-02/03 full matrix and gate
passed; CI-04/05 feed pack cache and observed resource logging
verified; further configuration/index optimization and representative
host/config dispatch, main population, repeated benchmarks and CI-06
remain open. No firmware build, AdGuard compile, router modification,
paid runner, or billing change.

### Follow-up: native configuration profiling and LED fixture cleanup

The af8c55e PR run 48072919961 passed the repository, kernel, networking,
mac80211, system and config jobs; hostapd was still acquiring cold source
at the last observation. Its branch-local warm archive caches were not
available to the PR merge ref. Default-branch population remains required.

CodeRabbit correctly noted that the LED fixture published its completion
marker before the background sleep PID was assigned. Publish the marker
after sleeper=$! instead, so TERM cleanup can reap the sleeping child.
No production daemon change. Another 40 repeated five-test suites passed.

The pinned upstream include/scan.mk explicitly uses .NOTPARALLEL and
scripts/feeds invokes per-feed update_index serially. A blanket -j4
setting does not solve this phase. Keep native indexing, avoid caching
mutable indexes or introducing concurrent writes into a shared tree.
Instrument optional recipe materialization, native preparation/Go
verification, and optional defconfig separately using GNU time, with
the same verification assertions. Evaluate splitting independent
configuration checks only after measured timing evidence; do not alter
the firmware build identity or relax native checks merely for speed.

## PR #44 merged and default-branch cache qualification

PR #44 at 3d60049 passed full PR 48074201048 (269 s), host-only
48074197095 (123 s), and configuration-only 48074203731 (206 s).
Repository tests: 435 total, 429 passed, six prepared-source tests
covered separately; ccache regression passed. Both review threads
resolved. Squash merge ab7d914 has the exact tested tree.

Main run 48077198728 passed all checks (680 s), with six new cache
entries saved. Its cold mac80211 preparation took 553.39 s; hostapd
154.47 s. The main warm manual run 48081912911 passed (339 s),
24/24 exact cache restores with zero misses, all eight previously
listed source archives restored, and the same exact pinned feed
checkouts. mac80211 still spent 214.91 s in native preparation.
Hostapd took 3.97 s, networking four targets 7.47 s combined,
procd 3.48 s, kernel 17.82 s. Main cache entries are usable.

After confirming the warm run, all old PRs 21/22/43/44 were merged,
no active/queued/waiting/requested run existed, and each non-main
candidate had an exact duplicate key on main. Deleted 13 explicitly
identified historical Actions caches (2,029,291,216 bytes). Preserved
all nine main cache IDs, totaling 856,849,842 bytes. The deletion
plan and resulting inventory are in local logs/ci44-audit.
No local compiler cache, firmware workspace, SDK or release artifact
was removed.

## Follow-up experiment: configuration split and missing archive

The configuration profiling (materialize 0.69–0.71 s, prepare
41.42–42.54 s, resolve 6.07–6.20 s) shows no benefit in adding
another Vantage source cache. Native installation and metadata
scanning dominate. The CI-only follow-up splits config and native
optional-feed verification into independent matrix groups, keeping
all existing native preparation/toolchain checks. Config scope
requires both groups; full and patch scopes include both. The
required gate rejects missing or malformed group plans. Shared
cache writer remains config; native group owns the Go cache.
No production build script or workspace fingerprint changes.
Measure full PR and manual config timings before accepting the
split; duplicated setup may offset the elapsed-time improvement.

The warm main mac80211 log restored 8,346,980 bytes of backports
source successfully but still took 214.91 s. The native
package/kernel/mac80211/broadcom.mk also declares Download/b43
unconditionally, even when the b43 module is not selected.
Its default broadcom-wl-4.150.10.5.tar.bz2 (3,888,794 bytes)
was missing from the cache manifest. The retained native download
matches the exact upstream SHA-256. Add the secondary source
using a conditional-recipe entry bound to the full reviewed
broadcom.mk SHA-256 and its specific hash assignment; an unrelated
recipe edit disables cache reuse. Both real mac80211 archives
round-tripped locally, 12,235,774 bytes total. Only the mac80211
cache key receives the additional manifest hash; the other four
patch group keys remain unchanged. Do not change the upstream
download definition or enable the unselected driver. A new cache
population and subsequent full warm qualification are still needed.
The missing secondary input is the strongest explanation for
the variable warm mac80211 duration, not yet a controlled hosted
before/after result.

Monitor initial read-only audit: normal integration run 47802160006
passed in 162 s, desktop browser 152 s (113 s browser fixtures),
mobile 141 s (100 s fixtures), native runtime 128 s (87 s tests).
Preview preparation 47802159765 passed in 203 s, of which 170 s
was waiting for exact integration CI. Current monitor cache usage
4,572,246,249 bytes across 47 entries. Do not modify the historical
monitor branch or active redesign; audit actual successor workflow
with its agents. MON-01/02 remain separate outstanding work.
