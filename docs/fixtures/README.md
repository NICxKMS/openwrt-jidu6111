# Observability parser samples

Captured by read-only commands on the existing JIDU6111 6.18.60 reference router (not the revised candidate). The pinned 6.18.65 driver/utility source was separately inspected. These are representative parser inputs, not performance benchmarks or promised counter values. Station addresses are replaced with locally administered placeholders, and only selected nonidentifying station fields are retained. Trailing alignment spaces are removed. No SSIDs, IP addresses or credentials are included.

- ppe.txt and edma.txt concatenate separately read files with explicit delimiter headers; those headers are not emitted by the driver.
- ethtool-wan.txt preserves duplicate names and ordering (first EDMA, then MAC).
- cake-wan.txt and cake-wan.json are separate read-only snapshots, not exactly simultaneous.
- softnet_stat.txt, iw-survey.txt and iw-station.txt show real optional fields; a frequency-only survey record must not be interpreted as zero utilization.

- system-accounting.txt shows CPU cgroup accounting with empty subtree controls, conntrack header/rows, frequency residency, thermal zones and missing PSI on the old reference firmware. Bracketed unavailable markers were added for clarity; they are not kernel output.

The monitoring agent should also test absent, reset, wrapped, truncated, malformed and permission-denied inputs, rather than relying on this one reference capture.
