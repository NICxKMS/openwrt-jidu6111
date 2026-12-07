# Status LEDs — configurable OpenWrt LED rules

The separate status-leds package (plus optional luci-app-status-leds)
controls user-selected LEDs, without changing the router's firmware image.
Installation is **disabled by default**. No LED is claimed until you add
rules and enable the service.

## Hardware and scope

JIDU 6111 has three independently controllable status LED channels:
green:status, blue:status, red:status. Each supports the timer trigger
for blinking. Other routers may choose their available sysfs LED names.
This package only controls LEDs referenced by enabled rules. On stop,
it restores each claimed LED and reapplies its individual OpenWrt
/etc/config/system settings; unrelated LEDs are left untouched.
It never rewrites that configuration.

## Editable conditions

Open LuCI -> Services -> Status LEDs. Conditions define observations,
and rules associate editable combinations of conditions with LED patterns.
The first matching rule in the list wins for each LED; conditions within
a rule can use ALL (AND) or ANY (OR).

Supported observation kinds: service (procd running state), network
(logical interface up), uci (read-only option), health (on-demand
cake-autorate-health JSON), constant, and custom. Custom invokes an
administrator-installed root-owned executable from
/etc/status-leds/checks/NAME with a 2-second timeout. No arbitrary shell
commands from the browser/UCI are executed. Comparison operators:
eq, ne, gt, ge, lt, le. Unknown observations never match, even for ne.
Rules have solid, blink, heartbeat and off modes, plus configurable blink
timings (50-5000ms). No rule match means the *claimed* LED turns off.

Example: make a condition (kind=service, target=adguardhome,
operator=eq, expected=1). Make another condition (kind=health,
target=cake-autorate, operator=eq, expected=healthy). Add a green:status
solid-on rule using BOTH conditions, with logic ALL. Below it, add a
green:status blink rule that only references the AdGuard condition.
The ordering ensures solid green when both are healthy, and blinking
green when AdGuard is running but CAKE's health is not confirmed.
Similarly, define a red or blue rule using any combination you want.

For a rule that always matches, define a constant condition with
target=1, operator=eq, expected=1. The package intentionally ships no
preset enabled rules. The LuCI editor is suitable for mobile and laptop.

## Composite RGB rules and complex logic

Choose virtual LED rgb:status for a combined color. Supported outputs
are red, green, blue, yellow, cyan, magenta, white, and off. These are
binary additive combinations, not arbitrary hex colors. A matching rule
controls all three channels in the same policy cycle.

Each rule supports ALL (AND) or ANY (OR) condition references, and each
condition can be inverted using NOT. A missing or unreadable source
never matches, even with NOT.

Example editable RGB rules, highest priority first:
- AdGuard running AND autorate healthy: solid green
- AdGuard running AND NOT autorate healthy: blink yellow
- NOT AdGuard running AND autorate healthy: blue heartbeat
- Both confirmed inactive: solid red

Nothing above is installed as a preset: the owner chooses every rule,
color and blink timing in LuCI. For nested logic such as
(A AND B) OR (C AND NOT D), use adjacent rules with the same LED action
above the lower-priority fallback. Higher-priority single-channel
rules can override one channel of an RGB action.

## WAN throughput conditions in Mbps

Choose Live WAN traffic (Mbps), target wan:rx for download,
wan:tx for upload, or wan:total for combined directions. Use an
integer Mbps threshold (e.g. 15 or 100) with comparisons, AND/OR/NOT,
colors, blink patterns and rule priority.

This is **WAN traffic currently being used**, not a speed test,
subscription limit, Ethernet link rate, or CAKE shaper setting.
Readings average consecutive 5-60-second LED rule evaluations.
First sample, link down, counter reset, interface change, invalid
reading or a gap over 180 seconds is unknown (never matched under NOT).
Switching between 30 and 100 Mbps plans needs no configuration edit.

**No throughput history is stored.** One procd-supervised shell
process retains only the previous WAN RX/TX counters, interface
name and uptime in fixed-size RAM variables, overwritten each sample.
There are no bandwidth history files, extra collectors, cron checks,
databases, network probes, or flash writes. If no rule requests WAN
usage, no traffic sampling occurs. Many matching LED rules still
share **one WAN query and two sysfs counter reads at most per cycle**
using ash builtins instead of launching an extra executable.

Each unique condition is evaluated **once per refresh**, then reused
for all three RGB channels and across higher/lower priority rules.
Both successful results and failed/unknown results are cached only
in RAM for that one scan. At most 32 distinct observations are
evaluated per refresh, including at most four separately installed
custom-script checks (each limited to 2 seconds). The CAKE health check
is limited to 3 seconds. Excess configured conditions evaluate as
unknown instead of initiating unbounded checks.

The built-in traffic source intentionally supports only wan:rx,
wan:tx and wan:total to avoid an unbounded list of sampled interfaces.
Other interfaces can use a separately installed bounded custom check.
The existing small LED current-state files in /var/run/status-leds
(tmpfs) only change when an LED pattern changes, and are removed on
service stop; they are not throughput history.

For example, WAN download >100 Mbps can select solid cyan, followed
by WAN download >15 Mbps blinking blue, then idle/service rules.

## Resource and operational properties

A single procd-supervised shell process scans conditions at a configurable
5-60 second interval (default 15). Linux sysfs timer hardware performs
blinks without additional loops or per-LED processes. Applied patterns
are cached to avoid rewriting sysfs every scan. Unsupported trigger
errors are reported once per affected LED per service lifetime rather than
flooding logd on every refresh. No separate periodic CAKE
cron job is required. All state is in /var/run (RAM), no flash polling writes.
On-demand read-only status: /usr/sbin/status-leds-status.

The UCI configuration file is /etc/config/status-leds. Enable the
status-leds service after saving rules; use
/etc/init.d/status-leds restart after CLI changes. When stopped, OpenWrt's
standard LED configuration is restored automatically.

A service showing running is not proof of effective DNS filtering; a
healthy CAKE rate at its idle baseline is not proof of broadband capacity.
Use a custom read-only check when deeper end-to-end confirmation is needed.
A manual LED controller writing to the same sysfs LED can conflict with
this package; avoid multiple owners for one LED.

Build status-leds and luci-app-status-leds as separate package targets
using the existing signed, exact-base SDK supplemental package workflow.
Do not rebuild the complete firmware to install these.
