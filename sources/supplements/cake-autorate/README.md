# CAKE autorate supplemental package

Native noarch recipe for the immutable upstream tag v3.2.2, commit
`495038fd673a2146be08c2c4b76f77125c3c274b`. The archive SHA-256 is in the
Makefile. The upstream source is pinned; release r3 adds a narrowly scoped patch to
the controller's fping input path. The upstream script's internal version
text remains 3.2.1 even at the v3.2.2 tag. The library/defaults scripts
and GPL-2.0 license are unmodified. No upstream setup/uninstall script runs.

The r3 patch frames each fping response as an atomic message before sending
it alongside traffic-rate samples into the controller's shared pipe. It also
validates rate, timestamp, sequence, RTT and reflector fields before numeric
arithmetic. This guards against the interleaved fping/SARS records observed
in the live December 2026 crash loop.

Test the controller against the exact router/fping version before any live
rollout. “Monitor-only” is a manual test procedure, not a package command or
UCI mode: with the production service stopped, make a private temporary copy
of the controller profile, set both `adjust_dl_shaper_rate=0` and
`adjust_ul_shaper_rate=0`, and set both base rates to the live SQM limits.
Run the pinned controller against that copy for a bounded time with no other
controller running; verify latency samples, error logs and unchanged `tc`
qdiscs. Discard the temporary profile after testing. The upstream script is
not supervised by procd in this isolated test, so never leave it running as a
production instance. Package install or upgrade does not imply that the
controller should be re-enabled.

Build with the repository's explicit supplemental RECIPE workflow against the
exact supported firmware SDK. Keep the matching signed feed and manifest.
Do not build firmware or install this package automatically.

## Activation and recovery

Installation is not activation: the controller UCI flag defaults to 0 even
if OpenWrt creates the usual init symlinks. Existing primary shell configuration
is a conffile and is preserved. An old r1 controller is stopped before upgrade;
r1 had no explicit activation flag, so r2 requires a separate operator opt-in.
For an upgrade from an already opted-in r2 installation, normal init state
and the conffiles are retained. The package does not change SQM, firewall,
offload or network settings. Only use one controller for a given queue pair.

First verify working fixed-rate SQM with ordinary CAKE root qdiscs in both
directions. Set the named SQM queue and logical network in
`/etc/config/cake-autorate`, and check the administrator-owned
`/etc/cake-autorate/config.primary.sh` against the actual interface and IFB
redirect. Choose rates/reflectors appropriate for the line; no automatic plan
or offload tuning is performed. Only fping is supported by this recipe.
Then explicitly set enabled to 1, commit the controller config and start/enable
the init service. A missing/disabled/mismatched SQM queue, ambiguous redirect
or multi-queue/child CAKE fails closed. Readiness wait and respawns are bounded.
A kernel flock in the root-owned run directory prevents overlapping startup
and teardown (provided by the pinned firmware BusyBox configuration).
A matching interface reconnect or SQM/controller reload reconciles the service;
only the selected logical network triggers hotplug handling. Stop the controller
before a manual SQM restart or other external qdisc changes, then verify fixed
queues before starting it again. Upstream does not monitor arbitrary external
queue replacements; those changes while it is running are unsupported.

To turn off, set the UCI flag to 0, commit, stop and disable the service.
Stopping does not delete queues. If the same mapping, handles and configured
rates are still present, the supervisor attempts to restore SQM's fixed
rates; a replaced/disabled/changed queue is left untouched. Restoration also
requires the selected network to remain up. An ifdown stop does not touch the
queues after the link becomes unavailable; adapted rates can remain until SQM
recreates or resets them. After reconnect, verify fixed-rate SQM before starting
the controller. If rates are not restored, restart SQM explicitly and verify
fixed shaping. A forced kill or
power loss cannot guarantee restoration; verify SQM after reboot. Do not run
the upstream script outside the procd-managed instance except for the isolated,
bounded, no-shaper-adjustment qualification procedure described above.

For rollback retain the exact known-good signed previous APK and the private
configuration/activation state, matching dependencies and firmware identity.
Do not substitute another artifact solely because its package version matches.
Test changes between lower and higher subscribed rates, loss of reflectors, link flaps, reload,
stop, reboot and memory/load with real hardware before accepting migration.

The package explicitly depends on coreutils-stat for ownership and mode
checks: the exact firmware BusyBox configuration does not provide stat.
