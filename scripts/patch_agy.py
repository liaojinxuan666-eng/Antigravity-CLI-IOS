#!/usr/bin/env python3
"""
Static Mach-O patcher to retarget macOS arm64 Antigravity CLI (agy) to jailbroken iOS (ARMv8.0-A / A12+ compatible).

Transformations:
1. LC_BUILD_VERSION: PLATFORM_MACOS (1) -> PLATFORM_IOS (2), minos 15.0, sdk 18.0.
2. LC_LOAD_DYLIB: Strip macOS-style /Versions/[A-Z]/ from system framework paths.
3. FEAT_LRCPC2 (LDAPUR*/STLUR*) -> ARMv8.0 LDUR*/STUR*.
4. FEAT_SB (SB) -> NOP.
5. FEAT_DotProd (UDOT/SDOT vector) -> ARMv8.0-A NEON trampolines in __TEXT trailing padding
   (red-zone safe, zero clobbered GPRs/flags/LR).
"""
import argparse
import re
import struct
import sys


def encode_b(pc: int, target: int) -> int:
    delta = (target - pc) >> 2
    if not (-(1 << 25) <= delta < (1 << 25)):
        raise ValueError(f"Branch out of +-128MB range: {hex(pc)} -> {hex(target)}")
    return 0x14000000 | (delta & 0x03FFFFFF)


def emit_dot_body(insn: int, t1: int, t2: int) -> list[int]:
    q = (insn >> 30) & 1
    u = (insn >> 29) & 1
    rm = (insn >> 16) & 31
    rn = (insn >> 5) & 31
    rd = insn & 31
    mull = (0x2E20C000 if u else 0x0E20C000) | (rm << 16) | (rn << 5) | t1
    mull2 = (0x6E20C000 if u else 0x4E20C000) | (rm << 16) | (rn << 5) | t2
    addlp1 = (0x6E602800 if u else 0x4E602800) | (t1 << 5) | t1
    addlp2 = (0x6E602800 if u else 0x4E602800) | (t2 << 5) | t2
    if q == 1:
        return [
            mull,
            mull2,
            addlp1,
            addlp2,
            0x4EA0BC00 | (t2 << 16) | (t1 << 5) | t1,  # addp v_t1.4s, v_t1.4s, v_t2.4s
            0x4EA08400 | (t1 << 16) | (rd << 5) | rd,  # add  v_d.4s,  v_d.4s,  v_t1.4s
        ]
    return [
        mull,
        addlp1,
        0x4EA0BC00 | (t1 << 16) | (t1 << 5) | t1,      # addp v_t1.4s, v_t1.4s, v_t1.4s
        0x0EA08400 | (t1 << 16) | (rd << 5) | rd,      # add  v_d.2s,  v_d.2s,  v_t1.2s
    ]


def patch_binary(src: str, dst: str, patch_armv84: bool = True) -> None:
    data = bytearray(open(src, "rb").read())
    magic, _, _, _, ncmds, _, _, _ = struct.unpack_from("<IIIIIIII", data, 0)
    if magic != 0xFEEDFACF:
        raise ValueError(f"Expected 64-bit little-endian Mach-O, got {hex(magic)}")

    off = 32
    exec_secs = []
    text_end = text_seg_end = text_seg_vm = text_seg_fo = 0
    dylib_rewrites = 0

    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == 0x32:  # LC_BUILD_VERSION
            struct.pack_into("<III", data, off + 8, 2, 0x000F0000, 0x00120000)
        elif cmd in (0x0C, 0x80000018, 0x8000001F):
            noff = struct.unpack_from("<I", data, off + 8)[0]
            s0, s1 = off + noff, off + cmdsize
            raw = bytes(data[s0:s1]).split(b"\x00", 1)[0].decode("utf-8")
            fixed = re.sub(r"\.framework/Versions/[A-Z]/", ".framework/", raw)
            if fixed != raw:
                nb = fixed.encode("utf-8") + b"\x00"
                assert len(nb) <= (s1 - s0), f"Rewritten path too long: {fixed}"
                data[s0:s1] = nb.ljust(s1 - s0, b"\x00")
                dylib_rewrites += 1
        elif cmd == 0x19:  # LC_SEGMENT_64
            segname, vmaddr, vmsize, fileoff, _, _, _, nsects, _ = struct.unpack_from(
                "<16sQQQQIIII", data, off + 8
            )
            sn = segname.split(b"\x00", 1)[0].decode("utf-8")
            sec_off = off + 72
            for _ in range(nsects):
                _, _, addr, size, foff, _, _, _, sflags = struct.unpack_from(
                    "<16s16sQQIIIII", data, sec_off
                )
                if sn == "__TEXT":
                    text_seg_vm, text_seg_fo, text_seg_end = vmaddr, fileoff, vmaddr + vmsize
                    if addr + size > text_end:
                        text_end = addr + size
                if sflags & 0x80000000:
                    exec_secs.append((addr, size, foff))
                sec_off += 80
        off += cmdsize

    c_lr = c_sb = 0
    dots = []
    if patch_armv84:
        for addr, size, foff in exec_secs:
            for i in range(0, size, 4):
                pos = foff + i
                insn = struct.unpack_from("<I", data, pos)[0]
                if (insn & 0x3F200C00) == 0x19000000:
                    sz, opc = (insn >> 30) & 3, (insn >> 22) & 3
                    if not ((sz == 3 and opc >= 2) or (sz == 2 and opc == 3)):
                        struct.pack_into("<I", data, pos, (insn & ~0x3F000000) | 0x38000000)
                        c_lr += 1
                elif insn == 0xD50330FF:
                    struct.pack_into("<I", data, pos, 0xD503201F)
                    c_sb += 1
                elif (insn & 0x9FE0FC00) == 0x0E809400:
                    dots.append((addr + i, pos, insn))

        runs = []
        for d in dots:
            if runs and d[0] == runs[-1][-1][0] + 4:
                runs[-1].append(d)
            else:
                runs.append([d])

        cave_va = (text_end + 3) & ~3
        cave_fo = text_seg_fo + (cave_va - text_seg_vm)
        cave_avail = text_seg_end - cave_va
        if not all(b == 0 for b in data[cave_fo : cave_fo + cave_avail]):
            raise RuntimeError("Trailing __TEXT padding is not zeroed")

        cur_va, cur_fo = cave_va, cave_fo
        for run in runs:
            used = {r for _, _, x in run for r in (x & 31, (x >> 5) & 31, (x >> 16) & 31)}
            free = [r for r in range(31, -1, -1) if r not in used]
            t1, t2 = free[0], free[1]
            tramp = []
            if len(run) == 1 and ((run[0][2] >> 30) & 1) == 0:
                tramp.append(0x3C800C00 | (0x170 << 12) | (31 << 5) | t1)
                tramp.extend(emit_dot_body(run[0][2], t1, t2))
                tramp.append(0x3CC00400 | (0x090 << 12) | (31 << 5) | t1)
            else:
                tramp.append(0xAD800000 | (0x76 << 15) | (t2 << 10) | (31 << 5) | t1)
                for _, _, x in run:
                    tramp.extend(emit_dot_body(x, t1, t2))
                tramp.append(0xACC00000 | (0x0A << 15) | (t2 << 10) | (31 << 5) | t1)
            tramp.append(encode_b(cur_va + len(tramp) * 4, run[-1][0] + 4))

            need = len(tramp) * 4
            if cur_va + need > text_seg_end:
                raise RuntimeError(
                    f"Code cave overflow: needed > {cave_avail} bytes in __TEXT padding"
                )
            for idx, w in enumerate(tramp):
                struct.pack_into("<I", data, cur_fo + idx * 4, w)
            struct.pack_into("<I", data, run[0][1], encode_b(run[0][0], cur_va))
            for _, fpos, _ in run[1:]:
                struct.pack_into("<I", data, fpos, 0xD503201F)
            cur_va += need
            cur_fo += need

        # Post-patch verification
        rem_lr = rem_sb = rem_dot = 0
        for addr, size, foff in exec_secs:
            for i in range(0, size, 4):
                insn = struct.unpack_from("<I", data, foff + i)[0]
                if (insn & 0x3F200C00) == 0x19000000:
                    sz, opc = (insn >> 30) & 3, (insn >> 22) & 3
                    if not ((sz == 3 and opc >= 2) or (sz == 2 and opc == 3)):
                        rem_lr += 1
                elif insn == 0xD50330FF:
                    rem_sb += 1
                elif (insn & 0x9FE0FC00) == 0x0E809400:
                    rem_dot += 1
        assert rem_lr == 0 and rem_sb == 0 and rem_dot == 0, (
            f"Verification failed: lr={rem_lr}, sb={rem_sb}, dot={rem_dot}"
        )
        print(
            f"[OK] frameworks={dylib_rewrites}, LRCPC2={c_lr}, SB={c_sb}, "
            f"DOT={len(dots)} ({len(runs)} trampolines, {cur_va - cave_va}/{cave_avail}B)"
        )
    else:
        print(f"[OK] frameworks={dylib_rewrites} (ARMv8.4 patching skipped)")

    with open(dst, "wb") as f:
        f.write(data)
    print(f"[DONE] Written {dst}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Patch macOS arm64 agy binary for jailbroken iOS")
    ap.add_argument("input", help="Path to original macOS arm64 agy binary")
    ap.add_argument("output", help="Path to write patched iOS arm64 binary")
    ap.add_argument(
        "--skip-armv84",
        action="store_true",
        help="Skip ARMv8.4->ARMv8.0 patching (A13+ only)",
    )
    args = ap.parse_args()
    patch_binary(args.input, args.output, patch_armv84=not args.skip_armv84)


if __name__ == "__main__":
    main()
