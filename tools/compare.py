"""Compare two binaries after masking build metadata.

The masked fields are PE timestamps, the debug directory, import hints, the
Rich header and absolute build paths. Certificate tables and MSVC anonymous
namespace IDs are compared by default and can be excluded explicitly.
"""

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path
from typing import NotRequired, TypeAlias, TypedDict

Buffer: TypeAlias = bytes | bytearray
Directory: TypeAlias = tuple[bytes, int, int, int]
Section: TypeAlias = tuple[str, int, int, bytes]
PATH_PATTERN: re.Pattern[bytes] = re.compile(
    rb'(?:[A-Za-z]:[\\/]|\\\\[^\\/]|//)[ -~]{1,240}'
)
# Keep the path under src in UTF-16LE header names.
WIDE_SOURCE_ROOT = re.compile(
    rb'[a-z]\0:\0\\\0(?:[ -~]\0){1,240}?(?=\\\0s\0r\0c\0\\\0'
    rb'(?:[ -~]\0){1,240}\.\0h\0\0\0)', re.IGNORECASE,
)


class SectionDiff(TypedDict):
    """Size and byte differences for a single PE section."""

    section: str
    size_left: int
    size_right: int
    differing: int


class Comparison(TypedDict):
    """Binary comparison result and optional section breakdown."""

    left: str
    right: str
    sha256_left: str
    sha256_right: str
    raw_equal: bool
    size_left: int
    size_right: int
    masked_equal: bool
    masked_differing: int
    first_differences: list[str]
    masked_fields: list[str]
    sections: NotRequired[list[SectionDiff]]


def mask_paths(data: Buffer) -> bytearray:
    """Replace absolute build paths with zeros.

    Args:
        data: Binary content to mask.

    Returns:
        A bytearray of the same length with each path zeroed.
    """
    masked = bytearray(data)
    for pattern in (PATH_PATTERN, WIDE_SOURCE_ROOT):
        for match in pattern.finditer(data):
            masked[match.start():match.end()] = bytes(len(match[0]))
    return masked


def pe_offsets(data: Buffer) -> int | None:
    """Return the PE header offset.

    Args:
        data: Binary content to inspect.

    Returns:
        The file offset of the PE signature, or None for other formats.
    """
    if len(data) < 0x40 or data[:2] != b'MZ':
        return None
    pe: int = struct.unpack_from('<I', data, 0x3C)[0]
    if data[pe:pe + 4] != b'PE\0\0':
        return None
    return pe


def mask_rich(data: bytearray, pe: int, table_end: int) -> bool:
    """Normalize an encoded Rich block and its padding in place.

    Args:
        data: Mutable PE bytes.
        pe: Offset of the PE signature.
        table_end: First byte after the section table.

    Returns:
        Whether a Rich block was identified.
    """
    rich = data.rfind(b'Rich', 64, pe)
    if rich < 80 or rich + 8 > pe or any(data[rich + 8:pe]):
        return False
    key = struct.unpack_from('<I', data, rich + 4)[0]
    marker = struct.pack('<IIII', 0x536E6144 ^ key, key, key, key)
    start = data.rfind(marker, 64, rich)
    if start < 0 or (rich - start) % 8 or table_end > len(data):
        return False
    # Keep section offsets fixed when Rich padding changes.
    headers = data[pe:table_end]
    data[start:table_end] = headers + bytes(pe - start)
    struct.pack_into('<I', data, 60, start)
    return True


def mask_import_hints(
    data: bytearray,
    directories: list[Directory],
    optional: int,
    magic: int,
) -> bool:
    """Zero the advisory hint words of name-based import entries in place.

    SDK build revisions carry different hint values for the same API names;
    modern loaders resolve imports by name and ignore the hint.

    Args:
        data: Mutable PE bytes.
        directories: Section names, RVAs, raw sizes and file offsets.
        optional: Start of the optional header.
        magic: Optional header magic for the image architecture.

    Returns:
        Whether any hinted import entries were found.
    """
    entry = optional + (112 if magic == 0x20B else 96) + 8
    rva, size = struct.unpack_from('<II', data, entry)
    if not rva:
        return False

    def locate(address: int, length: int) -> tuple[int, int] | None:
        for _, start, span, raw in directories:
            if start <= address and address + length <= start + span:
                return raw + (address - start), raw + span
        return None

    table = locate(rva, size)
    if table is None:
        return False
    table_start, _ = table
    flag = (1 << 63) if magic == 0x20B else (1 << 31)
    pointer = struct.Struct('<Q' if magic == 0x20B else '<I')
    found = False
    for index in range(size // 20):
        base = table_start + index * 20
        array = struct.unpack_from('<I', data, base)[0]
        first = struct.unpack_from('<I', data, base + 16)[0]
        placed = locate(array or first, pointer.size)
        if placed is None:
            continue
        position, limit = placed
        while position + pointer.size <= limit:
            thunk = pointer.unpack_from(data, position)[0]
            if not thunk:
                break
            if not thunk & flag:
                hint = locate(thunk & (flag - 1), 2)
                if hint is not None:
                    struct.pack_into('<H', data, hint[0], 0)
                    found = True
            position += pointer.size
    return found


def mask_certificate(data: bytearray, entry: int, end: int) -> bool:
    """Exclude a bounded WIN_CERTIFICATE table from the comparison.

    Args:
        data: Mutable PE bytes.
        entry: Security directory entry offset.
        end: End of the headers and section data.

    Returns:
        Whether the file contained a recognized certificate table.
    """
    start, size = struct.unpack_from('<II', data, entry)
    limit = start + size
    if start < end or start % 8 or size < 8 or limit > len(data):
        return False
    pos = start
    while pos < limit:
        if limit - pos < 8:
            return False
        length, version, kind = struct.unpack_from('<IHH', data, pos)
        if length <= 8 or version != 0x200 or kind != 2:
            return False
        pos += (length + 7) & ~7
    if pos != limit:
        return False
    data[entry:entry + 8] = bytes(8)
    del data[start:limit]
    return True


def referenced_types(
    section: memoryview,
    rva: int,
    base: int,
    pointer: struct.Struct,
) -> set[int]:
    """Follow MSVC vftable locators to validated type descriptor RVAs.

    Args:
        section: Raw read-only section bytes.
        rva: Start of this section in the image.
        base: Preferred image base.
        pointer: Struct for a native pointer.

    Returns:
        A set of descriptor RVAs confirmed by the first base class record.
    """
    # PE32+ uses image-relative RTTI links; PE32 uses absolute addresses.
    relative = pointer.size == 8
    origin = rva if relative else base + rva
    size = 24 if relative else 20
    limit = len(section) - len(section) % pointer.size
    found: set[int] = set()
    for (address,) in pointer.iter_unpack(section[:limit]):
        pos = address - base - rva
        if pos < 0 or pos % 4 or pos + size > limit:
            continue
        fields: tuple[int, int, int, int, int] = struct.unpack_from(
            '<5I',
            section,
            pos,
        )
        signature, _, _, desc, hierarchy = fields
        if signature != int(relative):
            continue
        if relative:
            self_rva = struct.unpack_from('<I', section, pos + 20)[0]
            if self_rva != pos + rva:
                continue
        pos = hierarchy - origin
        if pos < 0 or pos % 4 or pos + 16 > limit:
            continue
        version, _, count, array = struct.unpack_from('<4I', section, pos)
        pos = array - origin
        if version or not count or pos < 0 or pos % 4:
            continue
        if pos + 4 * count > limit:
            continue
        pos = struct.unpack_from('<I', section, pos)[0] - origin
        if pos < 0 or pos % 4 or pos + 24 > limit:
            continue
        if struct.unpack_from('<I', section, pos)[0] == desc:
            found.add(desc if relative else desc - base)
    return found


def canonicalize_rtti(
    data: bytearray,
    directories: list[Directory],
    optional: int,
    magic: int,
) -> bool:
    """Renumber MSVC anonymous namespace IDs in type descriptors in place.

    Args:
        data: Mutable PE bytes.
        directories: Section names, RVAs, raw sizes and file offsets.
        optional: Start of the optional header.
        magic: Optional header magic for the image architecture.

    Returns:
        Whether any anonymous namespace IDs were found.
    """
    if magic == 0x20B:
        pointer = struct.Struct('<Q')
        base = pointer.unpack_from(data, optional + 24)[0]
    elif magic == 0x10B:
        pointer = struct.Struct('<I')
        base = pointer.unpack_from(data, optional + 28)[0]
    else:
        return False
    tables: list[range] = []
    verified: set[int] = set()
    for name, rva, size, raw in directories:
        if name == b'.rdata' and raw + size <= len(data):
            tables.append(range(base + rva, base + rva + size))
            section = memoryview(data)[raw:raw + size]
            verified.update(referenced_types(section, rva, base, pointer))
    ids: dict[bytes, int] = {}
    types: re.Pattern[bytes] = re.compile(rb'\.\?A[UV][!-~]+?@@\x00')
    namespace: re.Pattern[bytes] = re.compile(rb'@\?A0x([0-9a-f]{8})(?=@)')
    for name, rva, size, raw in directories:
        if name != b'.data':
            continue
        for match in types.finditer(data, raw, raw + size):
            # TypeDescriptor consists of a vftable pointer, spare and name.
            start = match.start() - 2 * pointer.size
            if start < raw or start % pointer.size:
                continue
            if rva + start - raw not in verified:
                continue
            if pointer.unpack_from(data, start + pointer.size)[0]:
                continue
            vftable = pointer.unpack_from(data, start)[0]
            if not any(vftable in table for table in tables):
                continue
            for token in namespace.finditer(data, match.start(), match.end()):
                ordinal = ids.setdefault(bytes(token[1]), len(ids))
                data[token.start(1):token.end(1)] = b'%08x' % ordinal
    return bool(ids)


def mask_pe(
    data: Buffer,
    *,
    ignore_signature: bool = False,
    normalize_rtti: bool = False,
) -> tuple[Buffer, list[str]]:
    """Zero PE timestamps, checksum, debug data and Rich header.

    Args:
        data: Binary content to mask.
        ignore_signature: Exclude the embedded Authenticode certificate table.
        normalize_rtti: Renumber anonymous namespace IDs in MSVC RTTI.

    Returns:
        A tuple of the masked bytearray and the names of masked fields.
    """
    pe = pe_offsets(data)
    if pe is None:
        return data, []
    masked = bytearray(data)
    notes: list[str] = []

    struct.pack_into('<I', masked, pe + 8, 0)
    notes.append('timestamp')

    optional = pe + 24
    magic = struct.unpack_from('<H', masked, optional)[0]
    struct.pack_into('<I', masked, optional + 64, 0)
    notes.append('checksum')

    count = struct.unpack_from('<H', masked, pe + 6)[0]
    optional_size = struct.unpack_from('<H', masked, pe + 20)[0]
    table = optional + optional_size
    table_end = table + 40 * count
    end = max(table_end, struct.unpack_from('<I', data, optional + 60)[0])
    directories: list[Directory] = []
    for index in range(count):
        entry = table + index * 40
        name = bytes(masked[entry:entry + 8]).rstrip(b'\0')
        fields: tuple[int, int, int, int] = struct.unpack_from(
            '<IIII',
            masked,
            entry + 8,
        )
        _, virtual_address, raw_size, raw_pointer = fields
        end = max(end, raw_pointer + raw_size)
        directories.append((name, virtual_address, raw_size, raw_pointer))

    def to_offset(rva: int, length: int = 1) -> int | None:
        """Map an RVA to a file offset.

        Args:
            rva: Relative virtual address to convert.
            length: Number of bytes required at that address.

        Returns:
            The file offset, or None when no section covers the range.
        """
        for _, address, span, raw in directories:
            if address <= rva and rva + length <= address + span:
                return raw + (rva - address)
        return None

    exports = optional + (112 if magic == 0x20B else 96)
    export_rva, export_size = struct.unpack_from('<II', masked, exports)
    if export_rva and export_size >= 40:
        export = to_offset(export_rva, 40)
        if export is not None and export + 40 <= len(masked):
            struct.pack_into('<I', masked, export + 4, 0)
            notes.append('export-timestamp')
    debug_entry = exports + 48
    debug_rva, debug_size = struct.unpack_from('<II', masked, debug_entry)
    if debug_rva:
        base = to_offset(debug_rva, debug_size)
        if base is not None:
            for offset in range(0, debug_size, 28):
                entry = base + offset
                struct.pack_into('<I', masked, entry + 4, 0)
                fields = struct.unpack_from('<IIII', masked, entry + 12)
                _, size, address, raw = fields
                pointer = raw or to_offset(address, size)
                if not pointer or not size:
                    continue
                notes.append('debug')
                masked[pointer:pointer + size] = b'\0' * size

    if mask_import_hints(masked, directories, optional, magic):
        notes.append('import-hints')
    if normalize_rtti and canonicalize_rtti(
        masked,
        directories,
        optional,
        magic,
    ):
        notes.append('anonymous-rtti')
    cert = debug_entry - 16
    if (ignore_signature and cert + 8 <= table
            and mask_certificate(masked, cert, end)):
        notes.append('signature')
    if mask_rich(masked, pe, table_end):
        notes.append('rich')

    return masked, notes


def normalise(
    path: Path,
    *,
    ignore_signature: bool = False,
    normalize_rtti: bool = False,
) -> tuple[bytearray, bytes, list[str]]:
    """Mask build metadata in one file.

    Args:
        path: File to read and mask.
        ignore_signature: Exclude the embedded Authenticode certificate table.
        normalize_rtti: Renumber anonymous namespace IDs in MSVC RTTI.

    Returns:
        A tuple of the masked bytes, the raw bytes and the masked field names.
    """
    data = path.read_bytes()
    masked, notes = mask_pe(
        data,
        ignore_signature=ignore_signature,
        normalize_rtti=normalize_rtti,
    )
    masked = mask_paths(masked)
    if 'paths' not in notes:
        notes.append('paths')
    return masked, data, notes


def sections(path: Path, *, normalize_rtti: bool = False) -> list[Section]:
    """Return the PE sections of one file.

    Args:
        path: File to read.
        normalize_rtti: Renumber anonymous namespace IDs in MSVC RTTI.

    Returns:
        A list of (name, offset, size, masked data) tuples, empty for non-PE.
    """
    data = path.read_bytes()
    pe = pe_offsets(data)
    if pe is None:
        return []
    masked, _, _ = normalise(path, normalize_rtti=normalize_rtti)
    count = struct.unpack_from('<H', data, pe + 6)[0]
    optional_size = struct.unpack_from('<H', data, pe + 20)[0]
    table = pe + 24 + optional_size
    rows: list[Section] = []
    for index in range(count):
        entry = table + index * 40
        name = data[entry:entry + 8].rstrip(b'\0').decode(errors='replace')
        raw_size, raw_pointer = struct.unpack_from('<II', data, entry + 16)
        body = bytes(masked[raw_pointer:raw_pointer + raw_size])
        rows.append((name, raw_pointer, raw_size, body))
    return rows


def compare(
    left: Path,
    right: Path,
    *,
    ignore_signature: bool = False,
    normalize_rtti: bool = False,
) -> Comparison:
    """Compare two files after masking build metadata.

    Args:
        left: Reference binary.
        right: Binary to compare against the reference.
        ignore_signature: Exclude the embedded Authenticode certificate table.
        normalize_rtti: Renumber anonymous namespace IDs in MSVC RTTI.

    Returns:
        A dict with hashes, sizes, equality flags and the masked field names.
    """
    masked_left, raw_left, notes_left = normalise(
        left,
        ignore_signature=ignore_signature,
        normalize_rtti=normalize_rtti,
    )
    masked_right, raw_right, notes_right = normalise(
        right,
        ignore_signature=ignore_signature,
        normalize_rtti=normalize_rtti,
    )
    span = min(len(masked_left), len(masked_right))
    differing: list[int] = [
        offset for offset in range(span)
        if masked_left[offset] != masked_right[offset]
    ]
    extra = abs(len(masked_left) - len(masked_right))
    return {
        'left': str(left),
        'right': str(right),
        'sha256_left': hashlib.sha256(raw_left).hexdigest(),
        'sha256_right': hashlib.sha256(raw_right).hexdigest(),
        'raw_equal': raw_left == raw_right,
        'size_left': len(raw_left),
        'size_right': len(raw_right),
        'masked_equal': not extra and not differing,
        'masked_differing': len(differing) + extra,
        'first_differences': [hex(offset) for offset in differing[:8]],
        'masked_fields': sorted(set(notes_left) | set(notes_right)),
    }


def compare_sections(
    left: Path,
    right: Path,
    *,
    normalize_rtti: bool = False,
) -> list[SectionDiff]:
    """Compare the PE sections of two files.

    Args:
        left: Reference binary.
        right: Binary to compare against the reference.
        normalize_rtti: Renumber anonymous namespace IDs in MSVC RTTI.

    Returns:
        A list of dicts with section name, sizes and differing byte counts.
    """
    left_rows: dict[str, bytes] = {
        name: body
        for name, _, _, body in sections(left, normalize_rtti=normalize_rtti)
    }
    right_rows: dict[str, bytes] = {
        name: body
        for name, _, _, body in sections(right, normalize_rtti=normalize_rtti)
    }
    rows: list[SectionDiff] = []
    for name in sorted(left_rows.keys() & right_rows.keys()):
        body_left = left_rows[name]
        body_right = right_rows[name]
        span = min(len(body_left), len(body_right))
        differing = sum(
            first != second
            for first, second in zip(body_left[:span], body_right[:span])
        )
        rows.append({
            'section': name,
            'size_left': len(body_left),
            'size_right': len(body_right),
            'differing': differing + abs(len(body_left) - len(body_right)),
        })
    return rows


def main() -> int:
    """Run the command line interface.

    Returns:
        The process exit code: 0 when the masked contents are identical.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('left', type=Path)
    parser.add_argument('right', type=Path)
    parser.add_argument(
        '--sections',
        action='store_true',
        help='also report per-section differences',
    )
    parser.add_argument('--report', type=Path)
    parser.add_argument(
        '--normalize-msvc-rtti',
        action='store_true',
        help='renumber anonymous namespace IDs in MSVC class and struct RTTI',
    )
    parser.add_argument(
        '--ignore-signature',
        action='store_true',
        help='exclude the PE Authenticode certificate table',
    )
    args = parser.parse_args()
    try:
        result: Comparison = compare(
            args.left,
            args.right,
            ignore_signature=args.ignore_signature,
            normalize_rtti=args.normalize_msvc_rtti,
        )
        if args.sections:
            result['sections'] = compare_sections(
                args.left,
                args.right,
                normalize_rtti=args.normalize_msvc_rtti,
            )
    except OSError as error:
        print(f'Error: {error}', file=sys.stderr)
        return 2
    if args.report:
        args.report.write_text(json.dumps(result, indent=2), encoding='utf8')
    print(f'{args.left.name} vs {args.right.name}')
    print(f'  raw identical      : {result["raw_equal"]}')
    print(f'  masked identical   : {result["masked_equal"]}')
    print(f'  masked differences : {result["masked_differing"]}')
    print(f'  sizes              : {result["size_left"]} '
          f'/ {result["size_right"]}')
    fields = ', '.join(result['masked_fields'])
    print(f'  masked fields      : {fields}')
    if 'sections' in result:
        for row in result['sections']:
            print(f'  {row["section"]:9} {row["size_left"]:>9} '
                  f'{row["size_right"]:>9} differ {row["differing"]}')
    return 0 if result['masked_equal'] else 1


if __name__ == '__main__':
    sys.exit(main())
