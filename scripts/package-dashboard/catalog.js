export const featured = {
  "luci-app-nicx-telemetry": {
    category: "monitoring", description: "Connect the router to your Nicx monitoring dashboard.",
    note: "Current firmware uses independent signed monitor releases. Use the monitor release guide for installation or updates; older firmware feeds may list only their immutable bundled version.",
  },
  "vnstat2": {
    category: "monitoring", description: "Track interface traffic totals over time.",
  },
  "luci-app-sqm": {
    category: "network", description: "Keep calls and games responsive while your connection is busy.",
    note: "After installation, choose CAKE and enter your measured upload and download speeds in LuCI. Hardware flow offloading bypasses SQM shaping and needs to be disabled.",
    path: "/cgi-bin/luci/admin/network/sqm", label: "Configure SQM",
  },
  "adguardhome": {
    category: "dns", description: "AdGuard Home DNS filtering daemon. Choose the optimized or experimental engine feed when launching the installer.",
    note: "The named engine is the feed candidate, not necessarily the installed engine. Preserve configuration and recovery artifacts before upgrading. Experimental filtering may change rule attribution. Switching engines restarts DNS. Keep the previous signed feed, a configuration backup and working DNS fallback.",
  },
  "luci-app-adguardhome": {
    category: "dns", description: "Filter ads and trackers across your network with AdGuard Home.",
    note: "Complete AdGuard Home setup after installation. Give it a separate DNS listening port if dnsmasq is also serving DNS. Keep dnsmasq responsible for DHCP.",
    path: "/cgi-bin/luci/admin/services/adguardhome", label: "Open AdGuard Home",
  },
  "luci-app-nlbwmon": {
    category: "monitoring", description: "See which devices use your bandwidth and how much they consume.",
    path: "/cgi-bin/luci/admin/services/nlbw", label: "View bandwidth usage",
  },
  "luci-app-statistics": {
    category: "monitoring", description: "Keep an eye on CPU, memory and network activity with system graphs.",
    path: "/cgi-bin/luci/admin/statistics", label: "Open system statistics",
  },
  "luci-proto-wireguard": {
    category: "network", description: "Add WireGuard tunnel configuration to your network settings.",
    note: "WireGuard needs a peer configuration and keys. This package adds tunnel support. Configure your own peer or a service that provides credentials.",
    path: "/cgi-bin/luci/admin/network/network", label: "Configure network interfaces",
  },
  "luci-app-https-dns-proxy": {
    category: "dns", description: "Send DNS queries to your chosen provider over HTTPS.",
    path: "/cgi-bin/luci/admin/services/https-dns-proxy", label: "Configure encrypted DNS",
  },
  "luci-app-adblock-fast": {
    category: "dns", description: "Lightweight DNS filtering for ads and trackers.",
    note: "Enable a blocklist under Allowed and Blocked Lists URLs, then save and start the service. The gawk, grep, sed and coreutils-sort packages speed up list processing. Choose a single DNS filtering service when setting up AdGuard Home or Adblock Fast.",
    path: "/cgi-bin/luci/admin/services/adblock-fast", label: "Configure Adblock Fast",
  },
  "zram-swap": {
    category: "system", description: "Use compressed RAM as swap space when memory pressure rises.",
    note: "zram exchanges some CPU time for additional usable memory under pressure. Check memory and swap usage after installation.",
  },
  "htop": {
    category: "monitoring", description: "Inspect running processes, CPU load and memory from the terminal.",
    note: "After installation, run htop in your router's SSH session.",
  },
};

export function category(name) {
  if (Object.hasOwn(featured, name)) return featured[name].category;
  if (/dns|adblock|adguard|unbound/.test(name)) return "dns";
  if (/collectd|rrd|nlbw|statistics|iperf|^htop/.test(name)) return "monitoring";
  if (/^kmod-|^lib/.test(name)) return "drivers";
  if (/vpn|wireguard|^ip-|^tc-|^sqm|^ppp|^firewall|^nft/.test(name)) return "network";
  if (/zram|disk|mount|usb|blkid|fdisk|block/.test(name)) return "system";
  return "other";
}
export function filterPackages(packages, {query, filter, group, sort, updates}) {
  const tokens = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  return packages.filter(p => {
    if (updates && !p.update_available) return false;
    if (!updates && filter === "recommended" && !Object.hasOwn(featured, p.name)) return false;
    if (!updates && filter === "installed" && !p.installed) return false;
    if (!updates && filter === "available" && (!p.available || p.installed)) return false;
    if (group !== "all" && category(p.name) !== group) return false;
    const text = [p.name, p.title, p.description, featured[p.name]?.description].join(" ").toLowerCase();
    return tokens.every(t => text.includes(t));
  }).sort((a,b) => {
    if (sort === "size") return (a.size ?? Infinity) - (b.size ?? Infinity) || a.name.localeCompare(b.name);
    if (sort === "recommended") return Number(Object.hasOwn(featured,b.name)) - Number(Object.hasOwn(featured,a.name)) || a.name.localeCompare(b.name);
    return a.name.localeCompare(b.name);
  });
}
export function actionFor(pkg) {
  if (!pkg || !pkg.available || pkg.name === "kernel") return null;
  if (!pkg.installed) return "install";
  if (pkg.engine_switch_available) return "switch";
  return pkg.update_available ? "update" : null;
}


// Classification is a presentation policy, not an APK dependency solver.
// Explicitly useful hardware drivers and CLI tools remain discoverable.
const directTools = new Set([
  "iperf3","ip-full","blkid","fdisk","dosfstools","nano","tcpdump-mini","ethtool","lsusb",
  "kmod-tun","kmod-fs-ntfs3","kmod-usb-net-asix-ax88179","kmod-usb-net-rtl8152",
  "kmod-usb-storage-extras","collectd-mod-ping","collectd-mod-thermal"
]);
export function dependencyName(expression) {
  if (typeof expression !== "string" || expression.startsWith("!")) return null;
  return expression.match(/^([A-Za-z0-9][A-Za-z0-9_.+-]*)(?=[<>=~@]|$)/)?.[1] || null;
}
export function packageRoles(packages) {
  const names = new Set(packages.map(p=>p.name)), reverse = new Map();
  for (const p of packages) {
    // Use both known versions, but do not resolve virtual provides or constraints.
    for (const expr of [...(p.depends||[]),...(p.installed_depends||[])]) {
      const name=dependencyName(expr);
      if(!name || name===p.name || !names.has(name))continue;
      if(!reverse.has(name))reverse.set(name,new Set());
      reverse.get(name).add(p.name);
    }
  }
  return new Map(packages.map(p=>{
    const referencedBy=[...(reverse.get(p.name)||[])].sort();
    const direct=Object.hasOwn(featured,p.name)||/^luci-(app|proto)-/.test(p.name)||directTools.has(p.name);
    const component=!direct&&(p.name==="kernel"||/^(lib|kmod-|luci-(lib|i18n|theme)-|rpcd-mod-|ucode-mod-|collectd-mod-)/.test(p.name)||referencedBy.length>0);
    return [p.name,{component,referencedBy}];
  }));
}
