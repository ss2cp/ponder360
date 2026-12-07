#!/usr/bin/env python3
"""Scan and stitch original ONE X single-file and dual-file recordings."""
import argparse
import csv
from collections import defaultdict
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

from audio import audio_copy_window, mux_review_audio, review_audio, verify_review_audio
from prepare import DUAL_DIMENSIONS, FPS, PACKED_DIMENSIONS, require, tool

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
        require(len(video) == 1, 'expected one video track per file')
        track = video[0]
        require(track['codec_name'] == 'h264', 'expected H.264 video')
        return (track['width'], track['height'], Fraction(track['r_frame_rate']),
                int(track['nb_frames']), Fraction(track['start_time']), Fraction(track['duration']))

    primary = streams(lens00)
    spec = video_spec(primary)
    require(spec[2] == FPS and spec[4] == 0, 'expected zero-start video at 30000/1001 fps')
    if lens10:
        require(spec[:2] == DUAL_DIMENSIONS and spec == video_spec(streams(lens10)),
                'expected matched 2880×2880 feeds with identical frame timing')
    else:
        require(spec[:2] != DUAL_DIMENSIONS, 'missing _10 companion for this 5.7K take')
        require(spec[:2] == PACKED_DIMENSIONS, 'expected single-file 3840×1920 ONE X footage')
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
        if len(pair['00']) != 1 or len(pair['10']) > 1:
            problems = [f'ambiguous _{lens}' for lens in ('00', '10') if len(pair[lens]) > 1]
            if not pair['00']:
                problems.append('missing _00')
            print(f'{name}: {", ".join(problems)} in {folder}', file=sys.stderr)
            continue
        lenses = pair['00'][0], next(iter(pair['10']), None)
        try:
            count, duration = lens_spec(*lenses)
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
            print('Rejected:', name, error, file=sys.stderr)
            continue
        layout = '5.7K dual-file' if lenses[1] else '4K single-file'
        print(f'{name}: {layout}, {count} frames @ {FPS}, {float(duration):.6f} s, {folder}', flush=True)
        candidates.append((name, *lenses, count))
    require(candidates, 'no usable ONE X recordings')
    return candidates


def single(pairs):
    require(len(pairs) == 1, 'choose one take with --select or use a folder with one recording')
    return pairs[0]


def gravity_csv(source, output, count, first=0, stop=None):
    with source.open() as file:
        rows = list(csv.reader(file))[1:]
    require(len(rows) == count, 'gravity/frame count mismatch')
    values = [[float(value) for value in row] for row in rows]
    require(all(len(row) == 3 and math.isclose(sum(value * value for value in row), 1, abs_tol=.01)
                for row in values), 'invalid gravity vectors')
    output.write_text(''.join(' '.join(map(str, row)) + '\n' for row in values[first:stop]))


def verify(output, source, count, width, preview, adjust_review_audio=False):
    tracks = streams(output)
    video = next(track for track in tracks if track['codec_type'] == 'video')
    require((video['width'], video['height'], int(video['nb_frames']), Fraction(video['r_frame_rate']))
            == (width, width // 2, count, FPS), 'unexpected master geometry or frame timing')
    require(any(side.get('projection') == 'equirectangular' for side in video.get('side_data_list', [])),
            'equirectangular tag missing')

    if preview:
        audio = [track for track in tracks if track['codec_type'] == 'audio']
        require(len(audio) == 1 and audio[0]['codec_name'] == 'aac', 'preview AAC track missing')
        if adjust_review_audio:
            verify_review_audio(output, 1)
        print('Verified preview projection, frame count and frame rate', flush=True)
        return

    def audio_hash(path):
        return subprocess.check_output([
            tool('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(path),
            '-map', '0:a:0', '-f', 'hash', '-',
        ]).strip()

    require(audio_hash(output) == audio_hash(source), 'decoded audio differs from the primary source')
    print('Verified projection, frame count, frame rate, and source audio', flush=True)


def render(name, lens00, lens10, output, first, stop, width, preview, adjust_review_audio=False):
    ffmpeg = tool('ffmpeg')
    binary = ROOT / 'bin/stitch'
    if not binary.is_file() or binary.stat().st_mtime < (ROOT / 'stitch.cpp').stat().st_mtime:
        subprocess.run(['bash', str(ROOT / 'build.sh')], check=True)
    count = stop - first
    height = width // 2
    # Seek between native frames. The accurate seek discards the preceding
    # frame and starts at `first`, even with NTSC timestamp rounding.
    seek = max(0, (Fraction(first) - Fraction(1, 2)) / FPS)
    stitch = [str(binary), str(width), str(height), str(count), str(lens10 or lens00), str(lens00),
              str(output / 'partner.txt'), str(output / 'gravity.txt'), str(output / 'lens.txt'),
              f'{float(seek):.12f}', ffmpeg]
    if lens10 is None:
        stitch.append('packed')
    audio_input = []
    audio = ['-c:a', 'copy']
    if preview:
        start, end = first / FPS, stop / FPS
        if adjust_review_audio:
            filters = review_audio(lens00, 0, start, end)
            audio = ['-af', filters, '-c:a', 'aac', '-b:a', '192k']
        else:
            audio_input = audio_copy_window(start, end)
            audio += ['-use_editlist', '1']
    if not preview and lens10:
        video = ['-c:v', 'hevc_videotoolbox', '-b:v', '95M', '-tag:v', 'hvc1']
    else:
        video = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-threads:v', '3', '-tag:v', 'avc1']
        if not preview:
            video += ['-maxrate', '50M', '-bufsize', '100M']
    encoded = output / 'encoded.mp4'
    encode = [ffmpeg, '-nostdin', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
              '-s', f'{width}x{height}', '-r', str(FPS), '-i', '-', *audio_input, '-i', str(lens00),
              '-map', '0:v:0', '-map', '1:a:0', '-map_metadata', '-1', '-map_chapters', '-1',
              *audio, '-vf', 'scale=out_color_matrix=bt709:out_range=limited,format=yuv420p',
              '-color_primaries', 'bt709', '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_range', 'tv',
              *video, '-n', str(encoded)]
    with subprocess.Popen(stitch, stdout=subprocess.PIPE) as process:
        try:
            subprocess.run(encode, stdin=process.stdout, check=True)
        finally:
            process.stdout.close()
        require(process.wait() == 0, 'stitcher did not finish')
    if preview and adjust_review_audio:
        mux_review_audio(encoded, lens00, [filters])
    resolution = '5.7K' if lens10 else '4K'
    label = f'preview {first}-{stop-1}' if preview else f'{resolution} full 360'
    master = output / f'{name} - {label}.mp4'
    # Hold the finished name back until tag, frame and audio checks pass.
    tagged = output / '.tagged.mp4'
    try:
        subprocess.run([sys.executable, str(ROOT / 'tag.py'), str(encoded), str(tagged)], check=True)
        verify(tagged, lens00, count, width, preview, adjust_review_audio)
        os.link(tagged, master)
    finally:
        tagged.unlink(missing_ok=True)
    print('Preview:' if preview else 'Master:', master)


def preview_range(total, first, length):
    first = 0 if first is None else first
    require(0 <= first < total, 'preview start frame must be inside the recording')
    length = min(360, total - first) if length is None else length
    require(1 <= length <= total - first, 'preview frame count exceeds the available range')
    return first, first + length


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
    mode.add_argument('--render', action='store_true', help='write a stitched full-resolution master')
    mode.add_argument('--preview', action='store_true', help='render a tagged 1440×720 excerpt')
    parser.add_argument('--start-frame', type=int, help='zero-based first preview frame (default: 0)')
    parser.add_argument('--frames', type=int, help='preview frame count (default: up to 360)')
    parser.add_argument('--review-audio', action='store_true',
                        help='measure preview audio and attenuate loud tracks for review')
    args = parser.parse_args()
    operations = args.render or args.prepare_only or args.calibrate or args.preview
    require(not operations or args.output, 'supply a new --output folder')
    require(not args.profile or (args.render or args.prepare_only or args.preview),
            '--profile requires --prepare-only, --preview or --render')
    require(args.preview or (args.start_frame is None and args.frames is None), 'frame ranges require --preview')
    require(args.preview or not args.review_audio, '--review-audio requires --preview')
    require(args.calibrate or not (args.motion_source or args.motion_select), 'motion inputs require --calibrate')
    candidates = scan(args.source.expanduser(), args.select)
    if not operations:
        return
    name, lens00, lens10, count = single(candidates)
    first, stop = preview_range(count, args.start_frame, args.frames) if args.preview else (0, count)
    output = args.output.expanduser().absolute()
    require(not output.exists() and not output.is_symlink(), 'output folder already exists')
    cmd = [sys.executable, str(ROOT / 'prepare.py'), '--lens00', str(lens00),
           '--work', str(output), '--fps', str(FPS), '--frames', str(count)]
    if lens10:
        cmd += ['--lens10', str(lens10)]
    if args.calibrate:
        cmd.append('--calibrate')
        if args.motion_source or args.motion_select:
            _, m00, m10, motion_count = single(scan((args.motion_source or args.source).expanduser(), args.motion_select))
            cmd += ['--motion-lens00', str(m00), '--motion-frames', str(motion_count)]
            if m10:
                cmd += ['--motion-lens10', str(m10)]
        subprocess.run(cmd, check=True)
        return
    if args.profile:
        cmd += ['--profile', str(args.profile.expanduser())]
    output.mkdir(parents=True, exist_ok=False)
    subprocess.run(cmd, check=True)
    gravity_csv(output / 'down.csv', output / 'gravity.txt', count, first, stop)
    if args.preview or args.render:
        if args.preview:
            print(f'Preview source frames [{first}, {stop})', flush=True)
        master_width = 5760 if lens10 else PACKED_DIMENSIONS[0]
        render(name, lens00, lens10, output, first, stop, 1440 if args.preview else master_width, args.preview,
               args.review_audio)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f'workflow: {Path(error.cmd[0]).name} exited with status {error.returncode}')
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f'workflow: {error}')
