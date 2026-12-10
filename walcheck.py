# -*- coding: utf-8 -*-
"""手工把 -wal 里「当前这一代」的页合并进解密后的库

要点：微信的 wal 文件里混着好几代旧数据（每次 reset 换盐），
只有 salt 和 wal 文件头一致的那些帧才是有效的，必须过滤掉。
"""
import hashlib
import os
import struct

from Cryptodome.Cipher import AES

SQLITE_HDR = b"SQLite format 3\x00"
RESERVE = 48
PAGE = 4096


def _decrypt_page(page, key_stream, pno):
    if len(page) != PAGE:
        return None
    iv = page[-RESERVE:-RESERVE + 16]
    if pno == 1:
        body = AES.new(key_stream, AES.MODE_CBC, iv).decrypt(page[16:-RESERVE])
        return SQLITE_HDR + body + page[-RESERVE:]
    body = AES.new(key_stream, AES.MODE_CBC, iv).decrypt(page[:-RESERVE])
    return body + page[-RESERVE:]


def apply_wal(plain_path, wal_path, key_hex, salt, truncate=True):
    """返回 (应用帧数, 跳过帧数, 新页数)；失败返回 (0,0,0)"""
    if not os.path.exists(wal_path):
        return 0, 0, 0
    with open(wal_path, "rb") as f:
        w = f.read()
    if len(w) < 32:
        return 0, 0, 0
    try:
        magic, ver, psize = struct.unpack(">III", w[:12])
    except Exception:
        return 0, 0, 0
    if psize != PAGE:
        return 0, 0, 0

    wal_salt = w[16:24]          # 当前这一代的盐
    n = (len(w) - 32) // (24 + psize)
    if n <= 0:
        return 0, 0, 0

    key_stream = hashlib.pbkdf2_hmac("sha1", bytes.fromhex(key_hex), salt, 64000, 32)

    good, skipped = [], 0
    for i in range(n):
        off = 32 + i * (24 + psize)
        if w[off + 8: off + 16] != wal_salt:   # 旧一代的帧，丢掉
            skipped += 1
            continue
        pno, dbsz = struct.unpack(">II", w[off:off + 8])
        good.append((i, off, pno, dbsz))

    last_commit, db_pages = -1, 0
    for idx, (i, off, pno, dbsz) in enumerate(good):
        if dbsz:
            last_commit, db_pages = idx, dbsz
    if last_commit < 0:
        return 0, skipped, 0

    applied = 0
    with open(plain_path, "r+b") as out:
        # 主库头部声明的页数：超出这个范围的新页不写（改了头容易把库弄坏）
        out.seek(28)
        cur_pages = struct.unpack(">I", out.read(4))[0]
        for idx in range(last_commit + 1):
            i, off, pno, dbsz = good[idx]
            if pno == 0 or pno > cur_pages:
                continue
            plain = _decrypt_page(w[off + 24: off + 24 + psize], key_stream, pno)
            if plain is None:
                continue
            out.seek((pno - 1) * PAGE)
            out.write(plain)
            applied += 1

        if truncate and db_pages and db_pages != cur_pages:
            out.seek(24)
            counter = struct.unpack(">I", out.read(4))[0]
            out.seek(24)
            out.write(struct.pack(">I", (counter + 1) & 0xFFFFFFFF))
            out.seek(28)
            out.write(struct.pack(">I", db_pages))
    return applied, skipped, db_pages
