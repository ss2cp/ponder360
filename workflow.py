#!/usr/bin/env python3
"""Pair and process synchronized legacy dual-INSV recordings."""
import argparse
import csv
from collections import defaultdict
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import subprocess
import sys

from prepare import FPS, require, tool

ROOT = Path(__file__).resolve().parent


def streams(path):
    return json.loads(subprocess.check_output([
        tool('ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(path),
    ]))['streams']


def group(source):
    pairs = defaultdict(lambda: defaultdict(list))
    for path in source.rglob('*'):
        if path.suffix.lower() != '.insv' or not path.is_file():
            continue
        name = re.fullmatch(r'(VID_\d{8}_\d{6})_(00|10)_(\d+)', path.stem, re.I)
        if name:
            pairs[(path.parent, f'{name[1].upper()}_{name[3]}')][name[2]].append(path.absolute())
        else:
            print('Skipped unrecognized:', path, file=sys.stderr)
    return pairs


def lens_spec(lens00, lens10):
    def video_spec(tracks):
        video = [track for track in tracks if track['codec_type'] == 'video']
        require(len(video) == 1, 'expected one video track per lens')
        track = video[0]
        require(track['codec_name'] == 'h264', 'expected H.264 video')
        return (track['width'], track['height'], Fraction(track['r_frame_rate']),
                int(track['nb_frames']), Fraction(track['start_time']), Fraction(track['duration']))

    primary, secondary = streams(lens00), streams(lens10)
    spec = video_spec(primary)
    require(spec == video_spec(secondary), 'lens geometry, frame rate, frame count or timing mismatch')
    require(spec[:3] == (2880, 2880, FPS) and spec[4] == 0,
            'expected two zero-start 2880×2880 feeds at 30000/1001 fps')
    audio = next((track for track in primary if track['codec_type'] == 'audio'), None)
    require(audio and audio['codec_name'] == 'aac' and abs(Fraction(audio['start_time'])) < Fraction(1, 20),
            'primary lens needs a near-zero-start AAC track')
    return spec[3], spec[5]


def scan(source, selection):
    require(source.is_dir(), 'source must be a folder')
    candidates = []
    for (folder, name), pair in sorted(group(source).items()):
        if selection and name != selection.upper():
            continue
        if any(len(pair[lens]) != 1 for lens in ('00', '10')):
            print('Unpaired or ambiguous:', folder, name, file=sys.stderr)
            continue
        lenses = pair['00'][0], pair['10'][0]
        try:
            count, duration = lens_spec(*lenses)
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            print('Rejected:', name, error, file=sys.stderr)
            continue
        print(f'{name}: {count} frames @ {FPS}, {float(duration):.6f} s, {folder}', flush=True)
        candidates.append((name, *lenses, count))
    require(candidates, 'no usable synchronized dual-INSV pairs')
    return candidates


def single(pairs):
    require(len(pairs) == 1, 'choose one take with --select or use a folder with one complete pair')
    return pairs[0]


def gravity_csv(source, output, count):
    with source.open() as file:
        rows = list(csv.reader(file))[1:]
    require(len(rows) == count, 'gravity/frame count mismatch')
    values = [[float(value) for value in row] for row in rows]
    require(all(len(row) == 3 and math.isclose(sum(value * value for value in row), 1, abs_tol=.01)
                for row in values), 'invalid gravity vectors')
    output.write_text(''.join(' '.join(map(str, row)) + '\n' for row in values))


def verify(output, source, count):
    video = next(track for track in streams(output) if track['codec_type'] == 'video')
    require((video['width'], video['height'], int(video['nb_frames']), Fraction(video['r_frame_rate']))
            == (5760, 2880, count, FPS), 'unexpected master geometry or frame timing')
    require(any(side.get('projection') == 'equirectangular' for side in video.get('side_data_list', [])),
            'equirectangular tag missing')

    def audio_hash(path):
        return subprocess.check_output([
            tool('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(path),
            '-map', '0:a:0', '-f', 'hash', '-',
        ]).strip()

    require(audio_hash(output) == audio_hash(source), 'decoded audio differs from the primary source')
    print('Verified projection, frame count, frame rate, and source audio', flush=True)


def render(name, lens00, lens10, count, output):
    ffmpeg = tool('ffmpeg')
    binary = ROOT / 'bin/stitch'
    if not binary.is_file():
        subprocess.run(['bash', str(ROOT / 'build.sh')], check=True)
    encoded = output / 'encoded.mp4'
    stitch = [str(binary), '5760', '2880', str(count), str(lens10), str(lens00),
              str(output / 'partner.txt'), str(output / 'gravity.txt'), str(output / 'lens.txt')]
    encode = [ffmpeg, '-nostdin', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
              '-s', '5760x2880', '-r', str(FPS), '-i', '-', '-i', str(lens00),
              '-map', '0:v:0', '-map', '1:a:0', '-map_metadata', '-1', '-map_chapters', '-1',
              '-c:a', 'copy', '-vf', 'scale=out_color_matrix=bt709:out_range=limited,format=yuv420p',
              '-color_primaries', 'bt709', '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
              '-c:v', 'hevc_videotoolbox', '-b:v', '95M', '-tag:v', 'hvc1', '-n', str(encoded)]
    with subprocess.Popen(stitch, stdout=subprocess.PIPE) as process:
        try:
            subprocess.run(encode, stdin=process.stdout, check=True)
        finally:
            process.stdout.close()
        require(process.wait() == 0, 'stitcher did not finish')
    master = output / f'{name} - 5.7K full 360.mp4'
    subprocess.run([sys.executable, str(ROOT / 'tag.py'), str(encoded), str(master)], check=True)
    verify(master, lens00, count)
    print('Master:', master)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='folder with original INSV files')
    parser.add_argument('--select', help='take name, e.g. VID_YYYYMMDD_HHMMSS_NNN')
    parser.add_argument('--output', type=Path, help='new output folder')
    parser.add_argument('--profile', type=Path, help='local profile.json created with --calibrate')
    parser.add_argument('--motion-source', type=Path, help='optional second source folder for gyro calibration')
    parser.add_argument('--motion-select', help='take name within --motion-source (or within source)')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--prepare-only', action='store_true', help='write numeric calibration outputs')
    mode.add_argument('--calibrate', action='store_true', help='create a reusable local camera profile')
    mode.add_argument('--render', action='store_true', help='write a stitched 5.7K master')
    args = parser.parse_args()
    operations = args.render or args.prepare_only or args.calibrate
    require(not operations or args.output, 'supply a new --output folder')
    require(not args.profile or (args.render or args.prepare_only), '--profile requires --prepare-only or --render')
    require(args.calibrate or not (args.motion_source or args.motion_select), 'motion inputs require --calibrate')
    candidates = scan(args.source.expanduser(), args.select)
    if not operations:
        return
    name, lens00, lens10, count = single(candidates)
    output = args.output.expanduser().absolute()
    require(not output.exists() and not output.is_symlink(), 'output folder already exists')
    cmd = [sys.executable, str(ROOT / 'prepare.py'), '--lens00', str(lens00), '--lens10', str(lens10),
           '--work', str(output), '--fps', str(FPS), '--frames', str(count)]
    if args.calibrate:
        cmd.append('--calibrate')
        if args.motion_source or args.motion_select:
            _, m00, m10, motion_count = single(scan((args.motion_source or args.source).expanduser(), args.motion_select))
            cmd += ['--motion-lens00', str(m00), '--motion-lens10', str(m10), '--motion-frames', str(motion_count)]
        subprocess.run(cmd, check=True)
        return
    if args.profile:
        cmd += ['--profile', str(args.profile.expanduser())]
    output.mkdir(parents=True, exist_ok=False)
    subprocess.run(cmd, check=True)
    gravity_csv(output / 'down.csv', output / 'gravity.txt', count)
    if args.render:
        render(name, lens00, lens10, count, output)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f'workflow: {Path(error.cmd[0]).name} exited with status {error.returncode}')
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f'workflow: {error}')
