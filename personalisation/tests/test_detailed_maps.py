import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import prepare_detailed_maps


class RangeResponse(io.BytesIO):
    status = 206

    def __init__(self, data, offset):
        super().__init__(data[offset:])
        self.headers = {'Content-Range': f'bytes {offset}-{len(data) - 1}/{len(data)}'}


class DownloadResumeTests(unittest.TestCase):
    def setUp(self):
        self.data = b'PAR1' + bytes(range(256)) * 1000 + b'PAR1'
        self.resource = {'name': 'sample.parquet', 'url': 'https://example.org/edition/sample.parquet', 'size_bytes': len(self.data)}
        disk = patch('prepare_detailed_maps.shutil.disk_usage', return_value=SimpleNamespace(free=100 * 2**30))
        disk.start()
        self.addCleanup(disk.stop)

    def partial_download(self, directory, data):
        partial = directory / 'sample.parquet.part'
        partial.write_bytes(data)
        partial.with_suffix('.part.json').write_text(json.dumps({**self.resource, 'validator': None}))
        return partial

    def test_resume_without_etag_checks_overlap_and_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            offset = 100000
            self.partial_download(directory, self.data[:offset])

            def open_range(request, timeout):
                self.assertEqual(request.get_header('Range'), f'bytes={offset - 65536}-')
                self.assertIsNone(request.get_header('If-range'))
                return RangeResponse(self.data, offset - 65536)

            with patch('urllib.request.urlopen', side_effect=open_range):
                prepare_detailed_maps.download(self.resource, directory)
            self.assertEqual((directory / 'sample.parquet').read_bytes(), self.data)
            receipt = json.loads((directory / 'sample.parquet.download.json').read_text())
            self.assertEqual(receipt['sha256'], hashlib.sha256(self.data).hexdigest())

    def test_changed_overlap_never_appends_to_partial_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            existing = self.data[:100000]
            partial = self.partial_download(directory, existing)
            changed = b'PAR1' + b'X' * (len(self.data) - 8) + b'PAR1'
            with patch('urllib.request.urlopen', return_value=RangeResponse(changed, 100000 - 65536)):
                with self.assertRaisesRegex(ValueError, 'raccord'):
                    prepare_detailed_maps.download(self.resource, directory)
            self.assertEqual(partial.read_bytes(), existing)
            self.assertFalse((directory / 'sample.parquet').exists())

    def test_completed_partial_finishes_without_another_request(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.partial_download(directory, self.data)
            with patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected HTTP request')):
                prepare_detailed_maps.download(self.resource, directory)
            self.assertEqual((directory / 'sample.parquet').read_bytes(), self.data)


if __name__ == '__main__':
    unittest.main()
