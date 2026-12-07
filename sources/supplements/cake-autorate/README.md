# CAKE autorate supplemental package

Native noarch recipe for the immutable upstream tag v3.2.2, commit
`495038fd673a2146be08c2c4b76f77125c3c274b`. The archive SHA-256 is in the
Makefile. The upstream source is pinned. Release r6 retains the r4 parser
patch and adds a read-only health checker that can report disabled service
status without opting users into autorate. The upstream script's internal
version text remains 3.2.1 even at the v3.2.2 tag. The library/defaults scripts
and GPL-2.0 license are unmodified. No upstream setup/uninstall script runs.

The r4 patch frames each fping response as an atomic message before sending
it alongside traffic-rate samples into the controller's shared pipe. It also
validates rate, timestamp, sequence, RTT and reflector fields before numeric
arithmetic. This guards against the interleaved fping/SARS records observed
in the live December 2026 crash loop.

Test the controller against the exact router/fping version before any live
rollout. “Monitor-only” is a manual test procedure, not a package command or
UCI mode. Before testing, record the current `cake-autorate.primary.enabled`
flag and init boot-enabled state. Temporarily set the UCI flag to 0 and commit,
stop the production service, and disable its init service to prevent hotplug
or procd from relaunching it. Verify no existing controller process remains.
Make a private temporary copy of the controller profile, set both
`adjust_dl_shaper_rate=0` and `adjust_ul_shaper_rate=0`, and set both base
rates to the live SQM limits. Run the pinned controller against that copy for
a bounded time with no other controller running; verify latency samples,
error logs and unchanged `tc` qdiscs. Ensure the isolated process exits and
discard the temporary profile before restoring the original UCI and boot
states. Restart the supervised service only if it was originally active and
the queues are healthy. The isolated test is not supervised by procd; never
leave it running as a production instance. Package installation or upgrade
does not imply that the controller should be re-enabled.

Build with the repository's explicit supplemental RECIPE workflow against the
exact supported firmware SDK. Keep the matching signed feed and manifest.
Do not build firmware or install this package automatically.

## Visibility and automatic fault detection

The supplied example now starts at **25,000 kbit/s in both directions**;
this is an adaptive starting point, **not** a permanent throughput ceiling.
The example emits controller `SUMMARY` and `SHAPER` records into a bounded
RAM-backed log (rotation every 10 minutes or 256 KiB, whichever comes first).
The operator must choose an appropriate link-specific minimum, maximum,
reflectors, and the correct interfaces. Existing profiles are conffiles and
remain unchanged during upgrades.

`/usr/sbin/cake-autorate-health` provides one read-only JSON health snapshot
using procd running state and respawn count, the presence of live fping probes,
fresh controller summary records, the actual root CAKE queue bandwidths, the
rate-adjustment flags, and configured bounds. It distinguishes `healthy`,
`degraded`, `broken`, and `disabled`. A base rate displayed while the line
is idle is **not a failure** and the status does not estimate subscribed line
capacity. Healthy means the controller has recent processing evidence; it does
not guarantee every bandwidth increase or a speed test result.

Package installation/removal explicitly reloads an already running OpenWrt
cron service after modifying its crontab, because direct appends may not be
noticed by a previously running BusyBox crond. A disabled cron service is not
enabled automatically.

Every two minutes OpenWrt cron invokes
`cake-autorate-health --watch`. It records **only state/reason transitions**
in syslog under the tag `cake-autorate-health` and keeps deduplication state
under `/var/run` (RAM). It does not create a resident watchdog, change SQM,
restart services, or install an external alert transport. Monitor these
syslog transitions with the existing Router Monitor/log pipeline, and view
configured rates and recent `SUMMARY`/ `SHAPER` evidence in its Services
details. To receive a notification off-router, configure a connected alert
channel or scheduled health watch; syslog alone is not a phone push alert.
If the controller is running without recent valid records, health is
`degraded` rather than being falsely reported healthy. Enabling
`enable_sleep_function=0` gives continuous records for this check; users who
keep sleep enabled may occasionally see stale-record warnings while idle.

Use `logread | grep cake-autorate-health` for transition history. On an
unexpected `broken` or `degraded` status, inspect `/etc/init.d/cake-autorate
status`, `tc qdisc show dev wan`, `tc qdisc show dev ifb4wan` and the
bounded controller log. Do not infer real line speed from the configured
CAKE rate alone.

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
