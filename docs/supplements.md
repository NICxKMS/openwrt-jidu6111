# Maintained optional supplements

This repository is the source of truth for the maintained firmware and optional
recipes. Firmware releases are immutable. An optional package build must target
the exact selected managed release, not the current main commit or a rolling
upstream feed. Nothing here is automatically installed or activated in the
firmware image. The separate Router Monitor repository retains its own release
and maintenance workflow.

## Source catalog

These are the maintained recipes at the current source revision. The recipe version is not an assertion of publication or installation. Use the reviewed source revision and exact SDK for the intended release.

| Optional component | Maintained source | Recipe version |
| --- | --- | --- |
| AdGuard Home | [Native recipe and guide](../sources/supplements/adguardhome/README.md) | 1.0.1-r1 |
| CAKE autorate | [Native recipe and guide](../sources/supplements/cake-autorate/README.md) | 3.2.2-r2 |
| Vantage core, theme, traffic, optional APS and Tailscale tiles | [Pinned materializer and guide](../sources/supplements/vantage/README.md) | 1.3.0-r2 |
| DNS enforcement operator helper | [Operator guide](../scripts/router/README.md) and [script](../scripts/router/dns-enforcement) | Source revision |

The [patch catalog](patches.md) distinguishes supplemental AdGuard patches from the base feed recipe. Never reuse an installable or published package version for changed bytes. Test-key qualification may use the production recipe version, but its differently signed artifacts are never installable. Select only needed Vantage packages; APS and Tailscale are optional. No permanent external feed or new signing trust is required.

## Exact SDK qualification and packaging

Use the existing builder with an explicit recipe and retained matching SDK.
The strict mode pins every installed base-image version, refuses to replace
a base package, verifies concrete solver selections, avoids automatic
historical cleanup, and refuses SDK reconstruction. The legacy unmanaged
Stable release cannot use this workflow; preserve its recovery assets.

Routine isolated qualification (use a distinct private test key and the
canonical release public PEM, both already prepared under private state):

```sh
python3 -B scripts/package_build.py build \
  --channel development --tag MANAGED_RELEASE_TAG --exact-base \
  --qualification-public-key /private/canonical-public.pem \
  --key /private/test-key.pem --recipe sources/supplements/cake-autorate \
  --output /private/new-qualification-directory cake-autorate
```

Use the actual managed channel/tag and a new output directory with an existing
parent. For Vantage, first materialize the pinned recipes using its guide,
then provide the explicit recipe and required `--dependency-recipe NAME=PATH`
arguments. The qualification result contains test-key signed APKs/index and
`qualification.json`, not an installable `firmware.json` receipt. Never import the
test key into router trust, rename the receipt, or bypass verification.

Only with separate authorization, use the same reviewed inputs and rebuild with
`--exact-base`, the authorized existing firmware-trusted private signing key
instead of the test key, and no `--qualification-public-key`. This produces
the normal `firmware.json` receipt. Retain builder and SDK digests, recipe
tree digest and reviewed source revision, upstream pins, exact build identity,
output digests and solver results. Materialized/sibling recipes may have a
content digest rather than an automatic canonical source-commit field; record
the source revision and pin separately. Use the normal [package installer](packages.md)
and explicit supplemental directories. No unsigned install, automatic
activation or production publication is implied.

## Service configuration and recovery

Before any live migration, record the exact installed package identities,
save matching signed APKs and current private configuration, and ensure
wired administrative access and an available rollback path. Matching package
names/versions alone do not establish identical artifacts. Do not delete
unreconciled same-version candidates or substitute one on the basis of a
filename. Test qualification is not proof of installed byte identity or of
hardware behavior.

AdGuard Home is optional: keep dnsmasq DHCP and local-name handling, validate
actual IPv4/IPv6 resolver bindings and advertised DNS, and avoid listener
conflicts. The opt-in persistent filter cache uses RAM staging with bounded
input and atomic changed-list replacement. Unchanged list checks may update
timestamps. External persistent cache requires a mounted distinct filesystem.
Neighbor snapshots are optional, service-group-readable statistics hints, not
identity authentication. Preserve private configuration and filter contents, and
follow the recipe guide for ownership, jail, migration and reboot behavior.
For the supplemental package, an existing YAML configuration without a named
web user and bcrypt password hash is refused before startup; repair it offline
without discarding the saved configuration. The pinned base feed is unchanged.
Do not copy live YAML, leases, logs, tokens, addresses or client identifiers
into public Git. Rate limits and IPv4/IPv6 subnet grouping are operator
settings; a per-address IPv4 limit and shared /64 IPv6 bucket are different.
Validate them against the actual LAN rather than changing network prefixes.

DNS enforcement is a separate opt-in operation, not a DNS server. The helper
manages existing named UCI firewall rules only; it does not provision new
rules. It redirects conventional LAN DNS and rejects external standard
encrypted DNS port 853 when the operator has provisioned the appropriate
rules. DoH/VPN bypass and strict Private DNS failures remain possible.
Use `dns-enforcement status` and `dns-enforcement check` for diagnostics.
Emergency `dns-enforcement off` does not require a working resolver. If
reload fails, inspect actual UCI/loaded rules and retry; disabling must not
automatically re-enable enforcement. Manual LuCI fallback: disable all three
named rules and apply firewall changes. Do not change router upstream DNS
or flush global connection tracking. Before firmware upgrades, disable
enforcement if the resolver might be absent. Reinstall and validate the
matching signed resolver before enabling it again. Follow the helper guide
for scoped transactions and concurrent-writer limitations.

For an explicitly authorized installation or recovery, copy the reviewed
helper to `/usr/sbin/dns-enforcement` with executable permissions and keep
its operator guide on the router. Preserve both files and the native firewall
configuration in the upgrade backup. The existing helper recognizes these
named UCI sections (not anonymous rules with similar display names):

| Section ID | UCI type | Name | Required settings |
| --- | --- | --- | --- |
| dns_enforce_v4 | redirect | DNS enforcement IPv4 | src=lan, family=ipv4, proto=tcp udp, src_dport=53, dest_ip=actual local IPv4 resolver, dest_port=53, target=DNAT, reflection=0 |
| dns_enforce_v6 | redirect | DNS enforcement IPv6 | src=lan, family=ipv6, proto=tcp udp, src_dport=53, dest_ip=actual local IPv6 resolver, dest_port=53, target=DNAT, reflection=0 |
| dns_enforce_853 | rule | DNS enforcement encrypted | src=lan, dest=wan, family=any, proto=tcp udp, dest_port=853, target=REJECT |

Provision all three disabled initially; the helper deliberately does not
create rules or accept additional match options. Use the actual local
resolver addresses (not example addresses or a loopback destination).
Check that the LAN and WAN zone names match this contract before using the
helper. Never overwrite unrelated UCI sections. Save/apply and verify with
the normal firewall tools, then use the helper's on command only after
both resolver addresses are healthy. The Port Forwards and Traffic Rules
pages in LuCI expose the underlying rules for manual recovery. For existing
installations, compare and preserve the current configuration rather than
recreating it blindly. Keep a wired recovery path; no router action is
implied by this source documentation.

CAKE autorate: first verify ordinary fixed-rate SQM, actual WAN/IFB mapping
and offload interaction. Use one controller, opt in explicitly, and preserve
the primary config and UCI activation flag. Stop the controller before manual
SQM restarts; verify fixed-rate shaping after stopping. Restore the known-good
package/config if migration fails. Reflector loss, reboot, WAN reconnect,
variable-rate adaptation and shaping performance need actual hardware tests.

For a connection switching between nominal 30 and 100 Mbit/s plans, a
starting example is 10/25/95 Mbit/s down and 10/25/90 Mbit/s up
(minimum/base/maximum). A mixed-family reflector pool with four active
reflectors at 400 ms per reflector keeps aggregate probing near ten
probes/s; verify reachability and rotation on the actual link. These
are optional example values, not automatic defaults, and they do not
guarantee plan-change tracking. Select overhead, MPU, latency thresholds
and rates from measured link behavior. Do not change WAN or LAN prefixes
to configure autorate.

Vantage: preserve existing theme/dashboard settings, confirm intended
dependencies, test the dashboard and traffic view. Do not add unrelated
tiles or an upstream repository. Remove old third-party feed references only
in a separately authorized migration after the replacement is verified.

## Private state and cleanup

Keep authorized installable outputs and recovery artifacts in private state, for example under `~/.local/state/jidu6111/supplements/<build-id>/<name>/<version>/` (or the configured XDG state root). This is an operator convention, not an automatic builder destination. Keep separate
private evidence for test-key outputs, recipe provenance and deployed package
identities. Retain matching SDK archives, immutable firmware/recovery assets,
shared downloads and required build roots. Store private signing keys in
protected private storage; verify references and existing trust before any
separately authorized relocation.

Never blanket-clean ignored files or worktrees. Check ancestry and patch
equivalence, dirty/untracked/ignored contents, nested repositories, active
owners/locks, exact source and artifact references. Archive unique history and
verify restoration before proposing removal. The canonical checkout may
contain ignored keys or build data; a clean Git status does not make deletion
safe. Keep unresolved recovery exceptions. Actual cleanup, signing, protected
merges, publication and live migration require their applicable approvals.

## Verification boundaries

Run the repository test suite and patch catalog checks. Supplemental source
changes retain conservative full CI classification. Validate exact native
SDK compilation and combined dependency closure, including all base package
versions, before trusted signing. Requalify affected inputs when the builder, recipe or SDK changes. Verify the current builder provenance separately; unchanged payload evidence may be reused only with documented applicability to the exact inputs. Historical receipts retain their original source and digests; do not relabel them as current qualification.
Green CI and test-key qualification do not prove runtime acceptance, flash safety, byte reproducibility or recovery
identity. Record authorized hardware results separately for the exact tested
versions, including reboot/upgrade, DNS recovery and both address families.
