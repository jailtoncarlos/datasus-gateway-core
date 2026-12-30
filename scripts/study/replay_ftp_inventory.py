"""Reconfere listagens FTP arquivadas pela ANS sem abrir os arquivos de dados."""

import argparse
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from datasus_gateway_core.inventory import ListingEvidence, parse_ftp_listing


def replay(acquisitions: Path, objects: Path) -> dict[str, object]:
    """Confere hash, presença, URL e tamanho LIST contra SIZE dos originais registrados."""
    document = json.loads(acquisitions.read_text())
    checked = []
    for original in document['originals']:
        if original['protocol'] != 'ftp':
            continue
        digest = original['catalog_sha256']
        if len(digest) != 64 or any(char not in '0123456789abcdef' for char in digest):
            raise ValueError('Hash de catálogo inválido.')
        payload = (objects / (digest + '.txt')).read_bytes()
        directory, _, basename = original['url'].rpartition('/')
        if urlsplit(directory).scheme != 'ftp':
            raise ValueError('Origem do catálogo não é FTP.')
        evidence = ListingEvidence(directory + '/', 'list', payload)
        if evidence.sha256 != digest:
            raise ValueError('Hash de catálogo divergente.')
        entries = {entry.name: entry for entry in parse_ftp_listing(evidence)}
        entry = entries[unquote(basename)]
        if entry.kind != 'file' or entry.url != original['url']:
            raise ValueError('Identidade do arquivo divergente.')
        if entry.validators.size != original['remote_validators']['size'] or entry.validators.size != original['bytes']:
            raise ValueError('Tamanho LIST, SIZE e bytes registrados divergem.')
        checked.append(
            {
                'family': original['family'],
                'catalog_sha256': digest,
                'manifest_sha256': original['manifest_sha256'],
                'bytes': entry.validators.size,
                'entries': len(entries),
            }
        )
    return {
        'files': len(checked),
        'families': sorted({item['family'] for item in checked}),
        'catalogs': len({item['catalog_sha256'] for item in checked}),
        'bytes': sum(item['bytes'] for item in checked),
        'checked': checked,
    }


def main() -> None:
    """Executa a conferência sobre a evidência versionada e o armazenamento local."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('acquisitions', type=Path)
    parser.add_argument('objects', type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.acquisitions, args.objects), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
