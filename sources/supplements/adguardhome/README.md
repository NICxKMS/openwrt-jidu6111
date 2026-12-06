# AdGuard Home 1.0.1 (opt-in supplement)

This maintained native recipe updates the OpenWrt AdGuard Home packaging to
upstream v1.0.1 (commit `7a5e3850720d4479be09824b5663c08bcb0e897d`). Source and
frontend archives are checked against the SHA-256 pins in Makefile. The GPL-3.0
license and Go 1.27.4 requirement are unchanged. All previous 1.0.0 recovery
artifacts and qualification records remain separate; they do not qualify 1.0.1.
No part of this recipe is selected by the firmware image.

Use the matching firmware release SDK and the native explicit RECIPE
workflow. Do not reuse packages from another build or change signing trust.
The independently packaged [maintained LuCI application](../luci-adguardhome/README.md) is optional.

## Lifecycle and migration

Fresh installations do not start the service until the operator explicitly
sets the UCI enabled option, enables the init script for boot, and starts it. Legacy configurations without an
enabled option remain stopped until deliberate migration. Preserve both
conffiles and explicitly choose the enable, cache and neighbor opt-ins;
legacy configuration and recovery artifacts are not automatically moved or removed. Before upgrading, disable
LAN DNS enforcement and back up the service configuration and package
recovery artifacts. Verify DNS after enabling 1.0.1 before re-enabling
enforcement. The unconfigured web setup remains loopback-only. An existing configuration
without a named web user and bcrypt password hash is refused before listeners
start. Preserve the existing YAML and repair it offline; do not delete it
to force setup or silently disable authentication.

The UCI `memlimit` is a canonical decimal MiB integer (1–4096), or zero
to leave GOMEMLIMIT unset. The upper bound guards invalid configuration,
not RSS. Convert legacy byte values explicitly before enabling (134217728
bytes = 128 MiB). Invalid or oversized values are refused; the conffile
is never automatically rewritten. Restore the matching saved configuration
when rolling back to a byte-based version.

The init script accepts the dedicated /etc/adguardhome config directory and
a dedicated mode-0700 service-owned absolute RAM work directory under /tmp (the normal
/var/lib path resolves into RAM). An existing directory is never recursively
chowned. The default RAM leaf may be tightened from 0755 or 0750 to 0700 only when its canonical path, tmpfs and ownership match. Other directories remain strict. Correct other ownership and paths offline before enabling the service;
do not use broad jail mounts. An unsupported custom config path must be
migrated explicitly, not automatically.

### Reboot and migration checks

Before upgrading a previous manually configured installation, inspect enabled
init scripts for an old standalone filter-cache initializer (for example
`/etc/init.d/adguard-filter-cache`). After confirming its sole purpose is
creating the old filter-cache link, disable that script rather than deleting
it. The maintained daemon creates the link itself. Keep the existing filter
files and YAML. Verify the active UCI configuration against any `.apk-new`
file; do not blindly replace the active configuration.

After enabling the service, check its named daemon instance and test actual
DNS queries on the configured LAN addresses. A successful APK transaction
or an empty procd registration is not a healthy resolver. If preparation
fails, inspect `logread -e adguardhome-init` and the reported path/ownership.
Interface-up and mount events can retry an enabled unavailable daemon;
a healthy resolver is not restarted by those events.

## Persistent filter cache (optional)

By default all filter data stays in the RAM work directory. To opt in,
prepare a dedicated mode-0700 service-owned persistent directory at
/etc/adguardhome/filters or a dedicated mount's adguardhome-filters directory
and set the filter_cache_dir option to its absolute canonical path.
For external caches the parent must be an actual mounted, distinct persistent
filesystem before service start. Missing or ambiguous mounts fail closed;
verify the media and mount lifecycle separately. Do not unmount while running.
The daemon creates a missing filter link as its unprivileged service user
after reboot. It refuses an existing noncanonical or conflicting link or directory instead
of moving or deleting data. Preserve any existing filter data before
migration, and leave the option empty to keep the normal RAM-only layout.

Downloads are staged outside the persistent filter directory. A single
exclusive RAM staging file and serialized writer enforce a 16 MiB upper
bound on each raw/normalized stream across concurrent updates. This is not a
whole-process memory limit: a changed list may require a second destination
copy (also in RAM when persistence is disabled). GOMEMLIMIT is a soft Go
runtime limit in MiB, not an RSS cap. On Linux, an exclusive directory lock
protects staging across processes. An abandoned regular, private, single-link
staging file owned by the service user is recovered automatically after the
previous process exits. Unexpected objects are refused and must be investigated
offline. Cleanup failures
are reported before replacing a persistent list. HTTP and local
input errors leave the previous list intact. An empty or comment-only first
download is rejected; existing-list refreshes retain upstream semantics. Raw
inputs of exactly 16 MiB are permitted (subject to the HTTP limit), while
one extra byte is rejected. Changed normalized rules are
copied to an atomic destination-side pending file; unchanged contents do
not rewrite the list bytes, but successful unchanged checks update its
mtime to preserve the refresh schedule across reboot. This is a small
metadata write, not zero NAND writes. The configured update interval is
unchanged.

### Changing cache mode

Do not change the cache option while the resolver is running. First arrange a
working independent DNS fallback, stop AdGuard Home, and back up its YAML,
UCI settings and filter files. For RAM → persistent, provision the destination,
copy/verify the filter files, and move the old RAM filters directory to a
separate backup name before setting the canonical cache path. For persistent →
RAM, verify the current filters entry is a symlink to the configured cache,
remove only that link, and clear the UCI cache option; the daemon will recreate
the RAM directory and download filters as needed. The persistent source files
remain untouched. If a local filter is not downloadable, copy its verified
contents into the new RAM directory before starting. Keep service ownership
and mode 0700 for directories. Start and test DNS before restoring enforcement.
If validation fails, stop and restore the saved configuration and directory/link
layout rather than forcing startup or deleting the cache. LuCI displays cache
mode without offering a potentially disruptive in-place toggle.

## Downstream Go optimizations

The recipe prepares checksum-pinned golibs, dnsproxy and urlfilter modules in
the generated Go workspace; it never edits the shared module cache. The
ordered manifest binds official module checksums and every patch digest.
The existing patch catalog records upstream provenance and dependencies.
The compact shortcut index includes the host-index sizing correction; do
not additionally apply PR54 or PR59. The local window-order adaptation
preserves the pinned release's matching order. The parsed-rule cache is
bounded to 16,384 entries per storage. The default optimized profile is 1.0.1o-r6. The experimental profile is
1.0.1x-r6 and selects the complete pinned urlfilter revision 909f167 instead
of the optimized urlfilter series. All common application, golibs and
dnsproxy patches apply to both profiles. The rebuild lifecycle backport deliberately excludes the upstream
fingerprint and forced-GC policy changes. Existing staging, subscription
identity, persistence, and DNS recovery behavior remain in place.

Build using the exact SDK and qualification workflow. Verify the generated
module replacements and binary build metadata; a local replacement has no
upstream module sum in the binary, so the recipe tree and manifest are part
of its provenance. The shared scanner-publication patch requires the scanner error contract in the optimized PR56/PR60 adaptations or the experimental local adaptations, selected by the dependency manifest. Related review corrections are consolidated into their logical parent patches; the pinned experimental contributor patch remains unchanged. The preparation helper verifies the module checksums
before patching. Any patch or module change requires a new package release
and fresh qualification.

### Build both profiles

From the firmware repository, qualify and materialize both engine recipes
together in a new private output directory using the matching SDK.

For test-only qualification, build both profiles together:

```sh
python3 -B scripts/build-adguardhome-profiles.py \
  --channel development --tag v1.1.0-dev.2 \
  --qualification-public-key /private/release-public.pem \
  --key /private/test-key.pem --output /private/new-agh-qualification
```

The helper resolves the exact SDK once and uses one native workspace for both
profiles. It builds with eight jobs and retries a failed native compilation
with four jobs; it keeps one `build.log` with native timings and separate receipts.
An optional `--go-bootstrap /path/to/precompiled/go` uses the pinned SDK's
native external-bootstrap configuration. For example, obtain the matching
Go 1.27.4 root with `GOTOOLCHAIN=go1.27.4 go env GOROOT` on a Linux host;
verify the downloaded toolchain and use its absolute root, not its bin/go.
The native compiler is still built once on a cold SDK.

The native SDK cache under the build root's `package-sdk-cache/` is shared
by paired and single-profile builds with matching SDK, host, recipe and
bootstrap inputs. Both profile build directories are retained inside that
SDK. Materialized profile snapshots omit this top-level guide, so editing
only the guide does not change the native recipe hash. Native content-based preparation stamps and the shared Go action
cache avoid redoing unchanged compilation. Output directories remain independent. For test-key qualification, the
canonical release public key differs from the requested APK signer. Switching from test-key qualification to an authorized
release-key build keeps the compiled objects but removes the previous
signed APKs and regenerates and verifies the new feed natively.

Use the same `JIDU6111_BUILD_ROOT`, `JIDU6111_DOWNLOAD_CACHE` and
bootstrap root for both invocations. Export `JIDU6111_GO_BOOTSTRAP` once
if using a trusted precompiled Go installation; this works for both the
paired helper and the normal package command. Changed SDK, native recipe,
host or builder inputs use a different cache group. Failed or interrupted
groups cannot be accepted as ready. Use `make storage-report` to inspect
retained caches. Preview with `make prune-package-cache` and remove a
specific inactive group with `make prune-package-cache CACHE_GROUP=<id> APPLY=1`. Preserve exact SDK archives and qualified output feeds.

For separately authorized signed builds, use the **same** qualified recipe
snapshots (`/private/new-agh-qualification/recipe-optimized` and
`/private/new-agh-qualification/recipe-experimental`). Verify their full tree digests, builder digest and
SDK identity against both qualification receipts before signing. Do not
materialize different snapshots or reuse old qualification receipts after
a build-input change. The native builder accepts
`--next-profile RECIPE OUTPUT` alongside the first `--recipe` and `--output`
and optional `--go-bootstrap`, retaining the same independent feed verification.
Use the existing team build lock when other agents are active.
Both packages have the name
`adguardhome`, but distinct APK versions and recipe digests. The installed
profile marker is `/usr/share/adguardhome/engine-profile`. APK versions use
`o` for optimized and `x` for experimental with independent numeric revisions.
The source pin and embedded upstream version remain 1.0.1. Preserve both
qualified artifacts for explicit package-level switching. Never combine the
experimental and optimized APKs in one automatic update feed; the solver
would prefer the x-suffixed version. A switch back to the o-suffixed version is an intentional downgrade, reviewed by the installer
with the same configuration backup and recovery prerequisites. No hot
switching or second daemon is required.

### Package installer

Once separately authorized trusted signing has produced both installable feeds,
store them under the matching firmware build ID:

- `$XDG_STATE_HOME/jidu6111/supplements/<build-id>/adguardhome/1.0.1o-r6/`
  — AdGuard Home — Optimized.
- `$XDG_STATE_HOME/jidu6111/supplements/<build-id>/adguardhome/1.0.1x-r6/`
  — AdGuard Home — Experimental Filter.

The default state root is `~/.local/state`. Run `make install-packages` to
discover an installable profile, or select one explicitly:

```sh
make install-packages ADGUARD_PROFILE=optimized
make install-packages ADGUARD_PROFILE=experimental
```

Use `ADGUARD_FEED=/private/signed-feed` with an explicit profile to override
the location, or `ADGUARD_PROFILE=none` to use only the ordinary base feed.
Only one engine feed is available in each session. The installer requires
the matching signed firmware receipt, asset hashes, architecture and native
APK verification. Test-only qualification outputs are not installable.
When the other known engine is installed, the matching signed feed exposes
a separate Switch engine action. It previews and admits only the exact
o-to-x or x-to-o transaction, with no other APK changes. Ordinary updates
cannot perform that transition. Keep a configuration backup, working DNS
fallback and the previous signed feed before confirming; the installer verifies
APK state and, for an existing installation, checks the preserved enable state,
running binary, DNS bindings and queries. It reports runtime failures separately
and does not automatically roll back the service. Hardware qualification remains
a separate requirement.

Review fixes preserve bytes returned with errors, route non-ASCII URL
patterns to the rune-aware regexp, and correct lowercase DNS request fields.
The experimental variant also rejects case-folded regexp shortcuts.
At the owner's direction it retains the original ultra-compact split index
and shortcut-window policy. Simple network matches precede general matches;
equal-priority rule and list attribution can therefore differ from the
pinned release. This is an accepted experimental trade-off, not a claim of
full equivalence. The 116-case differential fixture has six known attribution
differences versus optimized; matched-rule sets and match status agree in
that fixture. Full real-filter and hardware qualification remains required.
The optimized profile retains its compatibility-oriented ordering.

## Neighbor identity (optional)

Set neighbor_interface explicitly to an appropriate LAN interface to enable
a root-owned, service-group-readable snapshot mounted into the jailed service.
The directory and file are mode 0750 and 0640 respectively. An older
incompatible snapshot directory is refused; reconcile ownership offline or
reboot before opting in. The
producer is bounded to 256 entries and 32 KiB, and publishes atomically. The
pinned firmware BusyBox provides ip neigh (IP and FEATURE_IP_NEIGH); the
init script checks the actual provider/interface before enabling the feature.
Invalid, missing, stale, conflicting or truncated data falls back to native
client handling. The hint is not an authentication mechanism and must not
be used to enforce access control. The hint affects statistics only; native DHCP, explicit client IDs,
anonymization and querylog behavior are preserved. Empty interface disables
the snapshot producer and consumer. An orderly producer stop removes its snapshot; abnormal termination
can retain a hint until the 35-second freshness limit (and the short in-process
cache). Native policy and query logging remain unaffected.

Qualification is distinct from deployment: use test keys for isolated
build qualification, existing signatures for read-only recovery checks,
and a separately authorized trusted signing and live migration step.

The post-upgrade installer checks each retained TCP/UDP DNS binding. A matching
negative NXDOMAIN response (including an intentional filtering rule) counts
as a responding resolver; transport errors and SERVFAIL do not. This is a
liveness check, not a proof of unrestricted upstream resolution.

### Optional compressed query logging

The future r6 profiles populate missing query-log storage settings on startup using the native YAML loader and configuration writer. Existing explicit settings are retained; a missing mode defaults to fast LZ4 and a missing budget to 16 MiB.
Query history is disposable; changing formats or recovering corrupt storage
may discard it. DNS availability takes precedence over optional log storage.
**First r6 startup:** an existing YAML file without `storage_mode` automatically
selects LZ4 and removes the previous JSON query-log files. If history matters,
back up those files with the daemon stopped or explicitly set
`storage_mode: json` before the first r6 start. Existing explicit modes are not
overwritten.

In the existing `querylog:` section of AdGuardHome.yaml, the supported
`storage_mode` values are `json` (explicit), `lz4` (recommended fast
compression), and `lz4hc` (higher compression). Compressed modes accept
`storage_max_mib` from 3 to 256, with 16 MiB used when omitted or zero.
JSON mode ignores this budget. Keep 16 MiB initially on a 512 MiB router.
The budget includes page-rounded committed blocks and staging reserve,
not the entire process heap, inode metadata, or search buffers. The pending
ring has a separate 2 MiB admission estimate and 2048-entry cap.

Stop the daemon before changing modes. LZ4 and LZ4 HC share a storage
format; new records use the selected encoder after restart. Switching
between JSON and compressed storage discards incompatible history.
No offline migration is required. The optional migration utility is a
developer tool, not installed by the router APK. From a fully patched and
prepared AdGuard source tree on a compatible Linux host, build it with the
same Go toolchain and dependency preparation as the daemon:
`go build -o /private/querylog-migrate ./cmd/querylog-migrate`. Work only on
frozen copies of stopped-service history. For example (use actual paths
and omit the rotated file if absent):

```sh
/private/querylog-migrate -mode import -budget-mib 16 \
  -dest /private/new-blocks /private/querylog.json.1 /private/querylog.json \
  > /private/import-receipt.json
/private/querylog-migrate -mode export -budget-mib 16 \
  -dest /private/roundtrip.json /private/new-blocks \
  > /private/export-receipt.json
```

Both destinations must be new. Verify that the receipts have matching record
counts, raw byte counts and SHA-256, and compare the exported bytes with the
original files concatenated in the same order. Import rejects malformed or
oversized records and insufficient budget rather than silently losing data.
Activation is a separate manual operation: keep the service stopped, back up
the YAML and both original history formats outside the work directory, place
the verified private staged directory at the daemon's `querylog.blocks`
path with the correct service ownership and mode 0700, set the matching mode
and budget, then start and verify DNS and log reads. If activation fails,
stop, restore the original YAML and history from the backups, and restart.
Do not overwrite an existing store or activate a partial conversion.

Compressed HTTP searches admit one request at a time. They cap
`offset + limit` at 2000 and retained decoded entry admission estimates at
16 MiB (not a process RSS limit). An oversized request returns HTTP 400; retry
with a smaller limit and/or an older time window. This is an intentional
difference from upstream JSON offset pagination for an embedded device.
`older_than` remains a strict timestamp filter: records exactly equal to
the boundary are excluded. Use offset pagination within the same window
and count/byte limits for equal-timestamp records; arbitrary deep offsets or
complete enumeration of ties beyond that limit require JSON mode or offline
export. No new opaque cursor API is introduced.

On confirmed compressed-block corruption, startup attempts one safe reset
of recognized regular log files in the private block directory and opens a
new store. Unknown entries, symlinks and unsafe directory types are not
recursively removed. Permission and ordinary I/O failures preserve compatible
history and suspend logging while DNS remains available. If reset fails,
logging is likewise suspended; restart after correcting storage access. Invalid configuration
remains an error. Retention is best-effort. Logs in the default tmpfs work
directory do not survive router reboot. Mode fields are configured in YAML;
hardware restart, latency and memory qualification remain necessary.
