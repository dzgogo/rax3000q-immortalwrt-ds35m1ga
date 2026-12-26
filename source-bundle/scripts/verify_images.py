"""Offline actual-image acceptance. No router access or flashing."""
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import zlib

PEB = 131072
LEB = 126976
# User explicitly accepted a ~3MiB raw data volume and retaining every component
# on 2026-10-31. This supersedes the original 67-LEB / 8MiB design target.
MIN_DATA_LEBS = 25


class CapacityError(ValueError):
    def __init__(self,budget):
        self.budget=budget
        super().__init__(f"rootfs_data only {budget['data_lebs']} LEBs; need at least {MIN_DATA_LEBS}")


def capacity_budget(kernel_lebs, rootfs_lebs, bad_blocks=0):
    if min(kernel_lebs, rootfs_lebs) < 1 or bad_blocks < 0:
        raise ValueError('invalid volume geometry')
    # 2 layout blocks + 1 wear leveling + 1 atomic change; 20 BB reserve.
    data = 384 - 4 - 20 - bad_blocks - kernel_lebs - rootfs_lebs
    budget = {'partition_bytes': 48 * 1024 * 1024, 'physical_blocks': 384,
            'peb_bytes': PEB, 'leb_bytes': LEB, 'ubi_internal_pebs': 4,
            'bad_block_reserve_pebs': 20, 'additional_bad_blocks': bad_blocks,
            'kernel_lebs': kernel_lebs, 'rootfs_lebs': rootfs_lebs,
            'data_lebs': data, 'data_volume_bytes': data * LEB,
            'minimum_data_lebs': MIN_DATA_LEBS,
            'note': 'UBIFS usable bytes are smaller; actual bad blocks reduce capacity'}
    if data < MIN_DATA_LEBS:
        raise CapacityError(budget)
    return budget


def decode_factory_mac(ascii_record, compact_record):
    text = ascii_record.decode('ascii').lower()
    if not re.fullmatch(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', text):
        raise ValueError('invalid ASCII MAC')
    if text.replace(':', '') != compact_record.decode('ascii').lower():
        raise ValueError('inconsistent factory records')
    raw = bytes.fromhex(text.replace(':', ''))
    if raw == bytes(6) or raw[0] & 1:
        raise ValueError('invalid factory unicast MAC')
    if int.from_bytes(raw[3:], 'big') + 3 > 0xffffff:
        raise ValueError('MAC indices cross NIC range')
    base = int.from_bytes(raw, 'big')
    result = []
    for i in range(4):
        mac = (base + i).to_bytes(6, 'big')
        if mac[0] & 1:
            raise ValueError('MAC index crosses unicast range')
        result.append(':'.join(f'{v:02x}' for v in mac))
    if len(set(result)) != 4:
        raise ValueError('duplicate derived addresses')
    return result


def ubi_volumes(data):
    if len(data) % PEB or len(data) > 48 * 1024 * 1024:
        raise ValueError('factory image exceeds geometry')
    tables = []
    for offset in range(0, len(data), PEB):
        block = data[offset:offset+PEB]
        if block[:4] != b'UBI#':
            raise ValueError('missing UBI EC header')
        if (zlib.crc32(block[:60]) ^ 0xffffffff) != struct.unpack_from('>I', block, 60)[0]:
            raise ValueError('UBI EC header checksum mismatch')
        vid, start = struct.unpack_from('>II', block, 16)
        if vid != 2048 or start != 4096:
            raise ValueError('unexpected VID/data offsets')
        if block[vid:vid+4] != b'UBI!':
            raise ValueError('missing UBI VID header')
        if (zlib.crc32(block[vid:vid+60]) ^ 0xffffffff) != struct.unpack_from('>I',block,vid+60)[0]:
            raise ValueError('UBI VID header checksum mismatch')
        volume = struct.unpack_from('>I', block, vid+8)[0]
        if volume != 0x7fffefff:
            continue
        records = []
        for i in range(128):
            record = block[start+i*172:start+(i+1)*172]
            reserved = struct.unpack_from('>I', record)[0]
            if not reserved:
                continue
            if (zlib.crc32(record[:168]) ^ 0xffffffff) != struct.unpack_from('>I', record,168)[0]:
                raise ValueError('UBI volume record checksum mismatch')
            n = struct.unpack_from('>H', record, 14)[0]
            name = record[16:16+n].decode('ascii')
            records.append({'id': i, 'name': name, 'reserved_lebs': reserved,
                            'type': record[12], 'flags': record[144]})
        tables.append(records)
    if len(tables) != 2 or tables[0] != tables[1]:
        raise ValueError('UBI redundant volume tables missing or inconsistent')
    if [(r['id'],r['name']) for r in tables[0]] != [(0,'kernel'),(1,'rootfs'),(2,'rootfs_data')]:
        raise ValueError('incorrect UBI IDs or names')
    if not tables[0][2]['flags'] & 1:
        raise ValueError('rootfs_data must autoresize')
    return tables[0]


def ubi_payload(data, volume_id, size):
    blocks = {}
    for offset in range(0,len(data),PEB):
        block=data[offset:offset+PEB]
        vid,start=struct.unpack_from('>II',block,16)
        vol,lnum=struct.unpack_from('>II',block,vid+8)
        if vol==volume_id:
            if lnum in blocks:
                raise ValueError('duplicate UBI logical block')
            blocks[lnum]=block[start:]
    count=math.ceil(size/LEB)
    if sorted(blocks)!=list(range(count)):
        raise ValueError('incomplete UBI payload')
    return b''.join(blocks[i] for i in range(count))[:size]


def same_rootfs_payload(first, second):
    """Compare SquashFS bytes; accept only zero/erased alignment padding."""
    if min(len(first), len(second)) < 96 or first[:4] != b'hsqs' or second[:4] != b'hsqs':
        return False
    used = struct.unpack_from('<Q', first, 40)[0]
    if used != struct.unpack_from('<Q', second, 40)[0] or not 96 <= used <= min(len(first),len(second)):
        return False
    return (first[:used] == second[:used] and
            all(byte in (0,255) for byte in first[used:]) and
            all(byte in (0,255) for byte in second[used:]))


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def extract_rom(image, destination):
    # Inspection needs ordinary files, not /dev nodes. Keep every other
    # extraction error fatal; do not ignore unsquashfs exit code 2 globally.
    subprocess.run(['unsquashfs','-no-progress','-excludes','-d',str(destination),
                    str(image),'dev'],check=True)


def verify(target, output, source):
    target, output, source = map(Path, (target, output, source))
    stem = 'immortalwrt-qualcommax-ipq50xx-cmcc_rax3000q-'
    images = {name: target / (stem+suffix) for name,suffix in
              [('initramfs','initramfs-uImage.itb'),('factory','squashfs-factory.ubi'),
               ('sysupgrade','squashfs-sysupgrade.bin')]}
    for p in images.values():
        if not p.is_file() or not p.stat().st_size:
            raise ValueError('missing firmware: ' + str(p))
    volumes = ubi_volumes(images['factory'].read_bytes())
    budget = capacity_budget(volumes[0]['reserved_lebs'], volumes[1]['reserved_lebs'])
    manifest = next(target.glob('*.manifest')).read_text()
    for name, version in [('luci-app-passwall','26.9.1'),('kernel','6.12.103')]:
        if not re.search(r'^'+re.escape(name)+r' - '+re.escape(version), manifest, re.M):
            raise ValueError('package missing/wrong version: '+name)
    for name in ['luci-theme-openwrt','xray-core','v2ray-geoip','v2ray-geosite','chinadns-ng','kmod-ath11k-smallbuffers',
                 'ath11k-firmware-ipq5018-qcn6122','ipq-wifi-cmcc_rax3000q','kmod-nft-tproxy',
                 'kmod-nft-nat','kmod-tun','dnsmasq-full','luci-compat']:
        if not re.search(r'^'+re.escape(name)+r' - ', manifest, re.M):
            raise ValueError('required package missing: '+name)
    # The OpenClash stack must not reappear: 256MiB RAM and a 48MiB slot cannot host it.
    for name in ['luci-app-openclash','luci-theme-argon','rax-mihomo','ruby']:
        if re.search(r'^'+re.escape(name)+r' - ', manifest, re.M):
            raise ValueError('retired package in image: '+name)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        with tarfile.open(images['sysupgrade']) as tar:
            members = {Path(m.name).name:m for m in tar.getmembers() if m.isfile()}
            if not {'kernel','root','CONTROL'} <= members.keys():
                raise ValueError('sysupgrade tar is incomplete')
            control = tar.extractfile(members['CONTROL']).read().decode()
            if 'cmcc_rax3000q' not in control and 'cmcc,rax3000q' not in control:
                raise ValueError('wrong sysupgrade board')
            for name in ('kernel','root'):
                (tmp/name).write_bytes(tar.extractfile(members[name]).read())
        for name,vol in [('kernel',volumes[0]),('root',volumes[1])]:
            if math.ceil((tmp/name).stat().st_size/LEB) != vol['reserved_lebs']:
                raise ValueError('factory/sysupgrade volume allocation differs')
            factory_payload = ubi_payload(images['factory'].read_bytes(),vol['id'],(tmp/name).stat().st_size)
            upgrade_payload = (tmp/name).read_bytes()
            matches = (same_rootfs_payload(factory_payload,upgrade_payload) if name == 'root'
                       else factory_payload == upgrade_payload)
            if not matches:
                raise ValueError('factory/sysupgrade payload mismatch')
        if run('fdtget',str(tmp/'kernel'),'/configurations','default') != 'config@mp02.1':
            raise ValueError('incorrect FIT configuration')
        listing = run('dumpimage','-l',str(tmp/'kernel'))
        (output/'fit-listing.txt').write_text(listing+'\n')
        matches = re.findall(r'Image (\d+) \(([^)]+)\)', listing)
        fdt_index = next(i for i,n in matches if n.startswith('fdt'))
        subprocess.run(['dumpimage','-T','flat_dt','-p',fdt_index,'-o',str(tmp/'board.dtb'),str(tmp/'kernel')],check=True)
        if run('fdtget',str(tmp/'board.dtb'),'/','model') != 'CMCC RAX3000Q':
            raise ValueError('wrong compiled board DTB')
        # Check actual DTB MAC cells, not just source strings.
        expected = b'root=/dev/ubiblock0_1'
        if expected not in (tmp/'board.dtb').read_bytes():
            raise ValueError('wrong root volume in DTB')
        if b'\x00\x5d\x38\x30\x00\x00\x00\x11' not in (tmp/'board.dtb').read_bytes():
            raise ValueError('factory ASCII NVMEM cell absent from DTB')
        decompiled = run('dtc','-q','-I','dtb','-O','dts',str(tmp/'board.dtb'))
        cell = re.search(r'macaddr@5d3830\s*\{([^}]+)\}',decompiled)
        if not cell or '"mac-base"' not in cell[1]:
            raise ValueError('compiled MAC cell layout mismatch')
        phandle = re.search(r'phandle\s*=\s*<(0x[0-9a-f]+)>',cell[1])
        if not phandle:
            raise ValueError('compiled MAC cell has no phandle')
        phandle = int(phandle[1],16)
        refs = [list(map(lambda v:int(v,0),c.split())) for c in
                re.findall(r'nvmem-cells\s*=\s*<([^>]+)>',decompiled)]
        if sorted(r for r in refs if r[0]==phandle) != [[phandle,i] for i in range(4)]:
            raise ValueError('compiled Ethernet/Wi-Fi MAC indices mismatch')
        shutil_copy = __import__('shutil').copyfile
        shutil_copy(tmp/'board.dtb', output/'board.dtb')
        extract_rom(tmp/'root',tmp/'rom')
        rom=tmp/'rom'
        if not (rom/'usr/share/passwall').is_dir():
            raise ValueError('PassWall assets missing')
        # PassWall 26.9.1 ships a classic Lua controller (luasrc/controller/passwall.lua,
        # ~43 kB) and registers its menu from there; the package has no
        # usr/share/luci/menu.d/*.json at all, so accept either provider.
        controller=rom/'usr/lib/lua/luci/controller/passwall.lua'
        menujson=rom/'usr/share/luci/menu.d/luci-app-passwall.json'
        lua_menu=controller.is_file() and controller.stat().st_size>4096
        if not lua_menu and not menujson.is_file():
            raise ValueError('PassWall LuCI menu missing (no Lua controller, no menu.d JSON)')
        if lua_menu and 'passwall' not in controller.read_text(errors='replace'):
            raise ValueError('PassWall Lua controller does not reference passwall')
        if lua_menu and not (rom/'usr/lib/lua/luci/view/passwall').is_dir():
            raise ValueError('PassWall LuCI views missing')
        # The image ships no /etc/config/passwall; it is materialised on first boot
        # from usr/share/passwall/0_default_config, which must say enabled '0'.
        template=rom/'usr/share/passwall/0_default_config'
        if not template.is_file():
            raise ValueError('PassWall default config template missing from image')
        conf=rom/'etc/config/passwall'
        conftext=conf.read_text() if conf.is_file() else template.read_text()
        # PassWall ships disabled; an explicit enable in the image would be unsafe.
        if re.search(r"option enable[d]? ['\"]1['\"]",conftext):
            raise ValueError('PassWall must not be enabled by default')
        theme_file=rom/'etc/uci-defaults/99-rax-theme'
        if not theme_file.is_file():
            raise ValueError('theme default missing')
        theme=re.search(r"/luci-static/([A-Za-z0-9._-]+)",theme_file.read_text())
        if not theme:
            raise ValueError('theme default names no mediaurlbase')
        # luci-theme-openwrt serves its media from htdocs/luci-static/openwrt.org,
        # so "openwrt" alone would leave the UI without CSS/JS on the device.
        if theme.group(1)!='openwrt.org':
            raise ValueError('expected stock openwrt theme, got '+theme.group(1))
        if not (rom/'etc/init.d/rax-mac-audit').is_file():
            raise ValueError('factory MAC runtime audit missing')
        if not (rom/'www/luci-static'/theme.group(1)).is_dir():
            raise ValueError('theme assets missing: '+theme.group(1))
        if not (rom/'www/luci-static'/theme.group(1)/'cascade.css').is_file() \
           and not list((rom/'www/luci-static'/theme.group(1)).glob('*.css')):
            raise ValueError('theme assets contain no css: '+theme.group(1))
        for path in ['lib/firmware/ath11k/IPQ5018/hw1.0/board-2.bin',
                     'lib/firmware/ath11k/QCN6122/hw1.0/board-2.bin']:
            if not (rom/path).is_file():
                raise ValueError('Wi-Fi board data missing')
        report={'status':'offline-verified-not-hardware-tested','volumes':volumes,'capacity':budget,
                'proxy':{'stack':'passwall-xray','theme':theme.group(1),
                         'menu_provider':'lua-controller' if lua_menu else 'menu.d',
                         'core_bytes':sum(p.stat().st_size for p in (rom/'usr/sbin').glob('xray*')),
                         'passwall_payload_bytes':sum(p.stat().st_size for p in (rom/'usr/share/passwall').rglob('*') if p.is_file())},
                'images':{k:{'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for k,p in images.items()}}
        (output/'image-verification.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report,indent=2))


if __name__ == '__main__':
    if len(sys.argv)!=4:
        raise SystemExit('usage: verify_images.py TARGET_DIRECTORY OUTPUT_DIRECTORY SOURCE_DIRECTORY')
    try:
        verify(*sys.argv[1:])
    except CapacityError as error:
        output=Path(sys.argv[2])
        (output/'capacity-rejected.json').write_text(json.dumps(
            {'status':'capacity-rejected-not-verified','budget':error.budget},indent=2)+'\n')
        print(str(error),file=sys.stderr)
        raise SystemExit(3)
