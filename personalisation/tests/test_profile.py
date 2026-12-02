import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import migration
import installer


class ProfileTests(unittest.TestCase):
    def test_archives_reject_path_escape_before_extraction(self):
        with tempfile.TemporaryDirectory() as temp:
            for name in ['../../outside', '/etc/nomad-test']:
                file = Path(temp) / 'test.tar'
                with tarfile.open(file, 'w') as archive:
                    entry = tarfile.TarInfo(name)
                    archive.addfile(entry)
                with self.assertRaises(ValueError): migration.validate_members(file)

    def test_archives_reject_symlinks_leading_outside(self):
        with tempfile.TemporaryDirectory() as temp:
            for target in ['../outside', '/etc']:
                file = Path(temp) / 'test.tar'
                with tarfile.open(file, 'w') as archive:
                    entry = tarfile.TarInfo('storage/link')
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = target
                    archive.addfile(entry)
                with self.assertRaises(ValueError): migration.validate_members(file)

    def test_regular_files_and_internal_symlinks_remain_supported(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'test.tar'
            with tarfile.open(file, 'w') as archive:
                entry = tarfile.TarInfo('storage/sample.txt')
                entry.size = 5
                archive.addfile(entry, io.BytesIO(b'hello'))
                link = tarfile.TarInfo('storage/alias')
                link.type = tarfile.SYMTYPE
                link.linkname = 'sample.txt'
                archive.addfile(link)
            migration.validate_members(file)

    def test_mysql_runtime_socket_is_excluded_from_restoration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ['mysql/mysql.sock', './mysql/mysql.sock']:
                archive_path = root / 'backup.tar'
                with tarfile.open(archive_path, 'w') as archive:
                    link = tarfile.TarInfo(name)
                    link.type = tarfile.SYMTYPE
                    link.linkname = '/var/run/mysqld/mysqld.sock'
                    archive.addfile(link)
                    data = tarfile.TarInfo('mysql/database.txt')
                    data.size = 5
                    archive.addfile(data, io.BytesIO(b'hello'))
                migration.validate_members(archive_path)
                output = root / ('dotted' if name.startswith('./') else 'plain')
                output.mkdir()
                migration.run('tar', *migration.MYSQL_SOCKET_EXCLUDES, '-xpf', str(archive_path), '-C', str(output))
                self.assertFalse((output / 'mysql/mysql.sock').is_symlink())
                self.assertEqual((output / 'mysql/database.txt').read_bytes(), b'hello')

    def test_archive_rejects_children_under_mysql_runtime_socket(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'backup.tar'
            with tarfile.open(path, 'w') as archive:
                archive.addfile(tarfile.TarInfo('mysql/mysql.sock/escape'))
            with self.assertRaises(ValueError):
                migration.validate_members(path)

    def test_path_relocation_preserves_non_local_urls(self):
        result = migration.relocate({'Binds': ['/old/storage:/data'], 'url': 'https://publisher.example/document.pdf'}, '/old', '/new')
        self.assertEqual(result['Binds'], ['/new/storage:/data'])
        self.assertEqual(result['url'], 'https://publisher.example/document.pdf')

    def test_private_files_not_overwritten_and_restricted(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'private.json'
            migration.private_json(file, {'test': True})
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError): migration.private_json(file, {})
            self.assertEqual(json.loads(file.read_text()), {'test': True})

    @patch("installer.shutil.disk_usage")
    def test_download_only_installs_verified_bytes(self, usage):
        from types import SimpleNamespace
        usage.return_value = SimpleNamespace(free=100 * 2**30)
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'content.zim'
            data = b'test bytes'
            digest = hashlib.sha256(data).hexdigest()
            with patch('urllib.request.urlopen', return_value=io.BytesIO(data)):
                installer.download('https://example.org/a.zim', file, digest, len(data))
            self.assertEqual(file.read_bytes(), data)
            # Une nouvelle exécution ne télécharge pas un fichier déjà vérifié.
            with patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected network')):
                installer.download('https://example.org/a.zim', file, digest, len(data))
            broken = Path(temp) / 'broken.zim'
            with patch('urllib.request.urlopen', return_value=io.BytesIO(b'wrong')):
                with self.assertRaises(ValueError): installer.download('https://example.org/b.zim', broken, digest, len(data))
            self.assertFalse(broken.exists())

    def test_manifests_record_exact_selected_contents(self):
        profile = SCRIPTS.parent
        zim = json.loads((profile / 'manifestes/zim-fr.json').read_text())
        pdf = json.loads((profile / 'manifestes/fonds-pdf-fr.json').read_text())
        kolibri = json.loads((profile / 'manifestes/kolibri-fr.json').read_text())
        self.assertEqual(len(zim), 8)
        self.assertEqual(len(pdf['sources']), 15)
        self.assertEqual(sum(c['resources'] for c in kolibri['imports']), 4318)
        self.assertTrue(kolibri['authentication_required'])
        for document in pdf['sources']:
            self.assertTrue((profile / 'fonds-pdf/site/docs' / document['theme'] / (document['slug'] + '.html')).exists())

    def test_new_compose_generates_private_secrets_and_keeps_storage_portable(self):
        template = {'services': {'admin': {'environment': {'APP_KEY':'replaceme','DB_PASSWORD':'replaceme'}, 'volumes':[{'type':'bind','source':'/opt/project-nomad/storage','target':'/app/storage'}]}, 'mysql': {'environment': {'MYSQL_PASSWORD':'replaceme','MYSQL_ROOT_PASSWORD':'replaceme'}}, 'updater': {}}}
        with tempfile.TemporaryDirectory() as temp, patch('installer.subprocess.check_output', return_value=json.dumps(template)):
            root = Path(temp) / 'new-installation'
            installer.configure_compose(root, 'nomad-fr:test', 'nomad.local', False)
            value = json.loads((root / 'compose.yml').read_text())
            self.assertEqual(value['services']['admin']['image'], 'nomad-fr:test')
            self.assertEqual(value['services']['admin']['environment']['DB_PASSWORD'], value['services']['mysql']['environment']['MYSQL_PASSWORD'])
            self.assertNotEqual(value['services']['admin']['environment']['APP_KEY'], 'replaceme')
            self.assertEqual(value['services']['admin']['volumes'][0]['source'], str(root / 'storage'))
            self.assertNotIn('updater', value['services'])
            self.assertEqual((root / 'compose.yml').stat().st_mode & 0o777, 0o600)

    def test_update_keeps_unrelated_assets_and_existing_secrets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'compose.yml').write_text('previous compose')
            (root / 'compose.override.yml').write_text('previous override')
            template = {'services': {'admin': {'environment': {'APP_KEY':'test-original'}, 'volumes':[
                {'type':'bind','source':str(root/'storage/ui-fr/home-old.js'),'target':'/app/public/assets/home-old.js'},
                {'type':'bind','source':str(root/'storage/custom-asset.js'),'target':'/app/public/assets/custom.js'}
            ]}}}
            with patch('installer.subprocess.check_output', return_value=json.dumps(template)):
                installer.configure_compose(root, 'nomad-fr:test', 'nomad.local', True)
            value = json.loads((root/'compose.yml').read_text())
            self.assertEqual(value['services']['admin']['environment']['APP_KEY'], 'test-original')
            self.assertEqual([v['target'] for v in value['services']['admin']['volumes']], ['/app/public/assets/custom.js'])
            self.assertTrue(list(root.glob('compose.avant-profil-fr-*.json')))
            self.assertTrue(list(root.glob('compose.override.avant-profil-fr-*')))

    def test_restore_refuses_nonempty_destination(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            bundle = base / 'bundle'
            bundle.mkdir()
            root = base / 'existing'
            root.mkdir()
            valuable = root / 'keep.txt'
            valuable.write_text('keep')
            migration.private_json(bundle / 'manifest.json', {'format': 1, 'architecture': migration.platform.machine(), 'containers': []})
            with self.assertRaises(ValueError): migration.restore_installation(root, bundle, None, None)
            self.assertEqual(valuable.read_text(), 'keep')

    def test_export_restarts_running_containers_when_archive_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / 'nomad'
            root.mkdir()
            (root / 'compose.yml').write_text('test')
            bundle = base / 'backup'
            container = {'Name': '/nomad_admin', 'Id': 'admin-id', 'Image': 'sha256:123', 'State': {'Running': True}, 'Mounts': [], 'Config': {'Labels': {}}}
            calls = []
            def fake_json(*args):
                return [container] if args[0] == 'inspect' else [{'Size': 10}]
            def fake_run(*args, capture=False):
                calls.append(args)
                if args[:3] == ('docker', 'ps', '-aq'): return 'admin-id'
                if args[:2] == ('docker', 'compose'): return json.dumps({'services': {'admin': {'container_name': 'nomad_admin'}}})
                if args[:2] == ('docker', 'save'):
                    Path(args[3]).write_bytes(b'image')
                if args[0] == 'tar': raise RuntimeError('simulated interrupted archive')
            with patch.object(migration, 'docker_json', side_effect=fake_json), patch.object(migration, 'run', side_effect=fake_run):
                with self.assertRaises(RuntimeError): migration.export_installation(root, bundle)
            self.assertIn(('docker', 'start', 'admin-id'), calls)


if __name__ == '__main__': unittest.main()
