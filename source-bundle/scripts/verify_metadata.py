"""Reject a config that still pulls the retired proxy stack.

Checked before compilation: the seed must select PassWall with Xray only, no retired
component may be reintroduced from outside the pinned feeds, and the real package
metadata must contain exactly one luci-app-passwall that comes from the luci feed and
depends on xray-core.
"""
import sys
from pathlib import Path

FORBIDDEN_CONFIG = (
    'CONFIG_PACKAGE_luci-app-openclash=y',
    'CONFIG_PACKAGE_rax-mihomo=y',
    'CONFIG_PACKAGE_luci-theme-argon=y',
    'CONFIG_PACKAGE_ruby=y',
    'CONFIG_PACKAGE_ruby-yaml=y',
    'CONFIG_RUBY_ENABLE_YJIT=y',
)

REQUIRED_CONFIG = (
    'CONFIG_PACKAGE_luci-app-passwall=y',
    'CONFIG_PACKAGE_luci-app-passwall_INCLUDE_Xray=y',
    'CONFIG_PACKAGE_luci-theme-openwrt=y',
    'CONFIG_PACKAGE_dnsmasq-full=y',
)

FORBIDDEN_PACKAGES = (
    'luci-app-openclash',
    'rax-mihomo',
    'luci-theme-argon',
    'ruby',
)


def parse_packageinfo(text):
    """Parse OpenWrt packageinfo into [{name, source, depends}]."""
    entries = []
    source = ''
    current = None
    for line in text.splitlines():
        if line.startswith('Source-Makefile:'):
            if current:
                entries.append(current)
                current = None
            source = line.partition(':')[2].strip()
        elif line.startswith('Package:'):
            if current:
                entries.append(current)
            current = {'name': line.partition(':')[2].strip(),
                       'source': source,
                       'depends': ''}
        elif current and line.startswith('Depends:'):
            current['depends'] = line.partition(':')[2].strip()
    if current:
        entries.append(current)
    return entries


def validate_passwall_catalog(text):
    """Exactly one luci-app-passwall, from the luci feed, depending on xray-core."""
    entries = parse_packageinfo(text)
    # The pinned feeds legitimately carry ruby, luci-app-openclash and luci-theme-argon
    # as ordinary upstream packages, so being listed in the catalog is not a failure;
    # only a second copy carried outside the pinned feeds is. Whether the retired stack
    # is actually selected is rejected by validate_config.
    for entry in entries:
        if entry['name'] in FORBIDDEN_PACKAGES and '/feeds/' not in '/' + entry['source']:
            raise ValueError('retired package reintroduced outside the pinned feeds: '
                             + entry['name'] + ' from ' + entry['source'])
    found = [e for e in entries if e['name'] == 'luci-app-passwall']
    if len(found) != 1:
        raise ValueError(
            'luci-app-passwall must have exactly one provider, found %d' % len(found))
    entry = found[0]
    if '/feeds/luci/' not in '/' + entry['source']:
        raise ValueError('luci-app-passwall must come from the luci feed, got ' + entry['source'])
    if 'xray-core' not in entry['depends']:
        raise ValueError('luci-app-passwall must depend on xray-core')
    for dependency in ('chinadns-ng', 'dns2socks', 'ipt2socks', 'microsocks', 'tcping'):
        if dependency not in entry['depends']:
            raise ValueError('luci-app-passwall lost dependency: ' + dependency)
    print('PassWall catalog is unique, feed-sourced and depends on Xray')


def validate_config(text):
    selected = {line.strip() for line in text.splitlines()}
    bad = [line for line in FORBIDDEN_CONFIG if line in selected]
    if bad:
        raise ValueError('retired packages still selected: ' + ', '.join(bad))
    missing = [line for line in REQUIRED_CONFIG if line not in selected]
    if missing:
        raise ValueError('required config missing: ' + ', '.join(missing))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit('usage: verify_metadata.py CONFIG_FULL PACKAGEINFO')
    validate_config(Path(sys.argv[1]).read_text())
    validate_passwall_catalog(Path(sys.argv[2]).read_text(encoding='utf-8', errors='replace'))
