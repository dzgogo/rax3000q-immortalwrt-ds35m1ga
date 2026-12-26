# RAX3000QY ImmortalWrt — PassWall branch

Official ImmortalWrt 25.12.2 (Linux 6.12.103) for the CMCC RAX3000QY / IPQ5018 /
DS35M1GA board, with **PassWall + Xray** instead of OpenClash + Mihomo.

- Board port (DS35M1GA QPIC 0x84 fix, dual-CPU QCA8337 topology, DSA, ART/BDF,
  ath11k smallbuffers, TZPARAM MACs) is inherited unchanged from the validated
  `rax-official-25.12.2-argon-openclash` branch.
- Proxy stack: `luci-app-passwall` 26.9.1 + `xray-core` (VLESS / VMess / Trojan / SS) +
  `v2ray-geoip` and `v2ray-geosite`. Both databases are kept on purpose so that Xray-native
  `geoip:cn` / `geosite:` templates cannot fail at runtime (cost: ~25MB raw, compressed in
  the slot). Sing-box, shadowsocks-rust, haproxy, hysteria, naiveproxy, shadow-tls, brook,
  v2ray/xray plugins and simple-obfs are explicitly deselected.
- Theme: stock `luci-theme-openwrt` (media served from `/luci-static/openwrt.org`).
  Argon and both OpenClash dashboards are gone. `luci-theme-material` is not in the pinned
  luci feed, so it is not used.
- `dnsmasq-full` with nftset, nft tproxy/nat/socket kmods, `kmod-tun`, `kmod-inet-diag`.
- PassWall is **disabled by default** and keeps runtime state in `/tmp`, so normal use
  does not write to the ~3MiB overlay.

## Why not OpenClash

Measured on the flashed OpenClash image: the 48MiB slot leaves `rootfs_data` about
25 LEBs (~3.1MiB) while OpenClash writes config, rules and logs into `/etc/openclash`;
Mihomo (57,475,198 bytes unpacked) plus Ruby plus two dashboards exhausted 256MiB RAM.
Starting it locked the device up hard enough to need a power cycle. Removing the stack
returns most of that slot and most of that memory headroom.

## Build inputs

The reviewed inputs live in **`source-bundle/`** as a plain directory. This branch used to
ship the same files as `source-bundle.zip`; the directory form was adopted so that every
change shows up as a reviewable diff instead of an opaque "binary file changed", and so a
single stray byte (BOM, line ending, archive ordering) cannot silently change the identity
of the whole input set.

`input.sha256` lists the SHA-256 of every file under `source-bundle/`. The workflow runs
`sha256sum --strict -c input.sha256` and then rejects any file that is present in the tree
but missing from the manifest, so a partially staged edit cannot reach the build.

Provenance no longer rests on one archive hash: the commit that carries `source-bundle/`
**is** the identity of the input set (`GITHUB_SHA` is printed at verification time). The
hard pins stay where they belong — `source.lock.json` (base commit, kernel, per-file
`originals`/`payloads` hashes, post-quilt driver hash) and `feeds.conf.lock` (four feed
revisions, with their SHA-256 checked by `build.sh`). Each run also writes
`reviewed-build-source.tar.gz` and `SHA256SUMS` into the artifact, so every successful
build carries its own reproducible snapshot.

`source-bundle/` holds the overlay, `build.sh`, `config.seed`, `feeds.conf.lock`,
`source.lock.json` (empty `apps.lock.json`: this branch downloads no prebuilt cores), the
verification scripts and the tests. The workflow verifies the tree, runs the unit tests
plus `bash -n` and `shellcheck`, then calls `build.sh`. Builds use `JOBS=4` (runner has
4 vCPU) and the verbose `build.log` is xz-compressed after the run so the artifact stays
downloadable.

Regenerating the manifest after an edit (from the repository root):

```bash
find source-bundle -type f -not -path '*/__pycache__/*' -print0 | sort -z | xargs -0 sha256sum > input.sha256
```

Or on Windows, where `sha256sum` is absent:

```powershell
python work\make_manifest.py <repo-root>
```

Caveat on the overlay: `geoip.dat` (22.7MB raw) plus `dlc.dat` (2.3MB) sit compressed in the
48MiB slot, so `rootfs_data` here is smaller than a geoip-less build would allow. If a run
ever trips the 25-LEB floor in `verify_images.py`, dropping `INCLUDE_V2ray_Geodata` is the
first lever — at the cost of `geoip:cn` templates.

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
