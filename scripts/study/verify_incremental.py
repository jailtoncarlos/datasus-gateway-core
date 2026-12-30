"""Ensaio opt-in da aquisição incremental nas origens oficiais públicas (#54)."""

import argparse
import json
import os
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from datasus_gateway_core import (
    AcquisitionItem,
    FtpTransport,
    HttpClient,
    HttpPolicy,
    IncrementalAcquirer,
    IncrementalPolicy,
    RetryPolicy,
    datasus_sources,
    inventory_items,
)
from datasus_gateway_core.inventory import apache_inventory, ftp_inventory
from datasus_gateway_core.object_storage import LocalStorage

ANS_PATH = '/FTP/PDA/operadoras_de_plano_de_saude_ativas/'
ANS_HOST = 'dadosabertos.ans.gov.br'
FTP_ANS_HOST = 'ftp.dadosabertos.ans.gov.br'
NAME = 'Relatorio_cadop.csv'
CNES_DIR = '/dissemin/publicos/CNES/200508_/Dados/ST'
CNES_NAME = 'STPR0801.dbc'
VIGITEL = 'https://svs.aids.gov.br/daent/cgdnt/vigitel/vigitel-2006-2024-peso-rake-csv.zip'
SIDRA = 'https://servicodados.ibge.gov.br/api/v3/agregados/6579/periodos/2024/variaveis/9324?localidades=N1%5Ball%5D'
RETRY = RetryPolicy(attempts=2, refusal_backoff=1, silence_backoff=1)


def client(url: str) -> HttpClient:
    """Cliente público para apenas a origem pedida, sem cache de resposta."""
    parsed = urlsplit(url)
    return HttpClient(HttpPolicy((f'{parsed.scheme}://{parsed.netloc}',), read_timeout=60, attempts=2, cache_entries=0))


def run(acquirer: IncrementalAcquirer, item: AcquisitionItem, count: int = 2) -> dict[str, Any]:
    """Adquire, revalida e verifica o replay fixado sem expor o conteúdo."""
    observations = []
    for _ in range(count):
        receipt = acquirer.acquire('publico', [item])
        result = receipt.results[0]
        if not receipt.complete or result.observation is None:
            observations.append(
                {
                    'state': result.state,
                    'error': result.error,
                    'bytes': result.failed_bytes,
                    'calls': result.failed_calls,
                    'http_requests': result.failed_http_requests,
                    'ftp_sessions': result.failed_ftp_sessions,
                }
            )
            break
        ob = result.observation
        replay = acquirer.replay('publico')
        assert replay.receipt.edition_id == receipt.edition_id and replay.receipt == receipt
        observations.append(
            {
                'state': result.state,
                'edition_id': receipt.edition_id,
                'sha256': ob.original.sha256,
                'size': ob.original.byte_size,
                'source': ob.original.url,
                'validators': ob.original.to_json().get('validators'),
                'confirmed': ob.original.confirmation_valid,
                'verification': list(ob.verification),
                'object_created': ob.object_created,
                'bytes': ob.transferred_bytes,
                'calls': ob.calls,
                'http_requests': ob.http_requests,
                'ftp_sessions': ob.ftp_sessions,
                'seconds': round(ob.elapsed_seconds, 3),
                'offline_replay': True,
            }
        )
    return {
        'observations': observations,
        'complete': len(observations) == count and all('sha256' in entry for entry in observations),
    }


def main() -> None:
    """Executa casos independentes e preserva relatório mesmo se uma fonte falhar."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--case', action='append', help='Executar apenas o caso indicado, repetível.')
    args = parser.parse_args()
    # DNS temporário opcional, limitado ao hostname público original e preservando TLS/SNI.
    resolve = socket.getaddrinfo
    ans_ip = os.environ.get('ANS_INCREMENTAL_HTTPS_ADDRESS')
    if ans_ip:

        def resolve_ans(host: str, *args_: Any, **kwargs: Any) -> Any:  # noqa: ANN401 — assinatura socket variável
            return resolve(ans_ip if host == ANS_HOST else host, *args_, **kwargs)

        socket.getaddrinfo = resolve_ans
    with tempfile.TemporaryDirectory(prefix='incremental-real-') as directory:
        root = Path(directory)
        storage = LocalStorage(root / 'objects')

        def engine(source: str, transport: Any, limit: int, *, work: str = 'work') -> IncrementalAcquirer:  # noqa: ANN401
            return IncrementalAcquirer(
                storage, root / work, source, transport, policy=IncrementalPolicy(max_bytes=limit)
            )

        def ans_ftp() -> dict[str, Any]:
            ftp = FtpTransport(
                FTP_ANS_HOST,
                ANS_PATH,
                timeout=40,
                retry=RETRY,
                connection_address=os.environ.get('ANS_INCREMENTAL_FTP_ADDRESS'),
            )
            page = ftp_inventory(ftp, '*.csv', formats=('list',))
            item = inventory_items(page, [NAME])[0]
            return {'listing_sha256': page.evidence[0].sha256, **run(engine('ans-ftp', ftp, 1024**2), item)}

        def ans_http() -> dict[str, Any]:
            url = f'https://{ANS_HOST}{ANS_PATH}'
            with client(url) as http:
                page = apache_inventory(http, url, '*.csv')
                item = inventory_items(page, [NAME])[0]
                return {'listing_sha256': page.evidence[0].sha256, **run(engine('ans-https', http, 1024**2), item)}

        def datasus() -> dict[str, Any]:
            official = datasus_sources('ftp.datasus.gov.br', CNES_DIR, mode='oficial', timeout=45, retry=RETRY)
            item = AcquisitionItem(key=CNES_NAME, name=CNES_NAME, url=official.official.url(CNES_NAME))
            first = run(engine('datasus-cnes', official, 2 * 1024**2), item)
            mirror = datasus_sources('ftp.datasus.gov.br', CNES_DIR, mode='espelho', timeout=45, retry=RETRY)
            second = run(engine('datasus-cnes', mirror, 2 * 1024**2, work='work-cold-mirror'), item)
            return {
                'official': first,
                'mirror': second,
                'cold_workdir': True,
                'complete': first['complete'] and second['complete'],
            }

        def datasus_collection() -> dict[str, Any]:
            """Confere uma coleção real de dois originais em cada origem homogênea."""
            names = ('STPR0801.dbc', 'STPR0802.dbc')
            reports = {}
            for mode in ('oficial', 'espelho'):
                sources = datasus_sources('ftp.datasus.gov.br', CNES_DIR, mode=mode, timeout=45, retry=RETRY)
                items = [AcquisitionItem(key=name, name=name, url=sources.official.url(name)) for name in names]
                acquirer = engine('datasus-collection', sources, 2 * 1024**2, work=f'work-{mode}-collection')
                receipt = acquirer.acquire('publico', items)
                if receipt.complete:
                    assert acquirer.replay('publico').receipt == receipt
                reports[mode] = {
                    'complete': receipt.complete,
                    'edition_id': receipt.edition_id,
                    'metrics': receipt.metrics,
                    'observations': [
                        {
                            'file': result.key,
                            'state': result.state,
                            'sha256': result.observation.original.sha256,
                            'size': result.observation.original.byte_size,
                            'origin': result.observation.original.origin,
                            'confirmed': result.observation.original.confirmation_valid,
                        }
                        if result.observation is not None
                        else {'file': result.key, 'state': result.state, 'error': result.error}
                        for result in receipt.results
                    ],
                }
            complete = (
                all(report['complete'] for report in reports.values())
                and (reports['oficial']['edition_id'] == reports['espelho']['edition_id'])
                and all(
                    observation['origin'] == mode and observation['confirmed']
                    for mode, report in reports.items()
                    for observation in report['observations']
                )
            )
            return {'complete': complete, 'cold_workdir': True, **reports}

        def zip_member() -> dict[str, Any]:
            ftp = FtpTransport(
                'ftp2.datasus.gov.br',
                '/public/sistemas/tup/downloads',
                timeout=90,
                retry=RetryPolicy(attempts=3, refusal_backoff=2, silence_backoff=2),
            )
            name = 'TabelaUnificada_202607_v2612221837.zip'
            item = AcquisitionItem(key='procedimentos', name=name, url=ftp.url(name), member='tb_procedimento.txt')
            return run(engine('sigtap', ftp, 4 * 1024**2), item)

        def public_http(source: str, url: str, name: str, limit: int) -> dict[str, Any]:
            with client(url) as http:
                return run(engine(source, http, limit), AcquisitionItem(key=name, name=name, url=url))

        cases = {
            'ans_ftp': ans_ftp,
            'ans_https': ans_http,
            'datasus_ftp_mirror': datasus,
            'datasus_collection': datasus_collection,
            'zip_member': zip_member,
            'sidra': lambda: public_http('ibge', SIDRA, 'sidra.json', 1024**2),
            'vigitel': lambda: public_http('vigitel', VIGITEL, 'vigitel.zip', 128 * 1024**2),
        }
        if args.case:
            cases = {name: cases[name] for name in args.case}
        report = {}
        with ThreadPoolExecutor(max_workers=3) as executor:
            pending = {name: executor.submit(case) for name, case in cases.items()}
            for name, future in pending.items():
                try:
                    report[name] = future.result()
                except Exception as exc:
                    report[name] = {'complete': False, 'error': type(exc).__name__}
                print(name, report[name]['complete'], flush=True)
        report['observed_at'] = datetime.now(UTC).isoformat()
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
