import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import fix_detail_discovery as correction


class Response(io.BytesIO):
    status = 206
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


class DiscoveryFixTests(unittest.TestCase):
    def test_removes_archive_from_recursive_discovery_and_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            target, stage = base / 'live', base / 'stage'
            (target / 'detail').mkdir(parents=True)
            (stage / 'upgrade-assets').mkdir(parents=True)
            archive = b'PMTiles' + bytes(120)
            (target / 'detail/france-detail.pmtiles').write_bytes(archive)
            profile = {'vector_url':'/france-topo/detail/france-detail.pmtiles'}
            manifest = {'archive':{'size_bytes':len(archive)}, 'assets':{'detail-profile.json':{'sha256':'old'}}}
            for p in [target / 'detail-profile.json', stage / 'detail-profile.json', stage / 'upgrade-assets/detail-profile.json']:
                p.write_text(json.dumps(profile))
            for p in [target / 'detail/installed.json', stage / 'upgrade-manifest.json']:
                p.write_text(json.dumps(manifest))
            def remote(request, timeout):
                if isinstance(request, str):
                    # Mirror Nomad's recursive suffix discovery.
                    sources = {p.stem:{} for p in target.rglob('*.pmtiles')}
                    return Response(json.dumps({'sources':sources}).encode())
                return Response(archive)
            with patch.object(correction.os, 'geteuid', return_value=0), patch.object(correction.urllib.request, 'urlopen', side_effect=remote), patch.object(correction, 'atomic_json', side_effect=lambda p,d: p.write_text(json.dumps(d)) if str(p) != '/var/tmp/nomad-map-discovery-fix.json' else None):
                correction.fix(target, stage)
            self.assertEqual(list(target.rglob('*.pmtiles')), [])
            self.assertEqual((target / 'detail/france-detail.bin').read_bytes(), archive)
            self.assertEqual(json.loads((target / 'detail-profile.json').read_text())['vector_url'], '/france-topo/detail/france-detail.bin')
            self.assertEqual((target / 'detail/installed.json').read_text(), (stage / 'upgrade-manifest.json').read_text())
