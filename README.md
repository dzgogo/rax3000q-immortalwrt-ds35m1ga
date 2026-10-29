# RAX3000Q / DS35M1GA ImmortalWrt research build

Private build workspace for the DS35M1GA-only QPIC cache-operation port.

- Base: ByteArray0/immortalwrt-device-expand commit `25b90764ae9bf7cf43cb57229b98bf2211795b84`, Linux 6.12.87.
- Port: DS35M1GA-specific cache operations adapted from mark304188/openwrt-rax3000q. Other chip bindings, ECC, DTS and partitions are preserved.
- `source-bundle.zip` contains the complete reviewed overlay, pinned source/feed revisions, kernel patch, tests, build wrapper, documentation and source attribution.
- Bundle SHA-256: `11174eba3ce566bfe7c0bd131a57360d11049f868465e9883ad2d65849c7a77c`.

The root Actions workflow verifies this hash, unpacks the archive, runs Linux checks, then calls the bundled build.sh. Merely uploading the ZIP without this extraction workflow would not build anything.

Only manual workflow_dispatch is enabled. Builds upload artifacts, not Releases. A successful build must contain initramfs, factory and sysupgrade images plus matching packages/configuration/checksums. Failed runs may upload logs, so an artifact alone is not proof of a successful build.

The archive's validation record describes its local preparation state; the current remote execution result is shown in Actions. Firmware compilation does not establish hardware boot/read/write correctness or a recovery path.

No workflow connects to a router or performs flashing. This is a community research build, not an official ImmortalWrt release.

See LICENSE and the archive's NOTICE.md for GPL-2.0-only licensing and upstream attribution.
