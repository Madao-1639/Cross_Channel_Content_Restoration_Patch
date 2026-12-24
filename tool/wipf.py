# -*- coding: utf-8 -*-
"""WillPlus `WIPF` 图像（`.WIP`/`.MSK`/`.MOS`）只读解码器。

用途：把原版归档里的 8-bit 灰度 `.MSK` 蒙版解成像素，供
`script/build_missing_masks.py` 重新编码为 Steam 侧 `Graphic.arc` 可读的 PNG。

格式（头部小端序）：

    0x00  char[4]  "WIPF"
    0x04  u16      frame_count
    0x06  u16      bpp（本用途只遇到 8）
    0x08  u32      width
    0x0c  u32      height
    0x10  i32      offset_x
    0x14  i32      offset_y
    0x18  u32      reserved（0）
    0x1c  u32      frame_size（压缩数据字节数）
    ...           每帧 24B 对象头（本用途 frame_count == 1），随后 8-bit 时 256×4 调色板

像素数据是 LZSS：每个 flag 字节低位起 8 个 token；bit=1 为字面量 1 字节，
bit=0 为 2 字节大端回看指令 `(offset<<4 | length_low)`，`length = low + 2`，
环形窗口 4096 字节，`offset=0 && length_low=0` 为结束标记。
"""
import struct

MAGIC = b'WIPF'


def _lzss_decompress(payload, expected):
    out = bytearray()
    window = bytearray(4096)
    wptr = 1
    p = 0
    n = len(payload)
    while p < n:
        flags = payload[p]
        p += 1
        for _ in range(8):
            if flags & 1:
                if p >= n:
                    raise ValueError('WIPF LZSS truncated at literal')
                b = payload[p]
                p += 1
                out.append(b)
                window[wptr] = b
                wptr = (wptr + 1) & 0xfff
            else:
                if p + 1 >= n:
                    raise ValueError('WIPF LZSS truncated at lookback')
                inst = (payload[p] << 8) | payload[p + 1]
                p += 2
                if inst == 0:
                    if len(out) != expected:
                        raise ValueError('WIPF LZSS ended at %d bytes, expected %d'
                                         % (len(out), expected))
                    return bytes(out)
                off = (inst >> 4) & 0xfff
                length = (inst & 0xf) + 2
                for _ in range(length):
                    b = window[off]
                    out.append(b)
                    window[wptr] = b
                    wptr = (wptr + 1) & 0xfff
                    off = (off + 1) & 0xfff
            flags >>= 1
    if len(out) != expected:
        raise ValueError('WIPF LZSS produced %d bytes, expected %d' % (len(out), expected))
    return bytes(out)


def decode_gray(data):
    """解码 `WIPF` 单帧 8-bit 图像，返回 `(width, height, grayscale_bytes)`。

    调色板按 RGBX 存储；蒙版均为灰度（R=G=B），取 R 通道作为灰度值。
    """
    if len(data) < 8:
        raise ValueError('WIPF truncated header')
    magic, frames, bpp, width, height = struct.unpack_from('<4sHHII', data, 0)
    if magic != MAGIC:
        raise ValueError('not a WIPF file: magic=%r' % magic)
    if frames != 1 or bpp != 8:
        raise ValueError('unsupported WIPF shape: frames=%d bpp=%d' % (frames, bpp))
    if len(data) < 0x20:
        raise ValueError('WIPF truncated object header')
    x, y, reserved, frame_size = struct.unpack_from('<iiII', data, 0x10)
    palette_off = 0x20
    palette_end = palette_off + 256 * 4
    if palette_end > len(data):
        raise ValueError('WIPF truncated palette')
    payload = data[palette_end:palette_end + frame_size]
    if len(payload) != frame_size:
        raise ValueError('WIPF truncated payload (%d/%d)' % (len(payload), frame_size))
    pixels = _lzss_decompress(payload, width * height)
    palette = data[palette_off:palette_end]
    gray = bytes(palette[i * 4] for i in pixels)
    return width, height, gray
