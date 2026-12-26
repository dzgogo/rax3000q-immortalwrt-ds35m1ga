from pathlib import Path
import os
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'scripts'))
from verify_metadata import (parse_packageinfo, validate_config,  # noqa: E402
                             validate_passwall_catalog)
from prepare_apps import (pin_default_theme, remove_retired_feed_packages,  # noqa: E402
                          assert_locked_packages)

GOOD = '''Source-Makefile: package/feeds/luci/luci-app-passwall/Makefile
Package: luci-app-passwall
Version: 26.9.1-r1
Depends: libc +chinadns-ng +dns2socks +ipt2socks +microsocks +tcping +PACKAGE_luci-app-passwall_INCLUDE_Xray:xray-core
@@
Package: luci-i18n-passwall-zh-cn
Version: git-26.9.1
Depends: luci-app-passwall
@@
'''

WITH_OPENCLASH = GOOD + '''Source-Makefile: package/rax-local/luci-app-openclash/Makefile
Package: luci-app-openclash
Version: 0.48.002
Depends: libc ruby
@@
'''

NO_XRAY = GOOD.replace(':xray-core', ':v2ray-core')

LOCAL_PASSWALL = GOOD.replace('package/feeds/luci/luci-app-passwall/Makefile',
                              'package/rax-local/luci-app-passwall/Makefile')

SEED = '\n'.join([
    'CONFIG_PACKAGE_luci-app-passwall=y',
    'CONFIG_PACKAGE_luci-app-passwall_INCLUDE_Xray=y',
    'CONFIG_PACKAGE_luci-theme-openwrt=y',
    'CONFIG_PACKAGE_dnsmasq-full=y',
])


class MetadataTests(unittest.TestCase):
    def test_passwall_catalog_is_accepted(self):
        validate_passwall_catalog(GOOD)

    def test_config_seed_is_accepted(self):
        validate_config(SEED)

    def test_retired_package_in_catalog_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_passwall_catalog(WITH_OPENCLASH)

    def test_passwall_without_xray_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_passwall_catalog(NO_XRAY)

    def test_passwall_from_local_overlay_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_passwall_catalog(LOCAL_PASSWALL)

    def test_missing_passwall_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_passwall_catalog('')

    def test_retired_package_in_seed_is_rejected(self):
        for line in ('CONFIG_PACKAGE_luci-app-openclash=y',
                     'CONFIG_PACKAGE_rax-mihomo=y',
                     'CONFIG_PACKAGE_luci-theme-argon=y',
                     'CONFIG_PACKAGE_ruby=y'):
            with self.assertRaises(ValueError):
                validate_config(SEED + '\n' + line)

    def test_incomplete_seed_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_config(SEED.replace('CONFIG_PACKAGE_dnsmasq-full=y', ''))

    def test_parse_packageinfo_reads_source_and_depends(self):
        entries = {e['name']: e for e in parse_packageinfo(GOOD)}
        self.assertIn('feeds/luci/', entries['luci-app-passwall']['source'])
        self.assertIn('xray-core', entries['luci-app-passwall']['depends'])

    def test_theme_defaults_set_openwrt_media_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            pin_default_theme(Path(tmp))
            text = (Path(tmp) / 'files/etc/uci-defaults/99-rax-theme').read_text()
            self.assertIn("mediaurlbase='/luci-static/openwrt.org'", text)
            self.assertIn("luci.themes.OpenWrt='/luci-static/openwrt.org'", text)
            self.assertIn('commit luci', text)

    def test_missing_feed_packages_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'package/feeds/luci/luci-app-passwall').mkdir(parents=True)
            with self.assertRaises(ValueError) as ctx:
                assert_locked_packages(tmp)
            self.assertIn('xray-core', str(ctx.exception))

    def test_cleanup_refuses_real_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'package/feeds/luci/luci-app-openclash'
            p.mkdir(parents=True)
            (p / 'keep').write_text('keep')
            with self.assertRaises(ValueError):
                remove_retired_feed_packages(tmp)
            self.assertTrue((p / 'keep').is_file())

    @unittest.skipIf(os.name == 'nt', 'real POSIX feed symlinks are verified on Linux CI')
    def test_cleanup_removes_retired_feed_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            target = source / 'feed-source'
            target.mkdir()
            for name in ('luci-app-openclash', 'luci-theme-argon', 'luci-app-argon-config'):
                link = source / 'package/feeds/luci' / name
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target, target_is_directory=True)
            removed = remove_retired_feed_packages(source)
            self.assertEqual(sorted(removed),
                             ['luci-app-argon-config', 'luci-app-openclash', 'luci-theme-argon'])
            self.assertFalse(list((source / 'package/feeds/luci').iterdir()))
            self.assertTrue(target.is_dir())


if __name__ == '__main__':
    unittest.main()
