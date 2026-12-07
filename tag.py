#!/usr/bin/env python3
"""Tag a workflow MP4 with an equirectangular projection."""
import argparse
import os
from pathlib import Path
import struct
import tempfile


U32_BOX = struct.Struct('>I4s')
U64_SIZE = struct.Struct('>Q')
CONTAINERS = {b'moov', b'trak', b'mdia', b'minf', b'stbl'}


def box(kind, body):
    return U32_BOX.pack(8 + len(body), kind) + body


SPHERICAL = box(b'sv3d', box(b'svhd', bytes(4) + b'Ponder360\0')
                + box(b'proj', box(b'prhd', bytes(16)) + box(b'equi', bytes(20))))


def rewrite(data):
    position = 0
    parts = []
    tagged = 0
    while position < len(data):
        if len(data) - position < 8:
            raise ValueError('truncated MP4 box header')
        size, kind = U32_BOX.unpack_from(data, position)
        end = position + size
        if size < 8 or end > len(data):
            raise ValueError('invalid nested MP4 box size')
        body = data[position + 8:end]
        if kind in CONTAINERS:
            body, count = rewrite(body)
            tagged += count
        elif kind == b'stsd':
            if len(body) < 8:
                raise ValueError('truncated MP4 sample description')
            entries, count = rewrite(body[8:])
            body = body[:8] + entries
            tagged += count
        elif kind in (b'avc1', b'hvc1'):
            if b'sv3d' in body:
                raise ValueError('video sample entry already contains a spherical tag')
            body += SPHERICAL
            tagged += 1
        parts.append(box(kind, body))
        position = end
    return b''.join(parts), tagged


def tag(source, output):
    # Keep every byte before the trailing moov in its original place so sample
    # offsets remain valid. Stream large media boxes without reading them at once.
    with source.open('rb') as src, tempfile.TemporaryDirectory(dir=output.parent, prefix='.tag-') as temp:
        size = os.fstat(src.fileno()).st_size
        staged = Path(temp) / 'master.mp4'
        with staged.open('wb') as dst:
            while src.tell() < size:
                start = src.tell()
                header = src.read(8)
                if len(header) != 8:
                    raise ValueError('truncated MP4 box header')
                length, kind = U32_BOX.unpack(header)
                if length == 1:
                    extended = src.read(8)
                    if len(extended) != 8:
                        raise ValueError('truncated extended MP4 box header')
                    length, = U64_SIZE.unpack(extended)
                    header += extended
                remaining = length - len(header)
                if remaining < 0 or start + length > size:
                    raise ValueError('invalid MP4 box size')
                if kind == b'moov':
                    if start + length != size or len(header) != 8 or length > 64 * 1024 * 1024:
                        raise ValueError('expected a standard trailing moov from the workflow encoder')
                    rewritten, count = rewrite(header + src.read(remaining))
                    if count != 1:
                        raise ValueError('expected one avc1 or hvc1 sample entry')
                    dst.write(rewritten)
                    break
                dst.write(header)
                while remaining:
                    chunk = src.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError('truncated MP4 media box')
                    dst.write(chunk)
                    remaining -= len(chunk)
            else:
                raise ValueError('missing trailing moov box')
        os.link(staged, output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        tag(args.source, args.output)
    except (OSError, ValueError) as error:
        parser.exit(1, f'tag: {error}\n')
