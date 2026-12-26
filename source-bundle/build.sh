#!/usr/bin/env bash
# Linux-only firmware builder; never connects to or writes a router.
set -Eeuo pipefail

if [[ "${1:-}" == '--help' ]]; then
    printf '%s\n' 'Usage: bash build.sh [SOURCE_DIRECTORY] [OUTPUT_DIRECTORY]' \
        'Requires Linux, build dependencies, Internet access and sufficient disk space.' \
        'JOBS defaults to 2. No flashing or Release publication is performed.'
    exit 0
fi
if [[ "$(uname -s)" != 'Linux' ]]; then
    printf '%s\n' 'ERROR: Linux is required for a full OpenWrt build.' >&2
    exit 1
fi
BUNDLE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE="${1:-$BUNDLE/build/immortalwrt}"
OUTPUT="${2:-$BUNDLE/artifacts}"
JOBS="${JOBS:-2}"
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || { printf '%s\n' 'ERROR: JOBS must be positive.' >&2; exit 1; }
readarray -t SETTINGS < <(python3 - "$BUNDLE/source.lock.json" "$SOURCE" "$OUTPUT" "$BUNDLE" <<'PY'
import json, pathlib, sys
lock = json.loads(pathlib.Path(sys.argv[1]).read_text())
source, output, bundle = map(lambda x: pathlib.Path(x).resolve(), sys.argv[2:])
if source == bundle or bundle.is_relative_to(source) or output == source or output.is_relative_to(source):
    raise SystemExit('ERROR: source/output directories overlap unsafely')
for value in (lock['source']['repository'], lock['source']['commit'], str(source), str(output)):
    print(value)
PY
)
[[ "${#SETTINGS[@]}" -eq 4 ]] || { printf '%s\n' 'ERROR: invalid build settings.' >&2; exit 1; }
UPSTREAM="${SETTINGS[0]}"
COMMIT="${SETTINGS[1]}"
SOURCE="${SETTINGS[2]}"
OUTPUT="${SETTINGS[3]}"
if [[ -d "$OUTPUT" ]] && [[ -n "$(find "$OUTPUT" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
    printf '%s\n' 'ERROR: choose an empty output directory to avoid stale firmware artifacts.' >&2
    exit 1
fi
mkdir -p -- "$OUTPUT"
exec > >(tee "$OUTPUT/build.log") 2>&1
build_failed() {
    local exit_code="$?"
    [[ ! -f "$SOURCE/.config" ]] || cp "$SOURCE/.config" "$OUTPUT/config.failed"
    # Preserve generated candidates for diagnosis only; never label them verified.
    local target_dir="$SOURCE/bin/targets/qualcommax/ipq50xx"
    shopt -s nullglob
    local candidates=("$target_dir/"*.ubi "$target_dir/"*.bin "$target_dir/"*.itb "$target_dir/"*.manifest)
    if (( ${#candidates[@]} )); then
        mkdir -p "$OUTPUT/UNVERIFIED-CANDIDATES"
        cp -- "${candidates[@]}" "$OUTPUT/UNVERIFIED-CANDIDATES/"
        printf '%s\n' 'UNVERIFIED: build/acceptance failed. DO NOT FLASH.' > "$OUTPUT/UNVERIFIED-CANDIDATES/DO-NOT-FLASH.txt"
    fi
    printf 'BUILD FAILED (exit %s); see build.log\n' "$exit_code" >&2
    exit "$exit_code"
}
trap build_failed ERR

if [[ ! -d "$SOURCE/.git" ]]; then
    if [[ -d "$SOURCE" ]] && [[ -n "$(find "$SOURCE" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
        printf '%s\n' 'ERROR: source directory exists and is not an empty Git checkout.' >&2
        exit 1
    fi
    mkdir -p -- "$SOURCE"
    git -C "$SOURCE" init
    git -C "$SOURCE" remote add origin "$UPSTREAM"
    git -C "$SOURCE" -c core.autocrlf=false fetch --depth=1 origin "$COMMIT"
    git -C "$SOURCE" -c core.autocrlf=false checkout --detach FETCH_HEAD
fi
[[ "$(git -C "$SOURCE" rev-parse HEAD)" == "$COMMIT" ]] || { printf '%s\n' 'ERROR: source commit mismatch.' >&2; exit 1; }
git -C "$SOURCE" diff --quiet
git -C "$SOURCE" diff --cached --quiet
python3 "$BUNDLE/scripts/apply_port.py" "$SOURCE"

python3 - "$BUNDLE" <<'PY'
import hashlib, json, pathlib, sys
bundle = pathlib.Path(sys.argv[1])
lock = json.loads((bundle / 'source.lock.json').read_text())
if hashlib.sha256((bundle / 'feeds.conf.lock').read_bytes()).hexdigest() != lock['feeds_sha256']:
    raise SystemExit('ERROR: feeds lock checksum mismatch')
PY
cp -- "$BUNDLE/feeds.conf.lock" "$SOURCE/feeds.conf"
cd -- "$SOURCE"
./scripts/feeds update -a
# Verify that the feed manager actually checked out each locked revision.
while read -r kind name location; do
    [[ "$kind" == 'src-git' && "$location" == *'^'* ]] || { printf '%s\n' 'ERROR: unpinned feed.' >&2; exit 1; }
    revision="${location##*^}"
    [[ "$(git -C "feeds/$name" rev-parse HEAD)" == "$revision" ]] || { printf 'ERROR: feed mismatch: %s\n' "$name" >&2; exit 1; }
done < feeds.conf
./scripts/feeds install -a
python3 "$BUNDLE/scripts/prepare_apps.py" "$SOURCE" "$OUTPUT/inputs"
cp -- "$BUNDLE/config.seed" .config
make defconfig
grep -qx 'CONFIG_TARGET_qualcommax_ipq50xx_DEVICE_cmcc_rax3000q=y' .config
grep -qx 'CONFIG_TARGET_ROOTFS_INITRAMFS=y' .config
if grep -Eq '^CONFIG_VERSION_(CODE_)?FILENAMES=y$' .config; then
    printf '%s\n' 'ERROR: unexpected version prefix in firmware filenames.' >&2
    exit 1
fi
for package in luci-app-passwall xray-core v2ray-geoip v2ray-geosite luci-theme-openwrt kmod-ath11k-smallbuffers dnsmasq-full kmod-tun kmod-nft-tproxy; do
    grep -qx "CONFIG_PACKAGE_${package}=y" .config || { printf 'ERROR: missing config: %s\n' "$package" >&2; exit 1; }
done
if grep -qx 'CONFIG_PACKAGE_kmod-ath11k=y' .config; then
    printf '%s\n' 'ERROR: regular ath11k selected instead of smallbuffers.' >&2
    exit 1
fi
# The OpenClash stack is retired on this branch: 256MiB RAM and a 48MiB slot
# cannot host Mihomo plus its Ruby wrapper. Fail loudly if it creeps back in.
if grep -Eq '^CONFIG_PACKAGE_(luci-app-openclash|rax-mihomo|ruby|luci-theme-argon)=y$' .config; then
    printf '%s\n' 'ERROR: retired OpenClash package selected on the PassWall branch.' >&2
    exit 1
fi
cp .config "$OUTPUT/config.full"
python3 "$BUNDLE/scripts/verify_metadata.py" .config tmp/.packageinfo
cp tmp/.packageinfo "$OUTPUT/package-metadata.txt"
# Downloads are network-bound; keep the archive fetch wide even when JOBS is small.
make -j8 download
make -j1 target/linux/prepare V=s

# Confirm the real prepared kernel has the exact reviewed driver after quilt.
python3 - "$BUNDLE/source.lock.json" "$SOURCE/build_dir" <<'PY'
import hashlib, json, pathlib, sys
lock = json.loads(pathlib.Path(sys.argv[1]).read_text())
files = list(pathlib.Path(sys.argv[2]).glob('target-*/linux-qualcommax_ipq50xx/linux-6.12.103/drivers/mtd/nand/spi/dosilicon.c'))
if len(files) != 1:
    raise SystemExit('ERROR: expected exactly one prepared Linux 6.12.103 driver')
if hashlib.sha256(files[0].read_bytes()).hexdigest() != lock['prepared_driver_sha256']:
    raise SystemExit('ERROR: prepared kernel driver differs from reviewed port')
print('Prepared kernel driver matches reviewed DS35M1GA port')
PY
make -j"$JOBS" V=s

TARGET='bin/targets/qualcommax/ipq50xx'
STEM='immortalwrt-qualcommax-ipq50xx-cmcc_rax3000q'
for suffix in initramfs-uImage.itb squashfs-factory.ubi squashfs-sysupgrade.bin; do
    [[ -s "$TARGET/$STEM-$suffix" ]] || { printf 'ERROR: missing image: %s\n' "$suffix" >&2; exit 1; }
done
# Retain all requested assets. The user accepted the 25-LEB raw-data minimum;
# a capacity failure remains a hard stop and never deletes a dashboard.
python3 "$BUNDLE/scripts/verify_images.py" "$TARGET" "$OUTPUT" "$SOURCE"
cp -a -- "$TARGET" "$OUTPUT/target"
tar -czf "$OUTPUT/packages.tar.gz" -C bin packages
cp -- "$BUNDLE/source.lock.json" "$BUNDLE/apps.lock.json" "$BUNDLE/config.seed" "$BUNDLE/feeds.conf.lock" "$BUNDLE/README.md" "$OUTPUT/"
cp -- .config "$OUTPUT/config.full"
git diff --binary > "$OUTPUT/official-source-changes.patch"
tar -czf "$OUTPUT/reviewed-build-source.tar.gz" -C "$BUNDLE" scripts overlay tests build.sh config.seed feeds.conf.lock source.lock.json apps.lock.json README.md LICENSE .gitattributes
(
    cd -- "$OUTPUT"
    find target -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
    sha256sum packages.tar.gz source.lock.json apps.lock.json config.seed feeds.conf.lock config.full \
        image-verification.json board.dtb fit-listing.txt official-source-changes.patch reviewed-build-source.tar.gz README.md >> SHA256SUMS
    sha256sum -c SHA256SUMS
)
printf '%s\n' 'OFFLINE VERIFIED. New firmware has NOT been booted/flashed on hardware.' | tee "$OUTPUT/BUILD-STATUS.txt"
