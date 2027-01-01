"""Reading and writing the few value types that Unreal's files are made of."""

import struct


class BinaryError(ValueError):
    pass


class Reader:
    def __init__(self, data: bytes, at: int = 0):
        self.data = data
        self.at = at

    def take(self, size: int) -> bytes:
        if size < 0 or self.at + size > len(self.data):
            raise BinaryError("the file ends too early")
        self.at += size
        return self.data[self.at - size : self.at]

    def unpack(self, layout: str) -> tuple:
        return struct.unpack(f"<{layout}", self.take(struct.calcsize(f"<{layout}")))

    def one(self, layout: str) -> int:
        return self.unpack(layout)[0]

    def count(self, least: int = 1) -> int:
        """A number of items of at least `least` bytes each, so a damaged one is noticed early."""
        number = self.one("i")
        if number < 0 or number * least > len(self.data) - self.at:
            raise BinaryError("a length makes no sense")
        return number

    def string(self) -> str:
        """Positive length: bytes. Negative: UTF-16. Both count the closing zero, where there is one."""
        length = self.one("i")
        if length >= 0:
            data = self.take(length).removesuffix(b"\0")  # version 12 archives leave it out
            try:
                return data.decode()  # Unreal 5 lists names in archives as UTF-8
            except UnicodeDecodeError:
                return data.decode("latin-1")
        return self.take(-length * 2)[:-2].decode("utf-16-le", "surrogatepass")


def string(text: str) -> bytes:
    if not text:
        return struct.pack("<i", 0)
    if text.isascii():
        return struct.pack("<i", len(text) + 1) + text.encode("ascii") + b"\0"
    data = text.encode("utf-16-le", "surrogatepass")
    return struct.pack("<i", -(len(data) // 2 + 1)) + data + b"\0\0"
