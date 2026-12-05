# SQM, CAKE and variable-rate connections

[All guides](README.md) · [Install software](user/packages.md)

Within the same managed build, both radio images use the same signed package feed and kernel ABI. SQM is optional; install luci-app-sqm from the matching feed to get sqm-scripts, tc-tiny, the IP utility, nftables, kmod-sched-cake and kmod-ifb. Native APK resolves the dependencies, including kmod-sched-core and any required classifier/action modules. The firmware does not enable SQM or set rates for the user.

## Set up fixed-rate SQM first

SQM (Smart Queue Management) reduces queueing delay when a connection is busy. CAKE is the queue discipline used for shaping. It deliberately limits throughput slightly to keep queues under control.

1. Measure download, upload and idle/loaded latency on a wired client with the existing configuration. Repeat at representative times; advertised plan speed is not a measurement.
2. Install `luci-app-sqm` from the matching feed using the [package guide](user/packages.md).
3. In LuCI, open **Network → SQM QoS**. Check the WAN device shown in **Network → Interfaces**; select the interface carrying the traffic (not an unrelated LAN bridge). Enable the SQM instance. Set ingress/download and egress/upload in kbit/s. For example, a measured sustainable 30/10 Mbit/s connection might start at 27,000/9,000 kbit/s (90%); this is an illustration, not a universal rate. Adjust according to measured latency and throughput. Select CAKE and a simple CAKE-compatible script such as `piece_of_cake.qos` if offered by the installed package. Choose link-layer overhead from the actual access technology rather than assuming a universal value.
4. Disable software and hardware flow offloading for the initial shaping test (not the PPE Ethernet driver). Apply the SQM settings and confirm that the intended WAN and ingress shaping interfaces carry traffic.
5. Compare throughput and loaded latency against the baseline using the same wired client and destinations. While a transfer runs, inspect `tc -s qdisc show` on the router: confirm CAKE on the intended egress and ingress shaping devices and increasing traffic counters. Compare idle and loaded latency for upload and download separately. If shaping does not help, check interface selection, rate limits and offload before changing other settings. To roll back, disable the SQM instance and restore your previous offload settings; verify normal connectivity.

Variable-rate access links may benefit from one autorate controller after fixed-rate SQM is working. Do not install a controller solely because it exists; use a verified matching supplemental feed and configure measured bounds.

## Lightweight traffic control

Pinned iproute2 7.3.0 includes q_cake.o unconditionally in tc/Makefile. tc/q_cake.c implements the option parser, full CAKE extended stats and JSON tin stats independent of the BPF/xtables build variants. The tc-tiny variant disables libbpf and xtables integration, not CAKE. The [reference capture](fixtures/cake-wan.txt) shows the tc-tiny statistics from Linux 6.18.60; verify the running image independently.

Only tc-tiny is selected in the default signed feed. tc-full and tc-bpf remain available via the matching SDK if a separate application requires their additional classifiers. Avoid redundant alternatives. The kernel capability contract requires CAKE, IFB, ingress qdisc and mirred redirect modules. CI checks package selection; artifact verification requires the signed feed to contain SQM, CAKE, IFB, tc-tiny, bash and fping without bundling them into rootfs or selecting competing tc variants. Artifact verification also runs the native APK solver offline against the signed index, pinning every base-image package to its exact version and requesting luci-app-sqm, tc-tiny, bash and fping together. This tests dependency closure and checks the concrete selected APK names and exact base versions, without installing any package or running target scripts.

## External autorate

The optional signed feed includes bash and fping (5.3 in the pinned packages source) to support the upstream [cake-autorate shell implementation](https://github.com/lynxthecat/cake-autorate/blob/master/INSTALLATION.md). They are not installed in the base image. Install only the packages required by the chosen controller. BusyBox utilities and jsonfilter supply the standard setup prerequisites; verify any additional dependencies against the exact selected controller version.

The maintained optional controller is the pinned shell CAKE autorate recipe, documented in the [supplement guide](supplements.md). No controller is installed or enabled by the firmware image. Use the matching SDK and signed supplemental feed; do not run upstream installers, introduce a permanent feed, or mix APK and IPK packages. Other controllers are not maintained here. Native SDK dependency qualification is separate from runtime approval. Stop the controller before manually restarting SQM or replacing its qdiscs, then verify fixed-rate shaping before restarting the controller.

Use exactly one controller per shaped direction. Configure ordinary SQM first, discover the actual WAN and IFB devices, then configure the selected controller's minimum/base/maximum bandwidth and reflectors for the link. No fixed rates are assumed.

## In-place change and observability

Linux 6.18.65 net/sched/sch_cake.c implements cake_change(), cake_config_change() and cake_reconfigure() on the existing qdisc. For ordinary root CAKE, an authorized controller can use `tc qdisc change dev IF root cake bandwidth RATE` to alter the configured rate without deleting and recreating the qdisc. Use the correct parent/handle for non-root configurations; cake_mq requires its own root handling (its child qdiscs reject direct reconfiguration). This is a source-level compatibility finding, not a performed rate change. Re-resolve the qdisc after SQM restart, interface recreation or hotplug; do not assume a stale IFB name. Record qdisc handle/lifetime and verify other options and counters remain intact during a hardware test. Never use repeated SQM restarts as the normal rate-control mechanism.

Monitor read-only with `tc -s qdisc show dev IF` or `tc -j -s qdisc show dev IF` after verifying the actual JSON field schema. Report configured bandwidth separately from capacity estimate and measured throughput. Pinned q_cake.c prints the JSON bandwidth, capacity_estimate and threshold_rate in bytes/s, unlike the human-readable bit/s formatting; the JSON delay fields have explicit _us suffixes. See the [text fixture](fixtures/cake-wan.txt) and [JSON fixture](fixtures/cake-wan.json). Tin delay fields are time estimates (text uses us/ms), byte/packet/drop/mark/ack-drop counters are cumulative within the qdisc lifetime (per-tin bytes are u64, per-tin packet/drop/mark/ack-drop fields u32); backlog, active flows and memory use are gauges. Tin names and count vary by diffserv mode. An autorate rate change need not reset counters, but qdisc recreation does. Do not interpret ingress redirect qdisc and CAKE counters as additive traffic.

## Offload

Firewall software flow offloading and Qualcomm PPE hardware flow offloading can bypass parts of the Linux forwarding/shaping path. Do not assume acceleration preserves both egress and ingress IFB shaping; do not infer an offload percentage from MAC, EDMA or qdisc counters. For the initial SQM/autorate benchmark, disable both firewall offload modes through the normal authorized router configuration and verify traffic traverses the expected CAKE instances in both directions. Do not disable the PPE Ethernet driver itself. Test offload separately if required. The firmware and monitor must not change firewall or SQM settings automatically.

## Runtime acceptance

On the freshly installed candidate, verify native APK can resolve luci-app-sqm from the matching feed, and install it only with maintainer approval. Confirm CAKE modules, IFB redirect and tc-tiny detailed text/JSON stats in both directions. In a controlled session, record qdisc handle/options/counters, change bandwidth using the chosen controller, and confirm continuity and expected throughput. Test fluctuating bandwidth, reflector outages, reconnects, SQM restart and controller stop. Compare latency and throughput with fixed-rate CAKE and autorate, separately from offloading. Source and solver checks are not runtime acceptance.
