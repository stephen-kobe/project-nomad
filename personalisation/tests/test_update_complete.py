import contextlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from update_complete import database_records, restoration_document
from migration import ensure_map_readiness


class UpdateChecks(unittest.TestCase):
    def test_legacy_map_installation_gets_activation_without_changing_map_bytes(self):
        import json
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            maps = root / 'storage/maps/france-topo'
            (maps / 'detail').mkdir(parents=True)
            (maps / 'dem').mkdir()
            (maps / 'topo.js').write_text('topography')
            (maps / 'detail/france-detail.bin').write_bytes(b'PMTiles')
            (maps / 'detail/installed.json').write_text(json.dumps({'archive': {'size_bytes': 7}}))
            self.assertTrue(ensure_map_readiness(root))
            self.assertTrue(json.loads((maps / 'profile.json').read_text())['ready'])
            self.assertEqual((maps / 'detail/france-detail.bin').read_bytes(), b'PMTiles')
            self.assertFalse(ensure_map_readiness(root))

    def test_incomplete_maps_are_not_activated(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertFalse(ensure_map_readiness(root))
            self.assertFalse((root / 'storage/maps/france-topo/profile.json').exists())

    def test_inventory_survives_added_column_but_detects_a_lost_item(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'homebox.db'
            with contextlib.closing(sqlite3.connect(path)) as con:
                con.execute('CREATE TABLE items (id INTEGER, name TEXT, updated_at TEXT)')
                con.execute("INSERT INTO items VALUES (1, 'Sac de randonnée', 'avant')")
                con.commit()
                before = database_records(path)
                con.execute('ALTER TABLE items ADD COLUMN new_field TEXT')
                con.execute("UPDATE items SET updated_at='après'")
                con.commit()
                self.assertEqual(database_records(path, before), before)
                con.execute('DELETE FROM items')
                con.commit()
                self.assertNotEqual(database_records(path, before), before)

    def test_a_missing_account_table_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'homebox.db'
            with contextlib.closing(sqlite3.connect(path)) as con:
                con.execute('CREATE TABLE users (id INTEGER, password TEXT)')
                con.execute("INSERT INTO users VALUES (1, 'hash-original')")
                con.commit()
                before = database_records(path)
                con.execute('DROP TABLE users')
                con.commit()
                with self.assertRaisesRegex(RuntimeError, 'Table'):
                    database_records(path, before)

    def test_document_uses_current_backup_and_does_not_claim_a_full_restore_test(self):
        doc = restoration_document(Path('/var/backups/nomad/nomad-test'),
            {'zim_files': 44, 'english_zim_files': 35}, {'packages': [{}], 'total_bytes': 120000000})
        self.assertIn("SAUVEGARDE='/var/backups/nomad/nomad-test'", doc)
        self.assertIn('prerequis-offline/installer-hors-ligne.sh', doc)
        self.assertIn('images.tar', doc)
        self.assertIn('ne prétend pas avoir restauré intégralement', doc)
        self.assertNotIn('nomad-20261201-175020', doc)


if __name__ == '__main__':
    unittest.main()
