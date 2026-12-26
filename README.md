# RAX3000QY ImmortalWrt — PassWall branch

Official ImmortalWrt 25.12.2 (Linux 6.12.103) for the CMCC RAX3000QY / IPQ5018 /
DS35M1GA board, with **PassWall + Xray** instead of OpenClash + Mihomo.

- Board port (DS35M1GA QPIC 0x84 fix, dual-CPU QCA8337 topology, DSA, ART/BDF,
  ath11k smallbuffers, TZPARAM MACs) is inherited unchanged from the validated
  `rax-official-25.12.2-argon-openclash` branch.
- Proxy stack: `luci-app-passwall` 26.9.1 + `xray-core` (VLESS / VMess / Trojan / SS) +
  `v2ray-geosite` only. The IP database (`v2ray-geoip`, 22.7MB raw) is deliberately left
  out: Xray parses it into RAM, while mainland bypass already works through PassWall's
  bundled `chnroute` text rules. Sing-box, shadowsocks-rust, haproxy, hysteria,
  naiveproxy, shadow-tls, brook, v2ray/xray plugins and simple-obfs are explicitly
  deselected.
- Theme: stock `luci-theme-openwrt`. Argon and both OpenClash dashboards are gone.
  `luci-theme-material` is not in the pinned luci feed, so it is not used.
- `dnsmasq-full` with nftset, nft tproxy/nat/socket kmods, `kmod-tun`, `kmod-inet-diag`.
- PassWall is **disabled by default** and keeps runtime state in `/tmp`, so normal use
  does not write to the ~3MiB overlay.

## Why not OpenClash

Measured on the flashed OpenClash image: the 48MiB slot leaves `rootfs_data` about
25 LEBs (~3.1MiB) while OpenClash writes config, rules and logs into `/etc/openclash`;
Mihomo (57,475,198 bytes unpacked) plus Ruby plus two dashboards exhausted 256MiB RAM.
Starting it locked the device up hard enough to need a power cycle. Removing the stack
returns most of that slot and most of that memory headroom.

## Bundle

`source-bundle.zip` — SHA-256 `9552f3b85cacacd39353c665fe8cba69e496f65dff642c65269b3ebd765c9a2d`

It contains the reviewed overlay, `build.sh`, `config.seed`, `feeds.conf.lock`,
`source.lock.json` (empty `apps.lock.json`: this branch downloads no prebuilt cores),
the verification scripts and the tests. The workflow verifies the hash, unpacks the
archive, runs the unit tests plus `bash -n` and `shellcheck`, then calls `build.sh`.
Builds use `JOBS=4` (runner has 4 vCPU) and the verbose `build.log` is xz-compressed
after the run so the artifact stays downloadable.

Caveat with dropping `geoip.dat`: PassWall's own ACL modes (`chnroute`, `gfwlist`,
`chnlist`) work unchanged, but Xray-native routing templates that reference `geoip:cn`
will fail until that package is re-added — switch `INCLUDE_V2ray_Geodata` back on if you
need them.

Only `workflow_dispatch` is enabled. Builds upload artifacts, never Releases, and no
workflow touches a router. A run is only a success when `BUILD-STATUS.txt` says
`OFFLINE VERIFIED` and the artifact holds initramfs, factory UBI and sysupgrade images
plus matching packages and checksums. Failed runs may still upload logs.

## First boot

`initramfs-uImage.itb` is a RAM test image. Sysupgrade only onto an existing compatible
ImmortalWrt NAND installation. After flashing, record `free -m` and `df -h /overlay`
with PassWall disabled, then enable it without a subscription, then add one node, and
watch `dmesg` for OOM kills before adding rule sets.

No subscription, node, account or password is supplied. Flashing, recovery and hardware
validation remain the operator's responsibility; offline verification does not prove
bootability, runtime MAC stability or proxy throughput.
