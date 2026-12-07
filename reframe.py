#!/usr/bin/env python3
"""Project a tagged, stitched 360 master into an ordinary 1080×1920 MP4."""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction

from audio import audio_copy_window, audio_window, mux_review_audio, review_audio, verify_review_audio
from prepare import tool

import numpy as np
from scipy.interpolate import PchipInterpolator

W, H = 1080, 1920
DEFAULTS = (0., 10., 0., 76.)
COLUMNS = ('time', 'yaw', 'pitch', 'roll', 'hfov')


@dataclass
class Master:
    width: int
    height: int
    fps: Fraction
    frames: int
    audio_codecs: tuple[str, ...]

    @property
    def duration(self):
        return self.frames / self.fps


def probe(path):
    command = ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f'FFprobe could not read {path}: {result.stderr.strip()}')
    return json.loads(result.stdout)


def spherical(stream):
    return [s for s in stream.get('side_data_list', []) if s.get('side_data_type') == 'Spherical Mapping']


def read_master(path):
    if not path.is_file():
        raise ValueError(f'No master file: {path}')
    data = probe(path)
    streams = data['streams']
    video = [s for s in streams if s['codec_type'] == 'video' and not s.get('disposition', {}).get('attached_pic')]
    if len(video) != 1:
        raise ValueError('Master must have exactly one video stream, excluding cover art')
    v = video[0]
    width, height = v['width'], v['height']
    if width != 2 * height or not 0 < width < 32767 or v.get('sample_aspect_ratio') not in (None, 'N/A', '1:1'):
        raise ValueError('Master must be square-pixel 2:1 equirectangular within the OpenCV size limit')
    if not any(s.get('projection') == 'equirectangular' for s in spherical(v)):
        raise ValueError('No full equirectangular tag detected; use the tagged 360 master, not encoded.mp4 or an untagged export')
    if any(s.get('rotation', 0) for s in v.get('side_data_list', [])):
        raise ValueError('Master must have no display rotation')
    try:
        fps = Fraction(v['avg_frame_rate'])
        count = int(v['nb_frames'])
        tb = Fraction(v['time_base'])
        duration = int(v['duration_ts']) * tb
        zero_based = int(v['start_pts']) == 0 and Fraction(data['format']['start_time']) == 0
    except (KeyError, ValueError, ZeroDivisionError):
        raise ValueError('Master must have a known frame count, frame rate, duration and start time') from None
    if fps <= 0 or count < 1 or Fraction(v['r_frame_rate']) != fps or abs(duration - count / fps) > tb:
        raise ValueError('Master timing is not consistent with a constant frame rate')
    if not zero_based:
        raise ValueError('Master video and container must start at timestamp zero (as workflow masters do)')
    audio_codecs = tuple(s.get('codec_name', '') for s in streams if s['codec_type'] == 'audio')
    return Master(width, height, fps, count, audio_codecs)


def seconds(text):
    # Parse decimal CLI/CSV times exactly, before snapping to native frame boundaries.
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError):
        raise ValueError(f'Invalid time {text!r}; use seconds, e.g. 13.5') from None


def checked_angles(values):
    try:
        yaw, pitch, roll, hfov = map(float, values)
    except (TypeError, ValueError):
        raise ValueError('Camera angles must be numbers') from None
    if not all(map(math.isfinite, (yaw, pitch, roll, hfov))):
        raise ValueError('Camera angles must be finite')
    if not -90 <= pitch <= 90 or not 1 <= hfov <= 150:
        raise ValueError('Pitch must be in [-90, 90] and horizontal FOV in [1, 150] degrees')
    return yaw, pitch, roll, hfov


def read_path(path, duration):
    times, rows = [], []
    with path.open(encoding='utf-8-sig', newline='') as file:
        reader = csv.reader(file, strict=True)
        if tuple(x.strip() for x in next(reader, ())) != COLUMNS:
            raise ValueError('CSV header must be time,yaw,pitch,roll,hfov')
        for row in reader:
            if not row or all(not x.strip() for x in row):
                continue
            try:
                if len(row) != 5:
                    raise ValueError('expected five values')
                t = seconds(row[0])
                if not 0 <= t <= duration or (times and t <= times[-1]):
                    raise ValueError('time must be within master duration and strictly increasing')
                rows.append(checked_angles(row[1:]))
                times.append(t)
            except ValueError as exc:
                raise ValueError(f'{path.name}:{reader.line_num}: {exc}') from None
    if not rows:
        raise ValueError('Camera path is empty')
    key = np.array(rows, dtype=float)
    knots = np.array([float(t) for t in times])
    if len(key) == 1:
        return lambda ts: np.broadcast_to(key[0], ts.shape + (4,)), 1
    curve = PchipInterpolator(knots, key, axis=0)
    return lambda ts: curve(np.clip(ts, knots[0], knots[-1])), len(key)


def frame_angles(evaluate, first, stop, fps):
    return evaluate(np.arange(first, stop, dtype=np.float64) * (fps.denominator / fps.numerator))


class Projector:
    def __init__(self, width, height):
        self.width, self.height = width, height
        # Camera coordinates: +x right, +y down, +z forward.
        yy, xx = np.mgrid[0:H, 0:W].astype('f')
        self.x, self.y = xx + .5 - W / 2, yy + .5 - H / 2
        self.previous = None

    def maps(self, yaw, pitch, roll, hfov):
        # Cache the base ray map when only longitude changes, and the entire
        # map for a static shot. Undo image roll before tilting the camera ray.
        roll = math.remainder(roll, 360.)
        geometry = (pitch, roll, hfov)
        if geometry != self.previous:
            scale = np.tan(np.deg2rad(hfov / 2)) * 2 / W
            x, y = self.x * scale, self.y * scale
            if roll:
                c, s = np.cos(np.deg2rad(roll)), np.sin(np.deg2rad(roll))
                x, y = c * x + s * y, -s * x + c * y
            c, s = np.cos(np.deg2rad(pitch)), np.sin(np.deg2rad(pitch))
            z, y = c - s * y, s + c * y
            self.mx = ((np.arctan2(x, z) / (2 * np.pi) + .5) * self.width - .5).astype('f')
            self.my = ((np.arctan2(y, np.hypot(x, z)) / np.pi + .5) * self.height - .5).astype('f')
            # Longitude wraps. Latitude clamps at the poles (never sample the other pole).
            np.clip(self.my, 0, self.height - 1, out=self.my)
            self.previous, self.yaw = geometry, None
        yaw = math.remainder(yaw, 360.)
        if yaw != self.yaw:
            self.shifted = (self.mx + yaw * (self.width / 360)).astype('f') if yaw else self.mx
            self.yaw = yaw
        return self.shifted, self.my


def render(source, output, master, first, stop, angles, adjust_review_audio=False):
    import cv2 as cv

    count = stop - first
    fps = str(master.fps)
    ffmpeg = [tool('ffmpeg'), '-nostdin', '-hide_banner', '-v', 'error']
    # Trim by source frame ordinal to avoid a rounding error on an NTSC seek boundary.
    decode = ffmpeg + ['-noautorotate', '-i', str(source), '-map', '0:V:0', '-an', '-sn', '-dn',
                       '-vf', f'trim=start_frame={first}:end_frame={stop}', '-frames:v', str(count),
                       '-fps_mode', 'passthrough', '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-']
    encode = ffmpeg + ['-n', '-f', 'rawvideo', '-pixel_format', 'bgr24', '-video_size', f'{W}x{H}',
                       '-framerate', fps, '-i', 'pipe:0']
    start, end = first / master.fps, stop / master.fps
    audio_filters = []
    audio_output = []
    if master.audio_codecs:
        if set(master.audio_codecs) == {'aac'} and not adjust_review_audio:
            encode += [*audio_copy_window(start, end), '-i', str(source)]
            audio_output = ['-map', '1:a', '-c:a', 'copy', '-use_editlist', '1']
        else:
            encode += ['-i', str(source)]
            for track in range(len(master.audio_codecs)):
                chain = (review_audio(source, track, start, end) if adjust_review_audio
                         else audio_window(start, end))
                audio_filters.append(chain)
                audio_output += ['-map', f'1:a:{track}', f'-filter:a:{track}', chain]
            audio_output += ['-c:a', 'aac', '-b:a', '192k']
    encode += ['-map', '0:v:0', *audio_output, '-c:v', 'libx264', '-preset', 'fast', '-crf', '17', '-pix_fmt', 'yuv420p',
               '-map_metadata', '-1', '-map_chapters', '-1', '-movflags', '+faststart']
    projector = Projector(master.width, master.height)
    size = master.width * master.height * 3
    # Publish only on success; hard link rejects an output created during the render.
    # The temporary file is on the same filesystem as the destination.
    with tempfile.TemporaryDirectory(prefix='.reframe-', dir=output.parent) as td:
        staged = Path(td) / 'portrait.mp4'
        children = []
        try:
            src = subprocess.Popen(decode, stdout=subprocess.PIPE)
            children.append(src)
            dst = subprocess.Popen(encode + [str(staged)], stdin=subprocess.PIPE)
            children.append(dst)
            for angle in angles:
                raw = src.stdout.read(size)
                if len(raw) != size:
                    raise RuntimeError('Decoder ended before all requested video frames were read')
                im = np.frombuffer(raw, np.uint8).reshape(master.height, master.width, 3)
                mx, my = projector.maps(*angle)
                frame = cv.remap(im, mx, my, cv.INTER_LINEAR, borderMode=cv.BORDER_WRAP)
                dst.stdin.write(memoryview(frame).cast('B'))
            dst.stdin.close()
            if dst.wait() or src.wait():
                raise RuntimeError('FFmpeg failed to encode or decode the portrait')
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait()
        streams = probe(staged)['streams']
        audio_count = sum(s['codec_type'] == 'audio' for s in streams)
        if adjust_review_audio and audio_count == len(audio_filters):
            mux_review_audio(staged, source, audio_filters, faststart=True)
        video = [s for s in streams if s['codec_type'] == 'video']
        if len(video) != 1 or (video[0]['width'], video[0]['height']) != (W, H) or spherical(video[0]):
            raise RuntimeError('Output verification failed: wrong geometry or unexpected spherical tag')
        if Fraction(video[0]['avg_frame_rate']) != master.fps or int(video[0]['nb_frames']) != count:
            raise RuntimeError('Output verification failed: wrong frame rate or frame count')
        if adjust_review_audio:
            verify_review_audio(staged, audio_count)
        os.link(staged, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('master', type=Path, help='tagged 2:1 equirectangular master')
    parser.add_argument('-o', '--output', type=Path, help='new .mp4 path (default: MASTER_STEM - Portrait.mp4 beside master)')
    parser.add_argument('--path', type=Path, help='smooth camera CSV, mutually exclusive with static angles')
    for name, default in zip(COLUMNS[1:], DEFAULTS):
        parser.add_argument(f'--{name}', type=float, help=f'static {name} in degrees (default: {default:g})')
    parser.add_argument('--start', help='inclusive start in source seconds (default: 0)')
    parser.add_argument('--end', help='exclusive end in source seconds (default: end of master)')
    parser.add_argument('--review-audio', action='store_true',
                        help='measure audio and attenuate loud tracks for review')
    parser.add_argument('--dry-run', action='store_true', help='probe, validate, and calculate camera motion; do not decode or write media')
    args = parser.parse_args()
    try:
        source = args.master.expanduser().absolute()
        output = args.output.expanduser().absolute() if args.output else source.with_name(f'{source.stem} - Portrait.mp4')
        if output.suffix.lower() != '.mp4' or not output.parent.is_dir():
            raise ValueError('Output must be an .mp4 in an existing directory')
        if os.path.lexists(output):
            raise ValueError(f'Refusing to overwrite: {output}')
        if not shutil.which('ffprobe') or (not args.dry_run and not shutil.which('ffmpeg')):
            raise ValueError('FFprobe (and FFmpeg for rendering) must be on PATH')
        master = read_master(source)
        start = seconds(args.start) if args.start is not None else Fraction(0)
        end = seconds(args.end) if args.end is not None else master.duration
        if not 0 <= start < end <= master.duration:
            raise ValueError(f'Range must satisfy 0 <= start < end <= source duration ({float(master.duration):.9f}s)')
        first, stop = math.ceil(start * master.fps), math.ceil(end * master.fps)
        if first == stop:
            raise ValueError('Range includes no source frames')
        static = tuple(getattr(args, k) for k in COLUMNS[1:])
        if args.path is not None:
            if any(a is not None for a in static):
                raise ValueError('--path cannot be combined with --yaw, --pitch, --roll or --hfov')
            evaluate, keys = read_path(args.path.expanduser(), master.duration)
            mode = f'{keys} keyframe(s), shape-preserving cubic interpolation'
        else:
            angle = checked_angles([d if a is None else a for a, d in zip(static, DEFAULTS)])
            evaluate = lambda ts: np.broadcast_to(angle, ts.shape + (4,))
            mode = 'static'
        angles = frame_angles(evaluate, first, stop, master.fps)
        count = stop - first
        print(f'Master: {master.width}x{master.height}, tagged equirectangular, {master.frames} frames, '
              f'{len(master.audio_codecs)} audio track(s)')
        print(f'Portrait: {W}x{H} @ {master.fps} fps; source frames [{first}, {stop}), {count} frames, {float(count / master.fps):.6f}s')
        print(f'Camera: {mode}; degrees (yaw / pitch / roll / hfov; yaw/roll interpolated as written)')
        print(f'  Source seconds [{float(first / master.fps):.9f}, {float(stop / master.fps):.9f})')
        for i, k in enumerate(COLUMNS[1:]):
            seq = angles[:, i]
            peak = np.max(np.abs(np.diff(seq))) * float(master.fps) if count > 1 else 0
            print(f'  {k:5}: {seq[0]:9.3f} -> {seq[-1]:9.3f}; range [{seq.min():.3f}, {seq.max():.3f}]; peak {peak:.3f} deg/s')
        print(f'Output: {output}', flush=True)
        if args.dry_run:
            print('Dry run complete: no frames decoded, no files written.')
        else:
            render(source, output, master, first, stop, angles, args.review_audio)
            print('Portrait written and video dimensions, frame count, and frame rate verified.')
    except (ValueError, OSError, RuntimeError, csv.Error, KeyError) as exc:
        parser.exit(1, f'reframe: {exc}\n')
    except KeyboardInterrupt:
        parser.exit(130, 'reframe: cancelled\n')


if __name__ == '__main__':
    main()
