"""Perfila um original real do PA sem exportar valores observados."""

import argparse
import resource
import shutil
import tempfile
import time
from pathlib import Path

from datasus_gateway_core.dbc import read_dbc
from datasus_gateway_core.dictionary import check_columns, observe_dbf_columns, schema_fingerprint
from datasus_gateway_core.profile import profile_rows
from datasus_gateway_core.storage import atomic_write, canonical, sha256_file
from examples.sia_pa import build_spec

EXPECTED_SHA256 = '884acd9d2704f831a3448d270fe870489ef0303f063e3796f8664f69b1900cef'
CORE_SHA = '46d1e9d5507da42b540920770610349098a8f94d'


def main() -> None:
    """Conserva o perfil agregado e a evidência de execução em arquivos separados."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--max-rows', type=int, default=1_000_000)
    parser.add_argument('--max-dbf-bytes', type=int, default=1024**3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    spec = build_spec()
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix='sia-pa-profile-') as directory:
        local = Path(directory) / 'PAPR2607b.dbc'
        shutil.copyfile(args.original, local)
        if sha256_file(local) != EXPECTED_SHA256:
            raise ValueError('O original não corresponde à edição homologada.')
        observed = observe_dbf_columns(local)
        check_columns(spec, observed)
        rows = read_dbc(
            local,
            frozenset(column.source_name for column in spec.columns),
            max_dbf_bytes=args.max_dbf_bytes,
            temp_dir=Path(directory),
        )
        profile = profile_rows(spec, rows, cuts=('PA_DOCORIG',), max_rows=args.max_rows)
        proof = {
            'source': 'ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Dados/PAPR2607b.dbc',
            'competencia': '202607',
            'uf': 'PR',
            'parte': 'b',
            'sha256': EXPECTED_SHA256,
            'bytes': local.stat().st_size,
            'core_commit': CORE_SHA,
            'schema_sha256': schema_fingerprint(spec),
            'physical_columns_checked': len(observed),
            'max_rows': args.max_rows,
            'max_dbf_bytes': args.max_dbf_bytes,
            'seconds': round(time.monotonic() - started, 3),
            'peak_rss_kib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'complementary_suppression': profile.complementary_suppression,
        }
    atomic_write(args.output / 'sia-pa-profile.json', canonical(profile.model_dump(mode='json')))
    atomic_write(args.output / 'sia-pa-evidence.json', canonical(proof))


if __name__ == '__main__':
    main()
