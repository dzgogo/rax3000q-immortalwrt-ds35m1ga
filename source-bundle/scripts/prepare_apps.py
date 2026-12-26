"""Assert the locked feeds provide the PassWall stack, then pin the light theme.

This branch ships no prebuilt upstream downloads: PassWall, Xray and every
dependency come from the already-pinned feeds, so apps.lock.json is empty and
nothing is fetched outside the feed revisions recorded in feeds.conf.lock.
"""
import hashlib
import sys
import tarfile
from pathlib import Path, PurePosixPath

# luci-theme-openwrt installs its media under htdocs/luci-static/openwrt.org,
# so the mediaurlbase must name that directory, not "openwrt".
THEME = 'openwrt.org'

# Packages that must exist as feed packages before .config is generated.
REQUIRED_FEED_PACKAGES = (
    'luci-app-passwall',
    'xray-core',
    'v2ray-geodata',
    'chinadns-ng',
    'dns2socks',
    'ipt2socks',
    'microsocks',
    'tcping',
)

# Proxy stack retired with the OpenClash branch; it must not reappear.
RETIRED_FEED_PACKAGES = (
    'luci-app-openclash',
    'luci-theme-argon',
    'luci-app-argon-config',
)


def verify_digest(path, expected):
    """Raise unless the file at path has the expected SHA-256."""
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
        raise ValueError('input checksum mismatch: ' + str(path))


def safe_extract(archive, destination):
    """Extract a tarball while refusing absolute, escaping or special members."""
    destination = Path(destination)
    with tarfile.open(archive) as tar:
        for item in tar.getmembers():
            p = PurePosixPath(item.name)
            if p.is_absolute() or '..' in p.parts or not (item.isfile() or item.isdir()):
                raise ValueError('unsafe archive member: ' + item.name)
        tar.extractall(destination, filter='data')


def validate_core(data):
    """Refuse a prebuilt core that is not an un-UPXed little-endian ELF64 AArch64."""
    if data[:6] != b'\x7fELF\x02\x01' or int.from_bytes(data[18:20], 'little') != 183:
        raise ValueError('core must be little-endian ELF64 AArch64')
    if b'UPX!' in data[:65536]:
        raise ValueError('UPX-packed core is not allowed')
    return data


def feed_packages(source):
    """Return {package name: feed name} for every installed feed package."""
    root = Path(source) / 'package' / 'feeds'
    if not root.is_dir():
        raise ValueError('feeds are not installed: ' + str(root))
    names = {}
    for feed in sorted(p for p in root.iterdir() if p.is_dir()):
        for pkg in sorted(p for p in feed.iterdir() if p.is_dir() or p.is_symlink()):
            names[pkg.name] = feed.name
    return names


def assert_locked_packages(source):
    names = feed_packages(source)
    missing = [n for n in REQUIRED_FEED_PACKAGES if n not in names]
    if missing:
        raise ValueError('locked feeds are missing: ' + ', '.join(missing))
    return names


def remove_retired_feed_packages(source):
    """Drop retired proxy packages if a feed still carries them as symlinks."""
    names = feed_packages(source)
    root = Path(source) / 'package' / 'feeds'
    removed = []
    for name in RETIRED_FEED_PACKAGES:
        if name not in names:
            continue
        link = root / names[name] / name
        if not link.is_symlink():
            raise ValueError('unexpected non-symlink feed package: ' + str(link))
        link.unlink()
        removed.append(name)
    return removed


def pin_default_theme(source, theme=THEME):
    """Write the uci-defaults that make LuCI open with the light stock theme."""
    defaults = Path(source) / 'files' / 'etc' / 'uci-defaults' / '99-rax-theme'
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text(
        '#!/bin/sh\n'
        '# Network, authentication and explicit MAC overrides remain user configuration.\n'
        "uci -q set luci.main.mediaurlbase='/luci-static/" + theme + "'\n"
        "uci -q set luci.themes.OpenWrt='/luci-static/" + theme + "'\n"
        'uci -q commit luci\n'
        'exit 0\n'
    )
    defaults.chmod(0o755)


def prepare(source, cache):
    """Validate the locked feeds, drop the retired stack and pin the theme.

    ``cache`` is accepted for interface compatibility with the previous
    OpenClash bundle, which downloaded hash-locked tarballs into it. This
    branch needs no downloads, so nothing is written there.
    """
    Path(cache).mkdir(parents=True, exist_ok=True)
    assert_locked_packages(source)
    removed = remove_retired_feed_packages(source)
    pin_default_theme(source)
    print('PassWall stack present in locked feeds'
          + (', retired: ' + ', '.join(removed) if removed else '')
          + '; default theme pinned to ' + THEME)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('usage: prepare_apps.py SOURCE_DIRECTORY DOWNLOAD_CACHE')
    prepare(*sys.argv[1:])
