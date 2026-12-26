# RAX3000-QY official ImmortalWrt build with PassWall

Base: official ImmortalWrt 25.12.2 (4fc16f2985a358bd43bb522e43f05395fcbd6ed5), Linux 6.12.103.
This is a custom port, not an official prebuilt image. Supported hardware is the verified
CMCC RAX3000-QY QC.ZD.01 / IPQ5018 / DS35M1GA e5:21 / 256MiB RAM / 128MiB NAND layout.

Same board port as `rax-official-25.12.2-argon-openclash`: DS35M1GA NAND with QPIC 0x84
program load and 4-bit ECC, original QCA8337 dual CPU topology, explicit DSA conduits,
ART calibration offsets, BDFs and the smallbuffer ath11k port are unchanged. Only the
user-space proxy stack differs.

## Why this branch replaces the OpenClash one

Hardware measurements on the flashed OpenClash image:

- The firmware slot is 48MiB. After kernel and rootfs, the UBI `rootfs_data` volume held
  about 25 LEBs (≈3.1MiB). OpenClash writes configuration, rule caches and logs into
  `/etc/openclash`, that is, into that 3MiB. Filling it stalls the process on I/O.
- Mihomo ARM64 is 57,475,198 bytes unpacked, on top of a Ruby interpreter plus both the
  metacubexd and zashboard assets. On 256MiB of RAM, starting OpenClash exhausted memory
  and the whole system locked up hard enough to require a power cycle.

Neither limit is a configuration mistake, so this branch removes the stack instead of
tuning it.

## Included

- **PassWall 26.9.1** from the pinned luci feed, default off until configured.
- **Xray core** only, which covers VLESS, VMess, Trojan and Shadowsocks, plus
  `v2ray-geoip` and `v2ray-geosite` (geoip.dat 22.7MB + dlc.dat 2.3MB raw) so that both
  PassWall's `chnroute`/`gfwlist` ACL modes and Xray-native `geoip:cn` / `geosite:`
  routing templates work without a runtime error. `sing-box`, `shadowsocks-rust`, `haproxy`,
  `simple-obfs`, `v2ray-plugin`, `xray-plugin`, `hysteria`, `naiveproxy`, `shadow-tls`
  and `tuic` are explicitly deselected so the slot keeps slack.
- **luci-theme-openwrt**, the stock light theme; Argon and `luci-theme-argon` are retired.
  `luci-theme-material` is not part of the pinned luci feed, so it is not offered here.
- `dnsmasq-full` with nftset, `kmod-tun`, `kmod-inet-diag`, `kmod-nft-tproxy`,
  `kmod-nft-nat`, `kmod-nft-socket`, `bash`, `curl`, `ca-bundle`, `ip-full`, `unzip`.
- `kmod-ath11k-smallbuffers` (never plain `kmod-ath11k`), `ath11k-firmware-ipq5018-qcn6122`,
  `ipq-wifi-cmcc_rax3000q` from the device definition.
- Stable native NVMEM MACs from read-only TZPARAM 0x5d3830, unchanged from the validated
  OpenClash branch: WAN eth0 base+0, LAN eth1 base+1, 2.4GHz base+2, 5GHz base+3.
- PassWall keeps its runtime state in `/tmp`, so normal proxying does not write to the
  small overlay. Enabling large rule downloads still costs flash; keep them small.

`apps.lock.json` is intentionally empty: this branch downloads no hash-locked upstream
archives. PassWall, Xray and every dependency resolve from the two feed revisions already
recorded in `feeds.conf.lock`, so the feed pin check in `build.sh` remains the source of
truth.

## Build / acceptance

`bash build.sh /empty/source /empty/output` on Linux with OpenWrt build dependencies.
Inputs and feeds are locked, not resolved from latest at build time. Full build logs are retained
and compressed to `build.log.xz` after the run so artifacts stay small.
Manual Actions only; no Release publication, deployment or router connection.

`scripts/prepare_apps.py` asserts that the locked feeds really provide `luci-app-passwall`,
`xray-core` and the helper packages, removes retired feed symlinks if present, and pins
`luci.main.mediaurlbase` to the stock theme. `scripts/verify_metadata.py` then refuses a
config or package catalog that still selects OpenClash, Mihomo, Argon or Ruby, and requires
exactly one feed-sourced `luci-app-passwall` depending on `xray-core`.

Actual factory UBI and sysupgrade contents must pass `scripts/verify_images.py`.
Budget: 48MiB / 128KiB = 384 physical blocks; 4 UBI internal + 20 bad reserve;
actual kernel/rootfs allocations must leave >=25 LEBs (>=3MiB raw data volume).
Removing Mihomo and OpenClash returns a large part of the slot, so the data volume here is
comfortably larger than the OpenClash branch; the 25-LEB floor is unchanged as a safety net.
Do not consider a build successful unless `BUILD-STATUS.txt` says `OFFLINE VERIFIED`.

## First boot on hardware

`initramfs-uImage.itb` is a RAM test image and does not persist after reboot. Flash the
sysupgrade image only onto an existing compatible ImmortalWrt NAND installation.

Because the proxy stack is the thing being changed, verify in this order after flashing:

1. `free -m` and `df -h /overlay` with PassWall installed but disabled — record the baseline.
2. Enable PassWall with no subscription, then check that RSS stays well under the
   baseline headroom.
3. Import one node and confirm `dmesg` shows no OOM kill before adding rule sets.

## Upgrade boundary

This project NEVER flashes. Factory UBI is not an OEM web-upgrade image. Sysupgrade is for
the existing compatible ImmortalWrt NAND installation; the board handler targets the
currently mapped rootfs slot without changing BOOTCONFIG, ART, TZPARAM or the alternate
48MiB slot.

Configuration-preserving upgrade keeps the current WAN 192.168.0.253 and management rules;
reset defaults are the standard LAN 192.168.1.1, WAN DHCP with default firewall
restrictions. Do not assume WAN management is allowed after a factory reset.

No proxy subscription, node, account or password is supplied. Import your own configuration.
New firmware still requires real hardware RAM boot, network/Wi-Fi and persistence testing;
offline image verification does not prove bootability, stable runtime MACs or proxy throughput.

## Source / attribution

Official base and feeds remain intact except the reviewed overlay. Board DTS, smallbuffers
patch and BDF files originate from ByteArray0/immortalwrt-device-expand
25b90764ae9bf7cf43cb57229b98bf2211795b84; original DTS GPL-2.0-or-later OR MIT.
Dosilicon NAND driver Copyright 2020 Rockchip Electronics Co., Ltd, GPL-2.0;
QPIC cache-operation selection adapted from mark304188/openwrt-rax3000q.
PassWall: https://github.com/Openwrt-Passwall/openwrt-passwall (GPL-3.0), built from the
pinned ImmortalWrt luci and packages feeds rather than a moving branch.

Reproducible source inputs and SHA256 are in `source.lock.json`, `apps.lock.json` and
`feeds.conf.lock`; matching binary packages, full config and source overlay ship with
accepted artifacts.
