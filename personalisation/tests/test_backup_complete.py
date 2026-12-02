import contextlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from backup_complete import verify_contents

class BackupTests(unittest.TestCase):
    def bundle(self,base,omit_map=False):
        bundle=base/'backup';bundle.mkdir()
        (bundle/'manifest.json').write_text(json.dumps({'containers':[{'Name':'/nomad_admin'}]}))
        files={'compose.yml':b'{}','mysql/ibdata1':b'mysql',
               'storage/maps/france-topo/detail-profile.json':b'{}',
               'storage/maps/france-topo/detail/installed.json':json.dumps({'archive':{'size_bytes':7},'total_terrain_tiles':1}).encode(),
               'storage/maps/france-topo/dem/14/1/1.webp':b'RIFF',
               'storage/zim/wikipedia_en_test.zim':b'zim'}
        if not omit_map:files['storage/maps/france-topo/detail/france-detail.bin']=b'PMTiles'
        for name in ['storage/homebox/homebox.db','storage/kolibri-gen2/db.sqlite3']:
            path=base/Path(name).name
            with contextlib.closing(sqlite3.connect(path)) as con:
                con.execute('CREATE TABLE users (id INTEGER)');con.execute('INSERT INTO users VALUES (1)');con.commit()
            files[name]=path.read_bytes()
        with tarfile.open(bundle/'donnees.tar','w') as archive:
            for name,data in files.items():
                item=tarfile.TarInfo('./'+name);item.size=len(data);archive.addfile(item,io.BytesIO(data))
        return bundle
    def test_snapshot_contains_maps_content_and_valid_account_databases(self):
        with tempfile.TemporaryDirectory() as temporary:
            result=verify_contents(self.bundle(Path(temporary)))
            self.assertEqual(result['terrain_tiles'],1)
            self.assertEqual(result['zim_files'],1)
            self.assertEqual(result['english_zim_files'],1)
            self.assertEqual(result['database_tables']['storage/homebox/homebox.db']['users'],1)
    def test_missing_national_map_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError,'Fichiers essentiels'):
                verify_contents(self.bundle(Path(temporary),omit_map=True))
