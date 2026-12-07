import csv
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from audio import audio_copy_window, audio_window, mux_review_audio, review_audio, true_peak, verify_review_audio
from workflow import gravity_csv, lens_spec, preview_range


class PreviewTest(unittest.TestCase):
    def test_input_layout_uses_geometry_before_reporting_a_missing_lens(self):
        def tracks(width, height):
            return [dict(codec_type='video', codec_name='h264', width=width, height=height,
                         r_frame_rate='30000/1001', nb_frames='10', start_time='0', duration='0.333667'),
                    dict(codec_type='audio', codec_name='aac', start_time='0')]

        with patch('workflow.streams', return_value=tracks(3840, 1920)):
            count, _ = lens_spec('primary.insv', None)
            self.assertEqual(count, 10)
            with self.assertRaisesRegex(ValueError, 'matched 2880'):
                lens_spec('primary.insv', 'companion.insv')
        with patch('workflow.streams', return_value=tracks(2880, 2880)):
            with self.assertRaisesRegex(ValueError, 'missing _10'):
                lens_spec('primary.insv', None)
            count, _ = lens_spec('primary.insv', 'companion.insv')
            self.assertEqual(count, 10)

    def test_frame_range_defaults_and_bounds(self):
        self.assertEqual(preview_range(900, None, None), (0, 360))
        self.assertEqual(preview_range(900, 800, None), (800, 900))
        self.assertEqual(preview_range(900, 899, 1), (899, 900))
        for first, length in [(-1, 1), (900, 1), (899, 2), (0, 0)]:
            with self.subTest(first=first, length=length), self.assertRaises(ValueError):
                preview_range(900, first, length)

    def test_gravity_rows_match_preview_range(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / 'down.csv'
        output = root / 'gravity.txt'
        with source.open('w', newline='') as file:
            csv.writer(file).writerows([('downX', 'downY', 'downZ'), (0, 1, 0), (1, 0, 0), (0, 0, 1)])
        gravity_csv(source, output, 3, 1, 3)
        self.assertEqual(output.read_text().splitlines(), ['1.0 0.0 0.0', '0.0 0.0 1.0'])
        with self.assertRaisesRegex(ValueError, 'count mismatch'):
            gravity_csv(source, output, 5, 1, 3)

    @unittest.skipUnless(Path('bin/stitch').is_file(), 'build the stitcher first')
    def test_stitcher_validates_gravity_before_opening_decoders(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lens = root / 'lens.txt'
        lens.write_text('1440 1440 1480 1\n' * 2)
        partner = root / 'partner.txt'
        partner.write_text('-1 0 0\n0 1 0\n0 0 -1\n')
        gravity = root / 'gravity.txt'
        gravity.write_text('0 1 0\n' * 2)
        decoder = root / 'ffmpeg'
        marker = root / 'decoder-was-run'
        decoder.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
        decoder.chmod(0o700)
        result = subprocess.run([
            'bin/stitch', '1440', '720', '1', 'unused', 'unused', str(partner), str(gravity),
            str(lens), '0', str(decoder),
        ], capture_output=True, text=True)
        self.assertEqual(result.returncode, 9)
        self.assertIn('extra rows', result.stderr)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(Path('bin/stitch').is_file() and shutil.which('ffmpeg'), 'requires the stitcher and FFmpeg')
    def test_accurate_seek_matches_frames_from_a_full_stitch(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lens = root / 'lens.txt'
        lens.write_text('1440 1440 1480 1\n' * 2)
        partner = root / 'partner.txt'
        partner.write_text('-1 0 0\n0 1 0\n0 0 -1\n')
        source = root / 'source.mp4'
        ffmpeg = shutil.which('ffmpeg')
        subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        'testsrc2=size=2880x2880:rate=30000/1001', '-frames:v', '5',
                        '-c:v', 'libx264', '-preset', 'ultrafast', str(source)], check=True)
        gravity = root / 'gravity.txt'

        def stitch(count, seek):
            gravity.write_text('0 1 0\n' * count)
            return subprocess.check_output([
                'bin/stitch', '144', '72', str(count), str(source), str(source),
                str(partner), str(gravity), str(lens), seek, ffmpeg,
            ], stderr=subprocess.PIPE)

        frame_bytes = 144 * 72 * 3
        full = stitch(5, '0')
        self.assertEqual(len(full), 5 * frame_bytes)
        self.assertNotEqual(full[frame_bytes:2 * frame_bytes], full[2 * frame_bytes:3 * frame_bytes])
        self.assertEqual(stitch(2, '0.050050000000'), full[2 * frame_bytes:4 * frame_bytes])

    @unittest.skipUnless(Path('bin/stitch').is_file() and shutil.which('ffmpeg'), 'requires the stitcher and FFmpeg')
    def test_packed_stitch_samples_each_half_in_original_lens_order(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lens, partner, gravity = (root / file for file in ('lens.txt', 'partner.txt', 'gravity.txt'))
        lens.write_text('959.5 959.5 980 1\n' * 2)
        partner.write_text('-1 0 0\n0 1 0\n0 0 -1\n')
        gravity.write_text('0 1 0\n')
        source = root / 'source.mp4'
        ffmpeg = shutil.which('ffmpeg')
        subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                        'color=red:size=1920x1920:rate=30000/1001', '-f', 'lavfi', '-i',
                        'color=blue:size=1920x1920:rate=30000/1001', '-filter_complex', 'hstack',
                        '-frames:v', '1', '-c:v', 'libx264', '-preset', 'ultrafast', str(source)], check=True)
        width, height = 144, 72
        raw = subprocess.check_output(['bin/stitch', str(width), str(height), '1', str(source), str(source),
                                       str(partner), str(gravity), str(lens), '0', ffmpeg, 'packed'],
                                      stderr=subprocess.PIPE)
        self.assertEqual(len(raw), width * height * 3)
        first = (height // 2) * width * 3
        center = first + (width // 2) * 3
        self.assertGreater(raw[first + 2], 200)
        self.assertLess(raw[first], 25)
        self.assertGreater(raw[center], 200)
        self.assertLess(raw[center + 2], 25)


class ReviewAudioTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'requires FFmpeg and FFprobe')
    def test_preview_audio_copy_preserves_aac_packets_after_seek(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source, clipped = root / 'source.mp4', root / 'clipped.mp4'
        ffmpeg = ['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error']
        subprocess.run(ffmpeg + [
            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=3', '-c:a', 'aac', str(source),
        ], check=True)
        start, end = Fraction('0.701'), Fraction('1.802')
        subprocess.run(ffmpeg + [*audio_copy_window(start, end), '-i', str(source),
                                  '-map', '0:a:0', '-c:a', 'copy', '-use_editlist', '1', str(clipped)], check=True)

        def packet_hashes(path):
            hashes = subprocess.check_output([
                'ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_packets',
                '-show_data_hash', 'sha256', '-show_entries', 'packet=data_hash', '-of', 'json', str(path),
            ], text=True)
            return [packet['data_hash'] for packet in json.loads(hashes)['packets']]

        original, excerpt = packet_hashes(source), packet_hashes(clipped)
        self.assertGreater(len(excerpt), 40)
        self.assertLess(len(excerpt), len(original))
        first = original.index(excerpt[0])
        self.assertGreater(first, 0)
        self.assertEqual(excerpt, original[first:first + len(excerpt)])

    def test_constant_gain_preserves_window_and_only_attenuates_loud_audio(self):
        start, end = Fraction(1001, 30000), Fraction(12012, 1000)
        window = audio_window(start, end)
        self.assertEqual(window, 'atrim=start=0.033366666667:end=12.012000000000,asetpts=PTS-(0.033366666667)/TB')
        with patch('audio.true_peak', side_effect=[2.5, -7, float('-inf')]):
            self.assertEqual(review_audio('source', 0, start, end), f'{window},volume=-5.5dB')
            self.assertEqual(review_audio('source', 0, start, end), window)
            self.assertEqual(review_audio('source', 0, start, end), window)
        with patch('audio.true_peak', return_value=-0.6), self.assertRaisesRegex(ValueError, 'exceeds'):
            verify_review_audio('encoded', 1)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'requires FFmpeg with an AAC encoder')
    def test_aac_retry_keeps_measured_headroom(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source, encoded = root / 'float.wav', root / 'review.mp4'
        ffmpeg = ['ffmpeg', '-nostdin', '-hide_banner', '-v', 'error']
        subprocess.run(ffmpeg + [
            '-f', 'lavfi', '-i', 'aevalsrc=1.35*sin(2*PI*440*t):s=48000:d=1', '-c:a', 'pcm_f32le', str(source),
        ], check=True)
        filters = review_audio(source, 0, Fraction(0), Fraction(1))
        subprocess.run(ffmpeg + [
            '-f', 'lavfi', '-i', 'color=red:size=32x32:r=25:d=1', '-i', str(source),
            '-c:v', 'libx264', '-c:a', 'aac', '-b:a', '192k', str(encoded),
        ], check=True)
        video_hash = ffmpeg + ['-i', str(encoded), '-map', '0:v:0', '-c:v', 'copy', '-f', 'hash', '-']
        original_video = subprocess.check_output(video_hash)
        self.assertGreater(true_peak(encoded, 0), -1)
        mux_review_audio(encoded, source, [filters])
        verify_review_audio(encoded, 1)
        self.assertEqual(original_video, subprocess.check_output(video_hash))
