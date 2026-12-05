# AdGuard Home 1.0.0-r6 (opt-in supplement)

This maintained native recipe is based on the pinned OpenWrt AdGuard Home
1.0.0 recipe and the existing local client-identity and RAM-staging patches.
The upstream source and frontend archives are verified by the SHA-256 pins in
Makefile. The previous r4 recovery artifact must remain separate; changed
payloads use r6; preserve earlier r5 test-only qualification artifacts as historical evidence. No part of this recipe is selected by the firmware image.

Use the matching firmware release SDK and the native explicit RECIPE
workflow. Do not reuse packages from another build or change signing trust.
The independently packaged LuCI application is optional.

## Lifecycle and migration

Fresh installations do not start the service until the operator explicitly
sets the UCI enabled option and starts it. The legacy configuration and r4
artifacts are not automatically moved or removed. Before upgrading, disable
LAN DNS enforcement and back up the service configuration and package
recovery artifacts. Verify DNS after enabling r6 before re-enabling
enforcement. The unconfigured web setup remains loopback-only.

The init script accepts the dedicated /etc/adguardhome config directory and
a dedicated mode-0700 service-owned absolute RAM work directory under /tmp (the normal
/var/lib path resolves into RAM). An existing directory is never recursively
chowned. Correct ownership and paths offline before enabling the service;
do not use broad jail mounts. An unsupported custom config path must be
migrated explicitly, not automatically.

## Persistent filter cache (optional)

By default all filter data stays in the RAM work directory. To opt in,
prepare a dedicated mode-0700 service-owned persistent directory at
/etc/adguardhome/filters or a dedicated mount's adguardhome-filters directory
and set the filter_cache_dir option to its absolute canonical path.
The daemon creates a missing filter link as its unprivileged service user
after reboot. It refuses an existing conflicting link or directory instead
of moving or deleting data. Preserve any existing filter data before
migration, and leave the option empty to keep the normal RAM-only layout.

Downloads are staged outside the persistent filter directory. A single
exclusive RAM staging file and serialized writer enforce a 16 MiB upper
bound on raw and normalized bytes across concurrent updates. An interrupted
staging file blocks further updates until the service is stopped and the
specific stale stage is removed, or RAM is reset on reboot. Cleanup failures
are reported before replacing a persistent list. HTTP and local
input errors leave the previous list intact. Changed normalized rules are
copied to an atomic destination-side pending file; unchanged contents do
not rewrite the list bytes, but successful unchanged checks update its
mtime to preserve the refresh schedule across reboot. This is a small
metadata write, not zero NAND writes. The configured update interval is
unchanged.

## Neighbor identity (optional)

Set neighbor_interface explicitly to an appropriate LAN interface to enable
a root-owned read-only snapshot mounted into the jailed service. The
producer is bounded to 256 entries and 32 KiB, and publishes atomically. The
pinned firmware BusyBox provides ip neigh (IP and FEATURE_IP_NEIGH); the
init script checks the actual provider/interface before enabling the feature.
Invalid, missing, stale, conflicting or truncated data falls back to native
client handling. The hint is not an authentication mechanism and must not
be used to enforce access control. The hint affects statistics only; native DHCP, explicit client IDs,
anonymization and querylog behavior are preserved. Empty interface disables
the snapshot producer and consumer. A stopped producer expires within 35 seconds.

Qualification is distinct from deployment: use test keys for isolated
build qualification, existing signatures for read-only recovery checks,
and a separately authorized trusted signing and live migration step.
