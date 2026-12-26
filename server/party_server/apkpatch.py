"""Patches between two builds of an APK, so a phone downloads only what changed.

    make(old, new, out)     apply(old, patch) -> bytes

bsdiff's method (package `bsdiff4`, pinned to 1.4.4: `core` is not its public API) in a container that plain Java can read as a stream
(core/java/dev/updatekit/ApkPatch.java): "UKP1", the new size (u64), then one zlib stream of
steps until that many bytes are out. A step is add (i32), copy (i32), seek (i64), then `add`
bytes to add to the old file's at the current place, then `copy` bytes to take as they are;
then the place in the old file moves on by add + seek. Big-endian.

It takes about 17 times the APK in memory for up to a minute, so run it as its own process:
`python apkpatch.py OLD NEW OUT`.
"""
import os
import struct
import sys
import zlib
from pathlib import Path

MAGIC = b"UKP1"


def make(old: Path, new: Path, out: Path) -> int:
    """Write the patch, complete or not at all, and return its size."""
    from bsdiff4 import core, format as fmt
    a, b = Path(old).read_bytes(), Path(new).read_bytes()
    control, diff, extra = core.diff(a, b)
    z = zlib.compressobj(9)
    out = Path(out)
    tmp = out.with_name(out.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(MAGIC + struct.pack(">Q", len(b)))
        i = j = 0
        for add, copy, seek in fmt.unpack_control_block(control):
            f.write(z.compress(struct.pack(">iiq", add, copy, seek)))
            f.write(z.compress(diff[i:i + add]))
            f.write(z.compress(extra[j:j + copy]))
            i, j = i + add, j + copy
        f.write(z.flush())
    if apply(a, tmp.read_bytes()) != b:
        tmp.unlink()
        raise ValueError("the patch does not rebuild the new APK")
    os.replace(tmp, out)
    return out.stat().st_size


def apply(old: bytes, patch: bytes) -> bytes:
    from bsdiff4 import core, format as fmt
    if patch[:4] != MAGIC:
        raise ValueError("not a patch")
    size, = struct.unpack(">Q", patch[4:12])
    body = memoryview(zlib.decompress(patch[12:]))
    control, diff, extra, done, p = [], [], [], 0, 0
    while done < size:
        add, copy, seek = struct.unpack(">iiq", body[p:p + 16])
        p += 16
        control.append((add, copy, seek))
        diff.append(body[p:p + add])
        extra.append(body[p + add:p + add + copy])
        p += add + copy
        done += add + copy
    return core.patch(old, fmt.pack_control_block(*control), b"".join(diff), b"".join(extra))


if __name__ == "__main__":
    print(make(*map(Path, sys.argv[1:4])))
