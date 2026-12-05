# Optional DNS enforcement recovery

[User recovery](../../docs/user/recovery.md#dns-service-recovery) · [Supplements](../../docs/supplements.md)

## Provision and operate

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

## Transaction and failure behavior

The helper manages only three existing named firewall rules: dns_enforce_v4,
dns_enforce_v6 and dns_enforce_853. It never creates rules or starts a service.
Fresh systems remain unchanged; deploying the helper and provisioning rules
are explicit operator actions. It is not a firmware default.

Run status to inspect both UCI and loaded rules. Use off to disable existing
managed rules even when AdGuard Home is absent or unhealthy. Missing sections
are allowed in off; unexpected section identities are rejected. Use on only
after confirming that the existing LAN rule configuration is correct and both
configured resolver addresses are healthy. The helper validates the expected
rule semantics, local resolver routes, and loaded comment counts in the
expected fw4 chains against the generated ruleset. This is not a substitute
for an actual client connectivity test. Check validates current firewall
and DNS health. The helper does not change DHCP, network addresses, or router
upstream DNS.

Before applying a change, save or discard pending firewall edits. The helper
uses the BusyBox flock applet provided by the qualified firmware. The helper
serializes its own calls and stages only named enabled options in a private
UCI delta directory; it checks for competing edits before committing. It
cannot lock every external firewall writer, so avoid concurrent firewall
changes. On failed activation it attempts to restore only its changed options without
overwriting unrelated configuration. Emergency off never automatically re-enables
rules, even when validation or reload fails; it reports failure and requires
inspection of both saved and loaded rules before retrying.

Before a firmware upgrade, disable enforcement if the optional resolver may
not survive. If the helper is unavailable, disable the three named sections
in LuCI and apply the firewall configuration. Disabling enforcement does not
repair DHCP-advertised DNS during a resolver outage; restore the matching
signed resolver or use an available resolver temporarily. Re-enable only
after testing IPv4 and IPv6 DNS. No automatic deployment or activation.
