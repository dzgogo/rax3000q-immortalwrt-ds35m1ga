import gzip
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import struct
import zlib
import os
import shutil
import subprocess

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from prepare_apps import verify_digest, safe_extract, validate_core
from verify_images import capacity_budget, decode_factory_mac, ubi_volumes, CapacityError


class ImageTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix' and shutil.which('mksquashfs') and shutil.which('unsquashfs'),
                         'requires Linux SquashFS tools')
    def test_unprivileged_rom_inspection_excludes_device_nodes(self):
        import verify_images
        if os.geteuid() == 0:
            self.skipTest('regression requires an unprivileged user')
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp); tree=tmp/'tree';tree.mkdir()
            (tree/'payload').write_bytes(b'firmware inspection payload')
            image=tmp/'root.squashfs'
            subprocess.run(['mksquashfs',str(tree),str(image),'-noappend','-no-progress',
                            '-processors','1','-p','dev d 0755 0 0',
                            '-p','dev/console c 0600 0 0 5 1'],check=True,capture_output=True)
            # Reproduce run8: a valid image returns 2 solely for /dev/console.
            plain=subprocess.run(['unsquashfs','-no-progress','-d',str(tmp/'plain'),str(image)],
                                 capture_output=True,text=True)
            self.assertEqual(plain.returncode,2,plain.stderr)
            verify_images.extract_rom(image,tmp/'rom')
            self.assertEqual((tmp/'rom/payload').read_bytes(),b'firmware inspection payload')
            self.assertFalse((tmp/'rom/dev').exists())

    def test_squashfs_padding_differs_without_changing_filesystem(self):
        import verify_images
        root=bytearray(113);root[:4]=b'hsqs';struct.pack_into('<Q',root,40,len(root))
        a=bytes(root)+bytes(15);b=bytes(root)+b'\xff'*15
        self.assertTrue(verify_images.same_rootfs_payload(a,b))

    def test_squashfs_difference_inside_payload_or_nonpadding_is_rejected(self):
        import verify_images
        root=bytearray(113);root[:4]=b'hsqs';struct.pack_into('<Q',root,40,len(root))
        a=bytes(root)+bytes(15);bad=bytearray(a);bad[100]=1
        self.assertFalse(verify_images.same_rootfs_payload(a,bytes(bad)))
        bad=bytearray(a);bad[-1]=2
        self.assertFalse(verify_images.same_rootfs_payload(a,bytes(bad)))
        bad=bytearray(a);struct.pack_into('<Q',bad,40,len(a)+1)
        self.assertFalse(verify_images.same_rootfs_payload(a,bytes(bad)))

    def test_capacity_failure_has_reviewable_actual_budget(self):
        with self.assertRaises(CapacityError) as caught:
            capacity_budget(44,300)
        self.assertEqual(caught.exception.budget['data_lebs'],16)

    def factory(self, wrong_name=False):
        blocks=[]
        def crc(data):
            return struct.pack('>I',zlib.crc32(data)^0xffffffff)
        for copy in range(2):
            block=bytearray(b'\xff'*131072)
            ec=bytearray(64);ec[:4]=b'UBI#';struct.pack_into('>II',ec,16,2048,4096)
            ec[60:64]=crc(ec[:60]);block[:64]=ec
            vid=bytearray(64);vid[:4]=b'UBI!';struct.pack_into('>II',vid,8,0x7fffefff,copy)
            vid[60:64]=crc(vid[:60]);block[2048:2112]=vid
            block[4096:4096+128*172]=bytes(128*172)
            for i,(name,count) in enumerate([('kernel',44),('rootfs',93),('rootfs_data',9)]):
                if wrong_name and i==1:
                    name='wrong'
                record=bytearray(172);struct.pack_into('>III',record,0,count,1,0)
                record[12]=1;struct.pack_into('>H',record,14,len(name));record[16:16+len(name)]=name.encode()
                record[144]=int(i==2);record[168:172]=crc(record[:168])
                block[4096+i*172:4096+(i+1)*172]=record
            blocks.append(block)
        return b''.join(blocks)

    def test_real_ubi_layout_headers_ids_and_checksums(self):
        self.assertEqual([v['name'] for v in ubi_volumes(self.factory())],['kernel','rootfs','rootfs_data'])
        with self.assertRaisesRegex(ValueError,'IDs'):
            ubi_volumes(self.factory(wrong_name=True))
        data=bytearray(self.factory());data[16]^=1
        with self.assertRaisesRegex(ValueError,'checksum'):
            ubi_volumes(bytes(data))

    def test_capacity_boundary_and_bad_block_budget(self):
        # 384 physical blocks - 4 UBI internal - 20 bad-block reserve = 360.
        try:
            budget=capacity_budget(44,291)
        except CapacityError as error:
            self.fail(f'user-authorized 3MiB raw data boundary was rejected: {error}')
        self.assertEqual(budget['data_lebs'],25)
        with self.assertRaisesRegex(ValueError, '25'):
            capacity_budget(44, 292)
        with self.assertRaises(ValueError):
            capacity_budget(0, 100)
        with self.assertRaises(ValueError):
            capacity_budget(44, 291, bad_blocks=1)

    def test_factory_ascii_and_compact_records_match_and_are_unique(self):
        result = decode_factory_mac(b'02:10:20:30:40:50', b'021020304050')
        self.assertEqual(result, ['02:10:20:30:40:50', '02:10:20:30:40:51',
                                  '02:10:20:30:40:52', '02:10:20:30:40:53'])
        for a,b in [(b'00:00:00:00:00:00',b'000000000000'),
                    (b'ff:ff:ff:ff:ff:ff',b'ffffffffffff'),
                    (b'01:00:00:00:00:01',b'010000000001'),
                    (b'02:00:00:00:00:01',b'020000000002'),
                    (b'02:ff:ff:ff:ff:ff',b'02ffffffffff')]:
            with self.assertRaises(ValueError):
                decode_factory_mac(a,b)

    def test_tampered_archive_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'input';p.write_bytes(b'tampered')
            with self.assertRaises(ValueError):
                verify_digest(p, hashlib.sha256(b'original').hexdigest())

    def test_unsafe_tar_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'bad.tar'
            with tarfile.open(p,'w') as t:
                info=tarfile.TarInfo('../../escape');info.size=1
                t.addfile(info,io.BytesIO(b'x'))
            with self.assertRaises(ValueError):
                safe_extract(p,Path(tmp)/'out')

    def test_wrong_core_arch_is_rejected(self):
        data=bytearray(80);data[:6]=b'\x7fELF\x02\x01';data[18:20]=(62).to_bytes(2,'little')
        with self.assertRaises(ValueError):
            validate_core(bytes(data))

if __name__ == '__main__':
    unittest.main()
