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

Eight relevant local archive sizes total 169,030,439 bytes (~161 MiB):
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
