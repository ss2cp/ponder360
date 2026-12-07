#!/usr/bin/env python3
"""Read original ONE X INSV footage and prepare numeric stitcher inputs only."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace

MAGIC = b'8db42d694ccc418790edff439fe026bf'
SUPPORTED_FW = b'v1.18.43_build1'
FPS = Fraction(30000, 1001)
DUAL_LENS_SIZE = 2880
PACKED_LENS_SIZE = 1920
DUAL_DIMENSIONS = (DUAL_LENS_SIZE, DUAL_LENS_SIZE)
PACKED_DIMENSIONS = (2 * PACKED_LENS_SIZE, PACKED_LENS_SIZE)
OUT = ('down.csv', 'partner.txt', 'lens.txt', 'prepare.json')


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def tool(name):
    path = os.environ.get(name.upper()) or shutil.which(name)
    require(path, f'{name} not found; put it on PATH or set {name.upper()} to its executable')
    return path


def trailer(path, *, with_start=False):
    """Read just footer + required records, not arbitrary thumbnail payloads."""
    with path.open('rb') as f:
        length = os.fstat(f.fileno()).st_size
        require(length >= 72, f'{path.name}: truncated file')
        f.seek(-72, 2)
        footer = f.read(72)
        if footer[-32:] != MAGIC:
            return ({}, length) if with_start else {}
        size, version = struct.unpack_from('<II', footer, 32)
        require(version == 3 and 72 <= size <= length, f'{path.name}: unsupported or invalid INSV trailer')
        end, start = length - 72, length - size
        records, seen = {}, set()
        while end > start:
            require(end - start >= 6, 'truncated trailer descriptor')
            f.seek(end - 6)
            form, tag, n = struct.unpack('<BBI', f.read(6))
            require(tag not in seen and n <= end - 6 - start, 'duplicate or invalid trailer record')
            seen.add(tag)
            end -= 6 + n
            if tag in (1, 3):
                require((form == 1 and 0 < n <= 65536) if tag == 1 else (form == 0 and 0 < n <= 220_000_000 and n % 56 == 0),
                        'unsupported metadata/gyro record format or excessive size')
                f.seek(end)
                records[tag] = f.read(n)
                require(len(records[tag]) == n, 'incomplete trailer record')
        return (records, start) if with_start else records


def proto(blob):
    """Minimal bounded protobuf wire decoder; only scalar tags are consulted."""
    require(isinstance(blob, bytes), 'unexpected metadata wire type')
    pos, fields = 0, {}

    def varint():
        nonlocal pos
        for i in range(10):
            require(pos < len(blob), 'truncated protobuf varint')
            b = blob[pos]
            pos += 1
            require(i != 9 or b <= 1, 'invalid protobuf varint')
            if i == 0:
                v = 0
            v |= (b & 127) << (7*i)
            if b < 128:
                return v
        raise ValueError('invalid protobuf varint')

    while pos < len(blob):
        k = varint()
        tag, wire = k >> 3, k & 7
        require(tag > 0 and wire in (0, 1, 2, 5), 'unsupported metadata wire type')
        if wire == 0:
            v = varint()
        else:
            n = varint() if wire == 2 else (8 if wire == 1 else 4)
            require(n <= len(blob) - pos, 'truncated protobuf payload')
            v = blob[pos:pos+n]
            pos += n
        fields.setdefault(tag, []).append(v)
    return fields


def one(fields, tag, default=None):
    values = fields.get(tag, [default])
    require(len(values) == 1, f'ambiguous metadata tag {tag}')
    return values[0]


def probe(path, fps, frames, dimensions=DUAL_DIMENSIONS):
    r = subprocess.run([tool('ffprobe'), '-v', 'error', '-select_streams', 'v',
                        '-show_streams', '-show_packets', '-show_entries',
                        'packet=pts:stream=start_pts,time_base,width,height,codec_name,nb_frames,avg_frame_rate,r_frame_rate:stream_tags=rotate:stream_side_data=rotation',
                        '-of', 'json', str(path)], check=True, capture_output=True, timeout=120)
    j = json.loads(r.stdout)
    streams = j.get('streams', [])
    require(len(streams) == 1, f'{path.name}: need exactly one video stream per lens')
    s = streams[0]
    require((s.get('width'), s.get('height'), s.get('codec_name')) == (*dimensions, 'h264'),
            f'{path.name}: expected original {dimensions[0]}×{dimensions[1]} H.264')
    require(not any(d.get('rotation') for d in s.get('side_data_list', []))
            and int(s.get('tags', {}).get('rotate', 0)) == 0, f'{path.name}: unsupported picture rotation metadata')
    require(Fraction(s['avg_frame_rate']) == Fraction(s['r_frame_rate']) == fps and int(s['nb_frames']) == frames
            and s['start_pts'] == 0, f'{path.name}: requested fps/frame count/start disagrees with original')
    pts = sorted(int(p['pts']) for p in j.get('packets', []))
    ticks = 1 / (fps * Fraction(s['time_base']))
    require(len(pts) == frames and all(abs(p - i*ticks) <= 1 for i, p in enumerate(pts)),
            f'{path.name}: missing samples or nonconstant presentation timestamps')


def inspect_pair(lens00, lens10, fps, frames):
    a = SimpleNamespace(lens00=lens00.expanduser().resolve(),
                        lens10=lens10.expanduser().resolve() if lens10 else None,
                        packed=lens10 is None, fps=fps, frames=frames)
    require(a.fps == FPS and 2 <= a.frames <= 100_000, 'expected full 30000/1001 source footage (2–100000 frames)')
    n0 = re.fullmatch(r'(VID_\d{8}_\d{6})_00_(\d+)\.insv', a.lens00.name, re.I)
    require(n0, 'expected the original VID-date/time _00 INSV filename')
    if not a.packed:
        n1 = re.fullmatch(r'(VID_\d{8}_\d{6})_10_(\d+)\.insv', a.lens10.name, re.I)
        require(n1 and n0.groups() == n1.groups() and not a.lens00.samefile(a.lens10),
                'unmatched lens names; use original distinct VID-date/time _00/_10 INSV companions')
        require(not trailer(a.lens10), 'expected _10 to have no independent legacy trailer')
    r0, trailer_start = trailer(a.lens00, with_start=True)
    require(1 in r0 and 3 in r0, 'expected _00 to hold the original legacy metadata and IMU trailer')
    m = proto(r0[1]); get = lambda k, default=None: one(m, k, default)
    require(get(2) == b'Insta360 One2', 'unsupported camera; expected legacy Insta360 ONE X (internal model Insta360 One2)')
    require(get(3) == SUPPORTED_FW, 'unverified ONE X firmware; v1 supports v1.18.43_build1 only')
    dims, crop = proto(get(19)), proto(get(27))
    dimensions = PACKED_DIMENSIONS if a.packed else DUAL_DIMENSIONS
    require(tuple(one(dims, i) for i in (1, 2)) == dimensions,
            'expected embedded single-file 3840×1920 geometry or matched 2880×2880 lens files')
    if a.packed:
        require(get(9) == trailer_start, 'embedded 4K media boundary does not match the trailer')
    else:
        require(get(9) == a.lens10.stat().st_size, 'shared metadata companion byte count does not match _10')
    require([one(crop, i, 0) for i in range(1, 7)] in ([3040,3040,2880,2880,0,0], [3040,3040,2880,2880,80,80]),
            'unsupported embedded crop/window')
    require(all(not get(k, 0) for k in (21, 53, 54, 55, 56, 62, 103, 111, 112, 187, 197)),
            'unsupported translation, newer calibration, or packed/raw IMU')
    require(get(20) == 30, 'not the approved nominal 30fps mode')
    require(isinstance(get(24), int) and 0 < get(24) < 2**48 and get(29) == 1 and isinstance(get(28), bytes)
            and len(get(28)) == 8, 'missing or invalid legacy frame/IMU timing tags')
    shift = struct.unpack('<d', get(28))[0]
    require(math.isfinite(shift) and abs(shift) < 100, 'invalid legacy gyro timestamp offset')
    calib = get(31)
    require(isinstance(calib, bytes) and len(calib) == 56, 'missing recognized legacy IMU calibration record')
    ac_bias = struct.unpack_from('<3d', calib)
    require(all(math.isfinite(x) and abs(x)<=2 for x in ac_bias), 'invalid accelerometer factory correction')
    probe(a.lens00, a.fps, a.frames, dimensions)
    if not a.packed:
        probe(a.lens10, a.fps, a.frames)
    report = dict(model='Insta360 ONE X (Insta360 One2)', frames=a.frames, fps=str(a.fps),
                  first_frame_timestamp_ms=get(24), gyro_timestamp_offset_ms=shift,
                  gyro_samples=len(r0[3])//56, accelerometer_correction_g=ac_bias,
                  lens00=a.lens00.name, lens10=a.lens10.name if a.lens10 else None,
                  input_layout='4K side-by-side' if a.packed else '5.7K dual-file')
    if not a.packed:
        report.update(sensor_window=[3040, 3040], sensor_crop_origin=[80, 80])
    serial, offset = get(1), get(5)
    require(isinstance(offset, bytes), 'missing legacy V1 lens offset')
    a.rig = hashlib.sha256(serial + b'\x00' + offset).hexdigest() if isinstance(serial, bytes) and serial else None
    a.raw, a.offset, a.ac_bias, a.report = r0[3], offset, ac_bias, report
    return a


def save_profile(reference, motion, output):
    from prepare_fit import derive_profile

    require(reference.rig and reference.rig == motion.rig,
            'calibration recordings must have the same camera serial and embedded optical profile')
    profile = derive_profile(reference, motion)
    output.mkdir(parents=True, exist_ok=False)
    with (output / 'profile.json').open('x', encoding='utf-8') as file:
        json.dump(profile, file, indent=2, allow_nan=False)
        file.write('\n')
    print('Wrote local camera profile:', output / 'profile.json')


def prepare_pair(a, work, profile_path):
    from prepare_fit import make, validate

    require(not any(os.path.lexists(work / name) for name in OUT),
            'work already contains preparation outputs; use a fresh work directory')
    profile = json.loads(profile_path.read_text(encoding='utf-8')) if profile_path else None
    if profile_path:
        require(isinstance(profile, dict) and profile.get('version') in (1, 2)
                and a.rig and profile.get('rig') == a.rig,
                'profile belongs to a different camera or optical configuration, or has an unsupported version')
    work.mkdir(parents=True, exist_ok=True)
    report = a.report
    with tempfile.TemporaryDirectory(prefix='.prepare-', dir=work) as tmp:
        dest = Path(tmp)
        make(a, dest, profile)
        validate(dest, a.frames, a.packed)
        (dest / 'prepare.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        published = []
        try:
            for name in OUT:
                path = work / name
                os.link(dest / name, path)  # no overwrite even if a second process raced
                published.append(path)
        except OSError:
            for path in published:
                path.unlink()
            raise
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lens00', type=Path, required=True)
    parser.add_argument('--lens10', type=Path, help='the _10 companion for a 5.7K recording')
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--fps', type=Fraction, required=True)
    parser.add_argument('--frames', type=int, required=True)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--calibrate', action='store_true')
    parser.add_argument('--motion-lens00', type=Path)
    parser.add_argument('--motion-lens10', type=Path)
    parser.add_argument('--motion-frames', type=int)
    args = parser.parse_args()
    work = args.work.expanduser().resolve()
    reference = inspect_pair(args.lens00, args.lens10, args.fps, args.frames)
    if args.calibrate:
        require(args.profile is None, 'choose either calibration or profile reuse')
        motion = reference
        if any(x is not None for x in (args.motion_lens00, args.motion_lens10, args.motion_frames)):
            require(args.motion_lens00 is not None and args.motion_frames is not None,
                    'supply the motion _00 file and frame count, plus _10 for a 5.7K pair')
            motion = inspect_pair(args.motion_lens00, args.motion_lens10, args.fps, args.motion_frames)
        save_profile(reference, motion, work)
    else:
        require(all(x is None for x in (args.motion_lens00, args.motion_lens10, args.motion_frames)),
                'motion inputs require --calibrate')
        prepare_pair(reference, work, args.profile.expanduser() if args.profile else None)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, ArithmeticError, ImportError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, 'stderr', None)
        if isinstance(detail, bytes):
            detail = detail.decode('utf-8', errors='replace').strip()[-1200:]
        sys.exit(f'prepare: {exc}' + (f'\n{detail}' if detail else ''))
