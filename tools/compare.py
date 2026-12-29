"""Compare two binaries after masking build metadata.

The masked fields are PE timestamps, the debug directory, the Rich header and
absolute build paths. Everything else, including code and resource data, is
compared byte for byte.
"""

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

PATH_PATTERN = re.compile(rb'(?:[A-Za-z]:[\\/]|\\\\[^\\/]|//)[ -~]{1,240}')


def mask_paths(data):
    """Replace absolute build paths with zeros.

    Args:
        data: Binary content to mask.

    Returns:
        A bytearray of the same length with each path zeroed.
    """
    masked = bytearray(data)
    for match in PATH_PATTERN.finditer(bytes(data)):
        span = match.end() - match.start()
        masked[match.start():match.end()] = b'\0' * span
    return masked


def pe_offsets(data):
    """Return the PE header offset.

    Args:
        data: Binary content to inspect.

    Returns:
        The file offset of the PE signature, or None for other formats.
    """
    if len(data) < 0x40 or data[:2] != b'MZ':
        return None
    pe = struct.unpack_from('<I', data, 0x3C)[0]
    if data[pe:pe + 4] != b'PE\0\0':
        return None
    return pe


def mask_pe(data):
    """Zero PE timestamps, checksum, debug data and Rich header.

    Args:
        data: Binary content to mask.

    Returns:
        A tuple of the masked bytearray and the names of masked fields.
    """
    pe = pe_offsets(data)
    if pe is None:
        return data, []
    masked = bytearray(data)
    notes = []

    struct.pack_into('<I', masked, pe + 8, 0)
    notes.append('timestamp')

    optional = pe + 24
    magic = struct.unpack_from('<H', masked, optional)[0]
    struct.pack_into('<I', masked, optional + 64, 0)
    notes.append('checksum')

    count = struct.unpack_from('<H', masked, pe + 6)[0]
    optional_size = struct.unpack_from('<H', masked, pe + 20)[0]
    table = optional + optional_size
    directories = []
    for index in range(count):
        entry = table + index * 40
        name = bytes(masked[entry:entry + 8]).rstrip(b'\0')
        fields = struct.unpack_from('<IIII', masked, entry + 8)
        virtual_size, virtual_address, raw_size, raw_pointer = fields
        size = max(raw_size, virtual_size)
        directories.append((name, virtual_address, size, raw_pointer))

    def to_offset(rva, length=1):
        """Map an RVA to a file offset.

        Args:
            rva: Relative virtual address to convert.
            length: Number of bytes required at that address.

        Returns:
            The file offset, or None when no section covers the range.
        """
        for _, address, span, raw in directories:
            if address <= rva < address + max(span, 1):
                del length
                return raw + (rva - address)
        return None

    debug_entry = optional + (112 if magic == 0x20B else 96) + 48
    debug_rva, debug_size = struct.unpack_from('<II', masked, debug_entry)
    if debug_rva:
        base = to_offset(debug_rva, debug_size)
        if base is not None:
            for offset in range(0, debug_size, 28):
                entry = base + offset
                struct.pack_into('<I', masked, entry + 4, 0)
                fields = struct.unpack_from('<IIII', masked, entry + 12)
                type_, size, address, pointer = fields
                del type_
                if pointer == 0:
                    pointer = to_offset(address, size)
                if not pointer or not size:
                    continue
                notes.append('debug')
                masked[pointer:pointer + size] = b'\0' * size

    rich = bytes(masked).find(b'Rich', pe)
    if rich > 0:
        dans = bytes(masked).rfind(b'DanS', pe, rich)
        if dans > 0:
            masked[dans:rich + 8] = b'\0' * (rich + 8 - dans)
            notes.append('rich')

    return masked, notes


def normalise(path):
    """Mask build metadata in one file.

    Args:
        path: File to read and mask.

    Returns:
        A tuple of the masked bytes, the raw bytes and the masked field names.
    """
    data = path.read_bytes()
    masked, notes = mask_pe(data)
    masked = mask_paths(masked)
    if 'paths' not in notes:
        notes.append('paths')
    return masked, data, notes


def sections(path):
    """Return the PE sections of one file.

    Args:
        path: File to read.

    Returns:
        A list of (name, offset, size, masked data) tuples, empty for non-PE.
    """
    data = path.read_bytes()
    pe = pe_offsets(data)
    if pe is None:
        return []
    masked, _, _ = normalise(path)
    count = struct.unpack_from('<H', data, pe + 6)[0]
    optional_size = struct.unpack_from('<H', data, pe + 20)[0]
    table = pe + 24 + optional_size
    rows = []
    for index in range(count):
        entry = table + index * 40
        name = data[entry:entry + 8].rstrip(b'\0').decode(errors='replace')
        raw_size, raw_pointer = struct.unpack_from('<II', data, entry + 16)
        body = bytes(masked[raw_pointer:raw_pointer + raw_size])
        rows.append((name, raw_pointer, raw_size, body))
    return rows


def compare(left, right):
    """Compare two files after masking build metadata.

    Args:
        left: Reference binary.
        right: Binary to compare against the reference.

    Returns:
        A dict with hashes, sizes, equality flags and the masked field names.
    """
    masked_left, raw_left, notes_left = normalise(left)
    masked_right, raw_right, notes_right = normalise(right)
    span = min(len(masked_left), len(masked_right))
    differing = [
        offset for offset in range(span)
        if masked_left[offset] != masked_right[offset]
    ]
    same_length = len(masked_left) == len(masked_right)
    return {
        'left': str(left),
        'right': str(right),
        'sha256_left': hashlib.sha256(raw_left).hexdigest(),
        'sha256_right': hashlib.sha256(raw_right).hexdigest(),
        'raw_equal': raw_left == raw_right,
        'size_left': len(raw_left),
        'size_right': len(raw_right),
        'masked_equal': same_length and not differing,
        'masked_differing': len(differing),
        'first_differences': [hex(offset) for offset in differing[:8]],
        'masked_fields': sorted(set(notes_left) | set(notes_right)),
    }


def compare_sections(left, right):
    """Compare the PE sections of two files.

    Args:
        left: Reference binary.
        right: Binary to compare against the reference.

    Returns:
        A list of dicts with section name, sizes and differing byte counts.
    """
    left_rows = {
        name: body for name, _, _, body in sections(left)
    }
    right_rows = {
        name: body for name, _, _, body in sections(right)
    }
    rows = []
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
            'differing': differing,
        })
    return rows


def main():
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
    args = parser.parse_args()
    try:
        result = compare(args.left, args.right)
        if args.sections:
            result['sections'] = compare_sections(args.left, args.right)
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
    if args.sections:
        for row in result['sections']:
            print(f'  {row["section"]:9} {row["size_left"]:>9} '
                  f'{row["size_right"]:>9} differ {row["differing"]}')
    return 0 if result['masked_equal'] else 1


if __name__ == '__main__':
    sys.exit(main())
