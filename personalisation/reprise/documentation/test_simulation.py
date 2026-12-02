import hashlib
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import platform
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('simulation',BASE/'simulation-restauration.py')
sim=importlib.util.module_from_spec(spec);spec.loader.exec_module(sim)
HELPER=BASE.parents[1]/'scripts/migration.py'

class SimulationTests(unittest.TestCase):
    def fixture(self,base):
        bundle=base/'backup';bundle.mkdir()
        (bundle/'migration.py').write_bytes(HELPER.read_bytes())
        src='/opt/project-nomad';tag='nomad-fr-migration:test'
        compose={'name':'project-nomad','services':{'admin':{'image':tag,'container_name':'nomad_admin','volumes':[{'type':'bind','source':src+'/storage','target':'/app/storage'}]}}}
        containers=[{'Name':'/nomad_admin','Image':'sha256:test','State':{'Running':True}}, {'Name':'/nomad_homebox','Image':'sha256:test','State':{'Running':True},'Config':{'Image':'old'},'HostConfig':{'Binds':[src+'/storage/homebox:/data']}}]
        payloads={'compose.yml':json.dumps(compose).encode(),'mysql/ibdata1':b'cold database','storage/zim/wikipedia_en_test.zim':b'content','storage/maps/france-topo/detail/france-detail.bin':b'PMTiles','storage/maps/france-topo/dem/14/1/1.webp':b'RIFF'}
        profile=json.dumps({'vector_url':'/france-topo/detail/france-detail.bin'}).encode()
        payloads['storage/maps/france-topo/detail-profile.json']=profile
        payloads['storage/maps/france-topo/detail/installed.json']=json.dumps({'archive':{'sha256':hashlib.sha256(b'PMTiles').hexdigest(),'size_bytes':7},'assets':{'detail-profile.json':{'sha256':hashlib.sha256(profile).hexdigest()}},'total_terrain_tiles':1,'total_terrain_bytes':4}).encode()
        database_counts={}
        for name in ['storage/kolibri-gen2/db.sqlite3','storage/homebox/homebox.db']:
            path=base/Path(name).name
            with contextlib.closing(sqlite3.connect(path)) as con:
                con.execute('CREATE TABLE users (id INTEGER)');con.execute('INSERT INTO users VALUES (1)');con.commit()
            payloads[name]=path.read_bytes();database_counts[name]={'users':1}
        with tarfile.open(bundle/'donnees.tar','w') as archive:
            for name,data in payloads.items():
                item=tarfile.TarInfo('./'+name);item.size=len(data);archive.addfile(item,io.BytesIO(data))
        with tarfile.open(bundle/'images.tar','w') as archive:
            data=json.dumps([{'RepoTags':[tag]}]).encode();item=tarfile.TarInfo('manifest.json');item.size=len(data);archive.addfile(item,io.BytesIO(data))
        (bundle/'verification.json').write_text(json.dumps({'zim_files':1,'database_tables':database_counts}))
        (bundle/'manifest.json').write_text(json.dumps({'format':1,'architecture':platform.machine(),'source_root':src,'compose':compose,'containers':containers,'image_tags':{'sha256:test':tag},'checksums':{n:sim.digest(bundle/n) for n in ['images.tar','donnees.tar']}}))
        return bundle
    def test_document_command_runs_real_restore_with_isolated_extraction(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent=Path(temporary);bundle=self.fixture(parent);target=parent/'restored';helper=sim.load_helper(bundle)
            with patch.object(sim,'status'),patch('os.geteuid',return_value=0),patch('shutil.which',return_value='/usr/bin/docker'):
                result=sim.execute_restore(helper,bundle,target,(BASE/'RESTAURATION.md').read_text(),{},compose_check=False)
                verification=sim.verify_extraction(helper,bundle,target)
                refusals=sim.refusal_tests(helper,bundle,parent)
            self.assertEqual(result['managed_containers_simulated'],['nomad_homebox'])
            self.assertEqual(verification['database_counts']['storage/homebox/homebox.db']['users'],1)
            self.assertEqual(verification['terrain_tiles'],1)
            self.assertEqual(len(refusals),2)
            (target/'storage/zim/wikipedia_en_test.zim').write_bytes(b'broken-length')
            with patch.object(sim,'status'),self.assertRaisesRegex(ValueError,'Fichier extrait'):
                sim.verify_extraction(helper,bundle,target)
    def test_edited_restore_command_is_rejected(self):
        text=(BASE/'RESTAURATION.md').read_text().replace('--ancien-hote 192.168.1.228 --nouvel-hote','--ancien-hote 192.168.1.104 --nouvel-hote')
        with self.assertRaisesRegex(ValueError,'commande du document'):
            sim.command_from_document(text,Path('/backup'),Path('/isolated'),'192.168.1.229')

if __name__=='__main__':unittest.main()
