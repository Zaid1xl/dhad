"""Unpacks Oodle data: reads packed blocks from standard input and writes them unpacked.

This small program is separate from Dhad and runs in a process of its own. It uses ooz
(https://github.com/zao/pyooz, https://github.com/zao/ooz) and, like it, is free software under the
GNU General Public License, version 3 or later. See LICENSE.txt in this folder.

Input, repeated until it ends: packed size, unpacked size (4 bytes each, little-endian), the block.
"""

import struct
import sys

import ooz


def main() -> None:
    data, at, out = sys.stdin.buffer.read(), 0, []
    while at < len(data):
        packed, full = struct.unpack_from("<II", data, at)
        at += 8
        out.append(ooz.decompress(data[at : at + packed], full))
        at += packed
    sys.stdout.buffer.write(b"".join(out))


if __name__ == "__main__":
    main()
