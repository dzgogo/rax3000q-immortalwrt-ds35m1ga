import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import subprocess

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'scripts'))
from apply_port import install


class PortTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # Small pristine input fixture; its content hashes are part of the lock.
        for src in (BASE / 'tests/upstream').rglob('*'):
            if src.is_file():
                dst = self.root / src.relative_to(BASE / 'tests/upstream')
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)

    def test_installs_full_port_and_is_idempotent(self):
        install(self.root)
        before = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in self.root.rglob('*') if p.is_file()}
        install(self.root)
        after = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before, after)
        dts = next(self.root.rglob('ipq5018-rax3000q.dts')).read_text()
        self.assertIn('reg = <0x5d3830 0x11>', dts)
        self.assertNotIn('mac_addr_dp', dts)
        self.assertNotIn('mac_addr_wifi', dts)
        for index in range(4):
            self.assertIn(f'<&qy_mac_base {index}>', dts)
        self.assertIn('root=/dev/ubiblock0_1', dts)
        self.assertEqual(dts.count('ath11k-fw-memory-mode = <1>'), 2)
        board = next(self.root.rglob('02_network')).read_text()
        for port in ('lan1', 'lan2', 'lan3'):
            self.assertIn(f'ucidef_set_network_device_conduit "{port}" "eth1"', board)
        self.assertIn('ucidef_set_network_device_conduit "wan" "eth0"', board)
        upgrade = next(self.root.rglob('platform.sh')).read_text().split('cmcc,rax3000q)')[1].split(';;')[0]
        self.assertIn('CI_UBIPART="rootfs"', upgrade)
        self.assertIn('nand_do_upgrade "$1"', upgrade)
        self.assertNotIn('fw_setenv', upgrade)
        self.assertNotIn('ubiformat', upgrade)

    def test_drift_fails_before_any_mutation(self):
        lock = json.loads((BASE / 'source.lock.json').read_text())
        path = self.root / next(iter(lock['originals']))
        path.write_bytes(path.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, 'source mismatch'):
            install(self.root)
        self.assertFalse(list(self.root.rglob('ipq5018-rax3000q.dts')))

    def test_driver_is_only_e5_21_and_uses_qpic_program_load(self):
        install(self.root)
        patch = next(self.root.rglob('2500-rax-ds35m1ga-qpic.patch')).read_text()
        self.assertEqual(patch.count('SPINAND_INFO("'), 1)
        self.assertIn('SPINAND_INFO("DS35M1GA"', patch)
        self.assertIn('METHOD_OPCODE_DUMMY, 0x21)', patch)
        self.assertIn('SPINAND_MFR_DOSILICON 0xE5', patch)
        self.assertIn('NAND_ECCREQ(4, 512)', patch)
        self.assertEqual(patch.count('SPINAND_PROG_LOAD(false, 0, NULL, 0)'), 2)
        self.assertNotIn('spi-nor', patch)
        self.assertNotIn('SPINAND_PROG_LOAD_X4', patch)

    def test_smallbuffers_reaches_compiler_not_only_package_config(self):
        install(self.root)
        makefile = (self.root/'package/kernel/mac80211/Makefile').read_text()
        block = makefile.split('ifeq ($(BUILD_VARIANT),smallbuffers)')[1].split('endif')[0]
        self.assertIn('-DCONFIG_ATH11K_SMALLBUFFERS', block)

    def test_nand_makefile_hunk_applies_after_official_backports(self):
        makefile=self.root/'drivers/mtd/nand/spi/Makefile'
        makefile.parent.mkdir(parents=True)
        makefile.write_bytes((BASE/'tests/kernel-spinand-Makefile.pre-port').read_bytes())
        patch=(BASE/'overlay/target/linux/qualcommax/patches-6.12/2500-rax-ds35m1ga-qpic.patch').read_text()
        segment=patch[patch.index('--- a/drivers/mtd/nand/spi/Makefile'):patch.index('--- a/drivers/mtd/nand/spi/core.c')]
        patcher=shutil.which('patch') or 'C:/Program Files/Git/usr/bin/patch.exe'
        result=subprocess.run([patcher,'--binary','-p1','--fuzz=0','--batch'],input=segment.encode(),cwd=self.root,capture_output=True)
        self.assertEqual(result.returncode,0,result.stdout.decode())
        self.assertIn('heyangtek.o',makefile.read_text())
        self.assertIn('dosilicon.o',makefile.read_text())

    def test_factory_helper_accepts_canonicalized_compact_record(self):
        bash = shutil.which('bash') or 'C:/Program Files/Git/bin/bash.exe'
        helper = BASE / 'overlay/target/linux/qualcommax/ipq50xx/base-files/lib/functions/rax-qy.sh'
        # Official mtd_get_mac_text canonicalizes BOTH 12 and 17-byte records.
        script = '''mtd_get_mac_text() { echo '02:10:20:30:40:50'; }
logger() { :; }
macaddr_add() { echo '02:10:20:30:40:52'; }
. "$1"
rax_qy_mac 2
'''
        result = subprocess.run([bash, '-c', script, 'test', helper.as_posix()], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '02:10:20:30:40:52')

    def test_real_factory_helper_rejects_invalid_inconsistent_and_carry(self):
        bash = shutil.which('bash') or 'C:/Program Files/Git/bin/bash.exe'
        helper = BASE / 'overlay/target/linux/qualcommax/ipq50xx/base-files/lib/functions/rax-qy.sh'
        for base,compact in [('00:00:00:00:00:00','00:00:00:00:00:00'),
                             ('ff:ff:ff:ff:ff:ff','ff:ff:ff:ff:ff:ff'),
                             ('01:00:00:00:00:01','01:00:00:00:00:01'),
                             ('02:00:00:00:00:01','02:00:00:00:00:02'),
                             ('02:10:20:ff:ff:ff','02:10:20:ff:ff:ff')]:
            script = '''mtd_get_mac_text() { if [ "$3" = 17 ]; then echo "$2BASE"; else echo "$2COMPACT"; fi; }
logger() { echo diagnostic >&2; }
macaddr_add() { echo should-not-be-called; }
. "$1"
rax_qy_mac 2
'''.replace('"$2BASE"', "'"+base+"'").replace('"$2COMPACT"', "'"+compact+"'")
            result=subprocess.run([bash,'-c',script,'test',helper.as_posix()],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0,(base,result.stdout))
            self.assertEqual(result.stdout,'')
            self.assertIn('diagnostic',result.stderr)

if __name__ == '__main__':
    unittest.main()
