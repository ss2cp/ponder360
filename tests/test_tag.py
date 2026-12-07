import struct
from pathlib import Path
import tempfile
import unittest

from tag import box, tag


def movie_metadata(codec=b'hvc1'):
    sample = box(b'stsd', b'\0\0\0\0\0\0\0\1' + box(codec, b''))
    for kind in (b'stbl', b'minf', b'mdia', b'trak', b'moov'):
        sample = box(kind, sample)
    return sample


class TagTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.source = Path(directory) / 'encoded.mp4'
        self.output = Path(directory) / 'master.mp4'

    def test_extended_media_box_keeps_original_sample_offsets(self):
        media = struct.pack('>I4sQ', 1, b'mdat', 20) + b'data'
        self.source.write_bytes(media + movie_metadata())
        tag(self.source, self.output)
        result = self.output.read_bytes()
        self.assertEqual(result[:len(media)], media)
        self.assertIn(b'sv3d', result[len(media):])
        self.assertIn(b'equi', result[len(media):])

    def test_tags_only_trailing_moov_and_leaves_no_partial_output(self):
        self.source.write_bytes(movie_metadata() + box(b'mdat', b'data'))
        with self.assertRaisesRegex(ValueError, 'trailing moov'):
            tag(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_tags_avc1_preview(self):
        self.source.write_bytes(box(b'mdat', b'data') + movie_metadata(b'avc1'))
        tag(self.source, self.output)
        self.assertIn(b'avc1', self.output.read_bytes())
        self.assertIn(b'equi', self.output.read_bytes())

    def test_rejects_truncated_media_box(self):
        self.source.write_bytes(box(b'mdat', b'data')[:-1])
        with self.assertRaisesRegex(ValueError, 'invalid MP4 box size'):
            tag(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_keeps_already_present_output(self):
        self.source.write_bytes(box(b'mdat', b'data') + movie_metadata())
        self.output.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            tag(self.source, self.output)
        self.assertEqual(self.output.read_bytes(), b'existing')
