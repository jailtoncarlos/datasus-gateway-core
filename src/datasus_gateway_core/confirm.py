"""Comando de confirmação: compara um lote local com o FTP oficial, sem publicá-lo."""

import argparse
import json
from pathlib import Path

from datasus_gateway_core.errors import GatewayError
from datasus_gateway_core.provenance import OFFICIAL_HOSTS
from datasus_gateway_core.sources import datasus_sources
from datasus_gateway_core.storage import FileCache


def main(argv: list[str] | None = None) -> int:
    """Confere o lote e devolve 0 somente quando todos os arquivos estão confirmados."""
    parser = argparse.ArgumentParser(description='Conferir lote com FTP oficial antes da Gold.')
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--host', default='ftp.datasus.gov.br')
    parser.add_argument('--directory', required=True)
    parser.add_argument('--max-bytes', type=int, required=True)
    args = parser.parse_args(argv)
    if Path(args.manifest).name != args.manifest or args.manifest in {'', '.', '..'}:
        parser.error('Nome de manifesto inválido.')
    if args.host not in OFFICIAL_HOSTS:
        parser.error('O host não é um FTP oficial do DATASUS; escreva-o exatamente, em minúsculas e sem porta.')
    try:
        records = json.loads((args.cache / args.manifest).read_text())
        parts = {record['source']['filename']: record['part'] for record in records}
        sources = datasus_sources(args.host, args.directory, mode='oficial')
        batch = FileCache(args.cache, sources, max_bytes=args.max_bytes).confirm_batch(args.manifest, parts.get)
        print(
            'Lote confirmado com o FTP oficial.'
            if batch.confirmed
            else 'Lote divergente: Gold bloqueada; revisar espelho.'
        )
        return 0 if batch.confirmed else 1
    except (GatewayError, OSError, ValueError, KeyError, TypeError):
        # Não imprime exceções arbitrárias que poderiam conter URL/credencial/dados.
        print('Confirmação não concluída; Gold permanece bloqueada.')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
