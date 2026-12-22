"""Which other files a Windows program file asks for when it is loaded (its import tables)."""
import os, struct, sys


def needs(path):
    """The DLL names in a PE file's import and delay-import tables, in lower case."""
    with open(path, "rb") as f:
        b = f.read()
    if b[:2] != b"MZ" or len(b) < 0x40:
        return set()
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    if b[pe:pe + 4] != b"PE\0\0":
        return set()
    sections, opt_size = struct.unpack_from("<H", b, pe + 6)[0], struct.unpack_from("<H", b, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", b, opt)[0]
    dirs = opt + (112 if magic == 0x20B else 96)
    table = []
    for i in range(sections):
        at = opt + opt_size + 40 * i
        vsize, va, rsize, raw = struct.unpack_from("<IIII", b, at + 8)
        table.append((va, max(vsize, rsize), raw))

    def off(rva):
        for va, size, raw in table:
            if va <= rva < va + size:
                return rva - va + raw
        return None

    def name(rva):
        at = off(rva)
        if at is None:
            return None
        end = b.find(b"\0", at)
        return b[at:end].decode("ascii", "replace").lower()

    found = set()
    for index, step, name_at in ((1, 20, 12), (13, 32, 4)):
        if dirs + 8 * index + 8 > opt + opt_size:
            continue
        rva = struct.unpack_from("<I", b, dirs + 8 * index)[0]
        at = off(rva) if rva else None
        while at is not None and at + step <= len(b):
            row = b[at:at + step]
            if not any(row):
                break
            n = name(struct.unpack_from("<I", row, name_at)[0])
            if n:
                found.add(n)
            at += step
    return found


def survey(root):
    """(files in the tree by lower-case name, {needed name: [files that ask for it]})."""
    have, asked = set(), {}
    for d, _dirs, names in os.walk(root):
        for x in names:
            if x.lower().endswith((".dll", ".pyd", ".exe")):
                have.add(x.lower())
    for d, _dirs, names in os.walk(root):
        for x in names:
            if x.lower().endswith((".dll", ".pyd", ".exe")):
                for n in needs(os.path.join(d, x)):
                    asked.setdefault(n, []).append(os.path.relpath(os.path.join(d, x), root))
    return have, asked


if __name__ == "__main__":
    have, asked = survey(sys.argv[1])
    outside = {n: who for n, who in asked.items() if n not in have and not n.startswith(("api-ms-win-", "ext-ms-"))}
    for n in sorted(outside):
        print(f"{n:34s} asked by {len(outside[n]):3d}, e.g. {outside[n][0]}")
