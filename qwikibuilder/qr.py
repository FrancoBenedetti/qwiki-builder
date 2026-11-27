"""
Pure-Python ISO/IEC 18004 QR Code SVG generator and printable A4 decal sheet builder.
Zero external dependencies (stdlib only).
"""

from __future__ import annotations

import html
from typing import Dict, List, Optional, Tuple


# Error correction level -> 2-bit format indicator (ISO/IEC 18004 Table 12)
_ECL_FORMAT_BITS: Dict[str, int] = {
    "L": 0b01,
    "M": 0b00,
    "Q": 0b11,
    "H": 0b10,
}

# Alignment pattern center coordinates for Versions 1..10
_ALIGNMENT_POSITIONS: List[List[int]] = [
    [],
    [6, 18],
    [6, 22],
    [6, 26],
    [6, 30],
    [6, 34],
    [6, 22, 38],
    [6, 24, 42],
    [6, 26, 46],
    [6, 28, 50],
]

# Remainder bits required after interleaved codewords for Versions 1..10
_REMAINDER_BITS: List[int] = [0, 7, 7, 7, 7, 7, 0, 0, 0, 0]

# RS block definitions for Versions 1..10:
# Each entry maps ECL -> list of (block_count, total_codewords, data_codewords)
_RS_BLOCKS: List[Dict[str, List[Tuple[int, int, int]]]] = [
    # V1
    {"L": [(1, 26, 19)], "M": [(1, 26, 16)], "Q": [(1, 26, 13)], "H": [(1, 26, 9)]},
    # V2
    {"L": [(1, 44, 34)], "M": [(1, 44, 28)], "Q": [(1, 44, 22)], "H": [(1, 44, 16)]},
    # V3
    {"L": [(1, 70, 55)], "M": [(1, 70, 44)], "Q": [(2, 35, 17)], "H": [(2, 35, 13)]},
    # V4
    {"L": [(1, 100, 80)], "M": [(2, 50, 32)], "Q": [(2, 50, 24)], "H": [(4, 25, 9)]},
    # V5
    {
        "L": [(1, 134, 108)],
        "M": [(2, 67, 43)],
        "Q": [(2, 33, 15), (2, 34, 16)],
        "H": [(2, 33, 11), (2, 34, 12)],
    },
    # V6
    {"L": [(2, 86, 68)], "M": [(4, 43, 27)], "Q": [(4, 43, 19)], "H": [(4, 43, 15)]},
    # V7
    {
        "L": [(2, 98, 78)],
        "M": [(4, 49, 31)],
        "Q": [(2, 32, 14), (4, 33, 15)],
        "H": [(4, 39, 13), (1, 40, 14)],
    },
    # V8
    {
        "L": [(2, 121, 97)],
        "M": [(2, 60, 38), (2, 61, 39)],
        "Q": [(4, 40, 18), (2, 41, 19)],
        "H": [(4, 40, 14), (2, 41, 15)],
    },
    # V9
    {
        "L": [(2, 146, 116)],
        "M": [(3, 58, 36), (2, 59, 37)],
        "Q": [(4, 36, 16), (4, 37, 17)],
        "H": [(4, 36, 12), (4, 37, 13)],
    },
    # V10
    {
        "L": [(2, 86, 68), (2, 87, 69)],
        "M": [(4, 69, 43), (1, 70, 44)],
        "Q": [(6, 43, 19), (2, 44, 20)],
        "H": [(6, 43, 15), (2, 44, 16)],
    },
]

# GF(256) lookup tables with primitive polynomial 0x11D
_EXP_TABLE = [0] * 256
_LOG_TABLE = [0] * 256
_val = 1
for _i in range(255):
    _EXP_TABLE[_i] = _val
    _LOG_TABLE[_val] = _i
    _val <<= 1
    if _val & 0x100:
        _val ^= 0x11D
_EXP_TABLE[255] = _EXP_TABLE[0]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _EXP_TABLE[(_LOG_TABLE[a] + _LOG_TABLE[b]) % 255]


def _rs_generator_poly(degree: int) -> List[int]:
    poly = [1]
    for i in range(degree):
        root = _EXP_TABLE[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_remainder(data: List[int], ec_count: int) -> List[int]:
    gen = _rs_generator_poly(ec_count)
    res = list(data) + [0] * ec_count
    for i in range(len(data)):
        factor = res[i]
        if factor != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], factor)
    return res[len(data) :]


def _select_version(payload_len: int, ecl: str) -> int:
    for idx, entry in enumerate(_RS_BLOCKS):
        version = idx + 1
        data_cap = sum(cnt * d for cnt, _, d in entry[ecl])
        cc_bits = 8 if version <= 9 else 16
        header_bits = 4 + cc_bits
        # Available bits for payload bytes (accounting for 4-bit terminator padding)
        if header_bits + payload_len * 8 <= data_cap * 8:
            return version
    raise ValueError(
        f"Payload too long ({payload_len} bytes) for QR Versions 1-10 at ECL '{ecl}'"
    )


def _build_codewords(payload: bytes, version: int, ecl: str) -> List[int]:
    blocks_spec = _RS_BLOCKS[version - 1][ecl]
    total_data_cw = sum(cnt * d for cnt, _, d in blocks_spec)

    bits: List[int] = []

    def push_bits(val: int, width: int) -> None:
        for shift in range(width - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Byte mode (0100) + character count
    push_bits(0b0100, 4)
    push_bits(len(payload), 8 if version <= 9 else 16)
    for b in payload:
        push_bits(b, 8)

    # Terminator (up to 4 zero bits)
    term = min(4, total_data_cw * 8 - len(bits))
    for _ in range(term):
        bits.append(0)

    # Pad to byte boundary
    while len(bits) % 8 != 0:
        bits.append(0)

    data_cws: List[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for b in bits[i : i + 8]:
            byte_val = (byte_val << 1) | b
        data_cws.append(byte_val)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(data_cws) < total_data_cw:
        data_cws.append(pad_bytes[pad_idx])
        pad_idx ^= 1

    # Split into RS blocks and compute EC codewords
    data_blocks: List[List[int]] = []
    ec_blocks: List[List[int]] = []
    offset = 0
    for count, total_cw, data_cw in blocks_spec:
        ec_cw = total_cw - data_cw
        for _ in range(count):
            blk = data_cws[offset : offset + data_cw]
            offset += data_cw
            data_blocks.append(blk)
            ec_blocks.append(_rs_remainder(blk, ec_cw))

    # Interleave data codewords, then EC codewords
    interleaved: List[int] = []
    max_data = max(len(b) for b in data_blocks)
    for i in range(max_data):
        for blk in data_blocks:
            if i < len(blk):
                interleaved.append(blk[i])

    max_ec = max(len(b) for b in ec_blocks)
    for i in range(max_ec):
        for blk in ec_blocks:
            if i < len(blk):
                interleaved.append(blk[i])

    return interleaved


def _place_function_patterns(version: int) -> Tuple[List[List[Optional[bool]]], List[List[bool]]]:
    size = version * 4 + 17
    grid: List[List[Optional[bool]]] = [[None] * size for _ in range(size)]
    reserved: List[List[bool]] = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            grid[r][c] = dark
            reserved[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if not (0 <= r < size and 0 <= c < size):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_func(r, c, False)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_func(r, c, True)
                else:
                    set_func(r, c, False)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    centers = _ALIGNMENT_POSITIONS[version - 1]
    for r0 in centers:
        for c0 in centers:
            if reserved[r0][c0]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) in (0, 2)
                    set_func(r0 + dr, c0 + dc, dark)

    # Timing patterns
    for i in range(8, size - 8):
        if not reserved[6][i]:
            set_func(6, i, i % 2 == 0)
        if not reserved[i][6]:
            set_func(i, 6, i % 2 == 0)

    # Dark module
    set_func(size - 8, 8, True)

    # Reserve format info areas
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(size - 8, size):
        reserved[8][i] = True
    for i in range(size - 7, size):
        reserved[i][8] = True

    # Reserve version info areas for versions >= 7
    if version >= 7:
        for r in range(6):
            for c in range(size - 11, size - 8):
                reserved[r][c] = True
                reserved[c][r] = True

    return grid, reserved


def _bch_format_bits(ecl: str, mask_id: int) -> int:
    data = (_ECL_FORMAT_BITS[ecl] << 3) | mask_id
    rem = data << 10
    for shift in range(4, -1, -1):
        if rem & (1 << (shift + 10)):
            rem ^= 0b10100110111 << shift
    return ((data << 10) | rem) ^ 0b101010000010010


def _bch_version_bits(version: int) -> int:
    rem = version << 12
    for shift in range(5, -1, -1):
        if rem & (1 << (shift + 12)):
            rem ^= 0b1111100100101 << shift
    return (version << 12) | rem


def _apply_format_and_version(grid: List[List[Optional[bool]]], version: int, ecl: str, mask_id: int) -> None:
    size = len(grid)
    fmt = _bch_format_bits(ecl, mask_id)

    for i in range(6):
        bit = bool((fmt >> i) & 1)
        grid[8][i] = bit
    grid[8][7] = bool((fmt >> 6) & 1)
    grid[8][8] = bool((fmt >> 7) & 1)
    grid[7][8] = bool((fmt >> 8) & 1)
    for i in range(9, 15):
        grid[14 - i][8] = bool((fmt >> i) & 1)

    for i in range(7):
        grid[size - 1 - i][8] = bool((fmt >> i) & 1)
    for i in range(8, 15):
        grid[8][size - 15 + i] = bool((fmt >> i) & 1)

    if version >= 7:
        vbits = _bch_version_bits(version)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r = i // 3
            c = size - 11 + (i % 3)
            grid[r][c] = bit
            grid[c][r] = bit


def _mask_condition(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _penalty_score(matrix: List[List[bool]]) -> int:
    size = len(matrix)
    penalty = 0

    # Rule 1: 5+ consecutive same-color modules in rows/cols
    for r in range(size):
        run = 1
        for c in range(1, size):
            if matrix[r][c] == matrix[r][c - 1]:
                run += 1
                if run == 5:
                    penalty += 3
                elif run > 5:
                    penalty += 1
            else:
                run = 1
    for c in range(size):
        run = 1
        for r in range(1, size):
            if matrix[r][c] == matrix[r - 1][c]:
                run += 1
                if run == 5:
                    penalty += 3
                elif run > 5:
                    penalty += 1
            else:
                run = 1

    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = matrix[r][c]
            if matrix[r][c + 1] == v and matrix[r + 1][c] == v and matrix[r + 1][c + 1] == v:
                penalty += 3

    # Rule 3: Finder-like 1:1:3:1:1 patterns
    pat1 = [True, False, True, True, True, False, True, False, False, False, False]
    pat2 = [False, False, False, False, True, False, True, True, True, False, True]
    for r in range(size):
        for c in range(size - 10):
            seg = matrix[r][c : c + 11]
            if seg == pat1 or seg == pat2:
                penalty += 40
    for c in range(size):
        for r in range(size - 10):
            seg = [matrix[r + k][c] for k in range(11)]
            if seg == pat1 or seg == pat2:
                penalty += 40

    # Rule 4: Dark/light balance
    dark_count = sum(1 for row in matrix for cell in row if cell)
    percent = (dark_count * 100) // (size * size)
    prev5 = abs(percent - (percent % 5) - 50) // 5
    next5 = abs(percent + (5 - percent % 5) - 50) // 5
    penalty += min(prev5, next5) * 10

    return penalty


def encode_qr_matrix(data: str, ecl: str = "H") -> List[List[bool]]:
    """Encodes a UTF-8 string into a QR code boolean matrix (True = dark module)."""
    ecl_norm = ecl.upper()
    if ecl_norm not in _ECL_FORMAT_BITS:
        raise ValueError(f"Unsupported error correction level '{ecl}'. Expected L, M, Q, or H.")

    payload = data.encode("utf-8")
    version = _select_version(len(payload), ecl_norm)
    codewords = _build_codewords(payload, version, ecl_norm)

    bit_stream: List[bool] = []
    for cw in codewords:
        for shift in range(7, -1, -1):
            bit_stream.append(bool((cw >> shift) & 1))
    bit_stream.extend([False] * _REMAINDER_BITS[version - 1])

    base_grid, reserved = _place_function_patterns(version)
    size = len(base_grid)

    # Place data bits in zig-zag columns
    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for row in rows:
            for dc in (0, -1):
                c = col + dc
                if not reserved[row][c]:
                    val = bit_stream[bit_idx] if bit_idx < len(bit_stream) else False
                    base_grid[row][c] = val
                    bit_idx += 1
        upward = not upward
        col -= 2

    best_matrix: Optional[List[List[bool]]] = None
    best_score = 10**9

    for mask_id in range(8):
        cand: List[List[Optional[bool]]] = [list(row) for row in base_grid]
        for r in range(size):
            for c in range(size):
                if not reserved[r][c] and _mask_condition(mask_id, r, c):
                    cand[r][c] = not bool(cand[r][c])
        _apply_format_and_version(cand, version, ecl_norm, mask_id)
        concrete = [[bool(cell) for cell in row] for row in cand]
        score = _penalty_score(concrete)
        if score < best_score:
            best_score = score
            best_matrix = concrete

    assert best_matrix is not None
    return best_matrix


def render_qr_svg(data: str, size: int = 180, ecl: str = "H", quiet_zone: int = 4) -> str:
    """Renders a QR code as a crisp, compact standalone SVG with a single vector path."""
    matrix = encode_qr_matrix(data, ecl=ecl)
    modules = len(matrix)
    total = modules + quiet_zone * 2

    path_parts: List[str] = []
    for r, row in enumerate(matrix):
        y = r + quiet_zone
        c = 0
        while c < modules:
            if row[c]:
                start = c
                while c < modules and row[c]:
                    c += 1
                w = c - start
                x = start + quiet_zone
                path_parts.append(f"M{x},{y}h{w}v1h-{w}z")
            else:
                c += 1

    path_d = "".join(path_parts)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {total} {total}" shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
        f'<path d="{path_d}" fill="#000000"/>'
        f"</svg>"
    )


def render_decal_sheet_html(
    decals: List[Dict[str, str]],
    layout: str = "2x4",
    site_title: str = "Field Manual",
    logo_src: Optional[str] = None,
    ecl: str = "H",
) -> str:
    """
    Renders a zero-JS, print-ready A4 HTML sheet of QR equipment decals.

    Each item in `decals` expects: {"title": str, "category": str, "url": str, "slug": str}.
    """
    if layout not in ("2x4", "3x5"):
        raise ValueError(f"Unsupported layout '{layout}'. Expected '2x4' or '3x5'.")

    cols, rows_per_page = (2, 4) if layout == "2x4" else (3, 5)
    qr_px = 136 if layout == "2x4" else 92
    cell_height_mm = "65mm" if layout == "2x4" else "52mm"
    per_page = cols * rows_per_page

    safe_site = html.escape(site_title)
    logo_html = (
        f'<img src="{html.escape(logo_src)}" alt="{safe_site}" class="decal-logo" />'
        if logo_src
        else f'<span class="decal-brand">{safe_site}</span>'
    )

    cards_html: List[str] = []
    for idx, item in enumerate(decals):
        svg = render_qr_svg(item["url"], size=qr_px, ecl=ecl)
        title = html.escape(item.get("title") or item.get("slug") or "Manual")
        category = html.escape(item.get("category") or "")
        url_text = html.escape(item["url"])
        cat_badge = f'<div class="decal-cat">{category}</div>' if category else ""
        page_break_cls = " page-break" if (idx > 0 and idx % per_page == 0) else ""

        cards_html.append(
            f'<div class="decal-card{page_break_cls}">'
            f'  <div class="decal-header">{logo_html}{cat_badge}</div>'
            f'  <div class="decal-body">'
            f'    <div class="decal-qr">{svg}</div>'
            f'    <div class="decal-meta">'
            f'      <div class="decal-title">{title}</div>'
            f'      <div class="decal-cta">Scan for live manual, wiring &amp; parts</div>'
            f'      <div class="decal-url">{url_text}</div>'
            f"    </div>"
            f"  </div>"
            f"</div>"
        )

    grid_content = "\n".join(cards_html)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_site} — QR Equipment Decals ({layout})</title>
  <style>
    @page {{
      size: A4 portrait;
      margin: 10mm;
    }}
    * {{
      box-sizing: border-box;
    }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
      color: #111827;
      background: #f3f4f6;
    }}
    .toolbar {{
      position: sticky;
      top: 0;
      z-index: 10;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding: 0.75rem 1.25rem;
      background: #111827;
      color: #ffffff;
    }}
    .toolbar-title {{
      font-size: 0.95rem;
      font-weight: 600;
    }}
    .toolbar-btn {{
      padding: 0.5rem 1rem;
      border: 0;
      border-radius: 6px;
      background: #2563eb;
      color: #ffffff;
      font-weight: 600;
      cursor: pointer;
    }}
    .sheet {{
      width: 210mm;
      margin: 1rem auto;
      padding: 10mm;
      background: #ffffff;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
    }}
    .decal-grid {{
      display: grid;
      grid-template-columns: repeat({cols}, 1fr);
      gap: 4mm;
    }}
    .decal-card {{
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      height: {cell_height_mm};
      padding: 3.5mm;
      border: 1px dashed #9ca3af;
      border-radius: 3mm;
      background: #ffffff;
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .decal-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 2mm;
      border-bottom: 1px solid #e5e7eb;
      padding-bottom: 1.5mm;
    }}
    .decal-logo {{
      max-height: 7mm;
      max-width: 32mm;
      object-fit: contain;
    }}
    .decal-brand {{
      font-size: 8.5pt;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .decal-cat {{
      font-size: 7pt;
      font-weight: 600;
      color: #4b5563;
      text-transform: uppercase;
    }}
    .decal-body {{
      display: flex;
      align-items: center;
      gap: 3mm;
      flex: 1;
      padding-top: 2mm;
    }}
    .decal-qr {{
      flex-shrink: 0;
      line-height: 0;
    }}
    .decal-meta {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      min-width: 0;
      gap: 1.5mm;
    }}
    .decal-title {{
      font-size: {"10pt" if layout == "2x4" else "8.5pt"};
      font-weight: 700;
      line-height: 1.2;
      word-break: break-word;
    }}
    .decal-cta {{
      font-size: {"8pt" if layout == "2x4" else "7pt"};
      font-weight: 600;
      color: #1f2937;
    }}
    .decal-url {{
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 6.5pt;
      color: #4b5563;
      word-break: break-all;
    }}
    @media print {{
      body {{
        background: #ffffff;
      }}
      .toolbar {{
        display: none;
      }}
      .sheet {{
        width: auto;
        margin: 0;
        padding: 0;
        box-shadow: none;
      }}
      .decal-card {{
        border-style: solid;
        border-color: #d1d5db;
      }}
    }}
  </style>
</head>
<body>
  <div class="toolbar">
    <div class="toolbar-title">{safe_site} — {len(decals)} QR Decal(s) ({layout} A4)</div>
    <button class="toolbar-btn" type="button" onclick="window.print()">Print / Save PDF</button>
  </div>
  <main class="sheet">
    <div class="decal-grid">
      {grid_content}
    </div>
  </main>
</body>
</html>
"""
