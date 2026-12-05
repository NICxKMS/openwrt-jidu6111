# Optional DNS enforcement recovery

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
