"""Measure decoded true peak and apply constant gain to review audio."""
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

from prepare import tool

AAC_INPUT_TARGET_DBTP = -3.0
AAC_OUTPUT_LIMIT_DBTP = -1.0


def audio_window(start, stop):
    start_seconds = f'{float(start):.12f}'
    stop_seconds = f'{float(stop):.12f}'
    return f'atrim=start={start_seconds}:end={stop_seconds},asetpts=PTS-({start_seconds})/TB'


def audio_copy_window(start, stop):
    # Input seek keeps AAC packets before the cut. The MP4 edit list keeps
    # that preroll available to the decoder and starts playback at the cut.
    return ['-ss', f'{float(start):.12f}', '-t', f'{float(stop - start):.12f}']


def true_peak(source, track, filters=None):
    measure = 'ebur128=framelog=verbose:peak=true'
    result = subprocess.run([
        tool('ffmpeg'), '-nostdin', '-hide_banner', '-nostats', '-v', 'info',
        '-i', str(source), '-map', f'0:a:{track}',
        '-af', f'{filters},{measure}' if filters else measure, '-f', 'null', '-',
    ], check=True, capture_output=True, text=True)
    peaks = re.findall(r'True peak:\s+Peak:\s+(\S+)\s+dBFS', result.stderr)
    if not peaks:
        raise ValueError('cannot measure decoded audio true peak')
    peak = float(peaks[-1])
    if math.isnan(peak) or peak == math.inf:
        raise ValueError('decoded audio has a nonfinite peak')
    return peak


def review_audio(source, track, start, stop):
    window = audio_window(start, stop)
    peak = true_peak(source, track, window)
    # Reserve headroom for AAC encoding. A constant gain preserves transients
    # and relative levels, including any existing stereo balance.
    gain = min(0., AAC_INPUT_TARGET_DBTP - peak)
    if gain < 0:
        print(f'Audio track {track + 1}: {peak:+.1f} dBTP input, applying {gain:.1f} dB gain', flush=True)
        return f'{window},volume={gain:.1f}dB'
    return window


def verify_review_audio(source, track_count):
    for track in range(track_count):
        peak = true_peak(source, track)
        if peak > AAC_OUTPUT_LIMIT_DBTP:
            raise ValueError(f'encoded audio track {track + 1} exceeds {AAC_OUTPUT_LIMIT_DBTP:.1f} dBTP: {peak:+.1f} dBTP')
        print(f'Audio track {track + 1}: verified {peak:+.1f} dBTP', flush=True)


def mux_review_audio(video, source, filters, faststart=False):
    if not filters:
        return
    # AAC can overshoot beyond the input headroom. Retry audio only from the
    # source window so video stays bit-identical and audio incurs one encode.
    with tempfile.TemporaryDirectory(prefix='.review-audio-', dir=video.parent) as directory:
        current = video
        for attempt in range(3):
            peaks = [true_peak(current, track) for track in range(len(filters))]
            if all(peak <= AAC_OUTPUT_LIMIT_DBTP for peak in peaks):
                if current != video:
                    os.replace(current, video)
                return
            if attempt == 2:
                raise ValueError('review AAC exceeds the decoded true-peak limit after retrying')
            filters = [f'{chain},volume={AAC_INPUT_TARGET_DBTP - peak:.1f}dB'
                       if peak > AAC_OUTPUT_LIMIT_DBTP else chain for chain, peak in zip(filters, peaks)]
            print('AAC exceeded review headroom. Re-encoding audio while copying video.', flush=True)
            retry = Path(directory) / f'retry-{attempt}.mp4'
            command = [tool('ffmpeg'), '-nostdin', '-hide_banner', '-v', 'error', '-i', str(current),
                       '-i', str(source), '-map', '0:v:0', '-c:v', 'copy']
            for track, chain in enumerate(filters):
                command += ['-map', f'1:a:{track}', f'-filter:a:{track}', chain]
            command += ['-c:a', 'aac', '-b:a', '192k', '-map_metadata', '-1', '-map_chapters', '-1']
            if faststart:
                command += ['-movflags', '+faststart']
            subprocess.run(command + [str(retry)], check=True)
            current = retry
