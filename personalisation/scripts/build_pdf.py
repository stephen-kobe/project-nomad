#!/usr/bin/env python3
"""Construire le fonds ZIM depuis les PDF originaux vérifiés et les notices versionnées."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib
from libzim.writer import Creator, FileProvider, Hint, Item


class Entry(Item):
    def __init__(self, path, title, mime, file, article=False):
        super().__init__()
        self.path, self.title, self.mime, self.file, self.article = path, title, mime, file, article
    def get_path(self): return self.path
    def get_title(self): return self.title
    def get_mimetype(self): return self.mime
    def get_contentprovider(self): return FileProvider(self.file)
    def get_hints(self): return {Hint.FRONT_ARTICLE: self.article}


def icon():
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    pixels = b''.join(b'\0' + b'\0\x5a\x67' * 48 for _ in range(48))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 48, 48, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b'')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', type=Path)
    parser.add_argument('documents', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.profile / 'manifestes/fonds-pdf-fr.json').read_text())
    for source in manifest['sources']:
        file = args.documents / source['archive_path']
        if hashlib.sha256(file.read_bytes()).hexdigest() != source['sha256']:
            raise ValueError('Empreinte PDF incorrecte : ' + source['slug'])
    stage = args.output.with_suffix('.zim.part')
    stage.unlink(missing_ok=True)
    with Creator(stage).config_indexing(True, 'fra') as creator:
        creator.set_mainpath('index.html')
        site = args.profile / 'fonds-pdf/site'
        for file in sorted(site.rglob('*')):
            if not file.is_file(): continue
            relative = file.relative_to(site).as_posix()
            mime = {'.html': 'text/html', '.css': 'text/css', '.json': 'application/json', '.csv': 'text/csv'}[file.suffix]
            creator.add_item(Entry(relative, file.stem, mime, file, file.suffix == '.html'))
        for source in manifest['sources']:
            creator.add_item(Entry(source['archive_path'], source['title'], 'application/pdf', args.documents / source['archive_path']))
        for key, value in {'Name': 'nomad-fonds-pdf_fr_all', 'Title': 'Fonds PDF français : crises, autonomie, santé, jardinage et radio', 'Description': '15 PDF français avec sommaire, notices et sources.', 'Language': 'fra', 'Creator': 'Éditeurs indiqués dans les notices', 'Publisher': 'Bibliothèque locale NOMAD', 'Date': manifest['date'], 'Tags': 'reference;_category:reference;_pictures:yes;_videos:no;_details:yes'}.items():
            creator.add_metadata(key, value)
        creator.add_illustration(icon(), 48)
    stage.replace(args.output)
    print('Fonds PDF créé :', args.output.name)


if __name__ == '__main__': main()
