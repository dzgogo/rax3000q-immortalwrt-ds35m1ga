"""Guarded, offline RAX3000-QY source port. Never accesses a device."""
import hashlib
import json
from pathlib import Path
import sys

BUNDLE = Path(__file__).resolve().parents[1]


def checked_path(root, relative):
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError('unsafe destination: ' + relative)
    return path


def install(root):
    root = Path(root).resolve(strict=True)
    lock = json.loads((BUNDLE / 'source.lock.json').read_text(encoding='utf-8'))
    writes = []
    # Inspect all inputs and destinations before changing anything.
    for name, digest in lock['payloads'].items():
        data = (BUNDLE / 'overlay' / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('payload mismatch: ' + name)
        dst = checked_path(root, name)
        current = hashlib.sha256(dst.read_bytes()).hexdigest() if dst.exists() else None
        if current == digest:
            continue
        original = lock['originals'].get(name)
        if current != original:
            raise ValueError('source mismatch: ' + name)
        writes.append((dst, data))
    for dst, data in writes:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        if '/etc/init.d/' in dst.as_posix():
            dst.chmod(0o755)
    print(f'RAX port validated: {len(writes)} files installed')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: apply_port.py SOURCE_DIRECTORY')
    install(Path(sys.argv[1]))
