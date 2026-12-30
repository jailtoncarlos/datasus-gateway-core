"""Reproduz as referências oficiais #40 a partir da edição original de cada fonte."""

import argparse
import csv
import gzip
import io
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

from datasus_gateway_core.domains import (
    Dimension,
    DomainStandard,
    ReferenceRow,
    ReferenceSource,
    ReferenceTable,
    records_digest,
)
from datasus_gateway_core.schema import Origin
from datasus_gateway_core.storage import sha256_file


def source(root: Path, filename: str, url: str, version: str, timestamp: str, sha256: str) -> ReferenceSource:
    """Vincula a edição a bytes conferidos, com data fixa de observação."""
    if sha256_file(root / filename) != sha256:
        raise ValueError(f'Hash da edição original diverge: {filename}')
    return ReferenceSource(
        origin=Origin(kind='D', reference=version),
        source_url=url,
        source_version=version,
        downloaded_at=datetime.fromisoformat(timestamp),
        source_sha256=sha256,
    )


def table(
    dimension: Dimension, ref: ReferenceSource, rows: list[ReferenceRow], competence: str | None = None
) -> ReferenceTable:
    """Conserva ordem determinística e calcula o hash das linhas canônicas."""
    ordered = tuple(sorted(rows, key=lambda row: row.code))
    return ReferenceTable(
        dimension=dimension, source=ref, rows=ordered, records_sha256=records_digest(ordered), competence=competence
    )


def write(output: Path, name: str, tables: list[ReferenceTable]) -> None:
    """Emite JSON compacto com gzip determinístico e contagem sem valores de entrada."""
    standard = DomainStandard(standard_version=f'1.0.0-{name}', tables=tuple(tables))
    payload = standard.model_dump_json(exclude_defaults=True).encode('utf-8')
    compressed = io.BytesIO()
    # GzipFile fixa OS=255; gzip.compress(mtime=0) no Python 3.12 pode usar OS=3.
    with gzip.GzipFile(filename='', mode='wb', compresslevel=9, fileobj=compressed, mtime=0) as stream:
        stream.write(payload)
    (output / f'{name}.json.gz').write_bytes(compressed.getvalue())
    print(name, [(ref.dimension, len(ref.rows), ref.records_sha256) for ref in tables], flush=True)


def cnv_labels(raw: bytes, width: int, labels: dict[str, str] | None = None) -> list[ReferenceRow]:
    """Interpreta CNV com intervalos e substituições na ordem da fonte."""
    codes: dict[str, str] = {}
    for line in raw.decode('latin1').splitlines()[1:]:
        if not line.strip():
            continue
        match = re.fullmatch(r'\s*\d+\s+(.+?)\s{2,}([A-Z0-9, \-]+)\s*', line)
        if match is None:
            raise ValueError('Linha CNV fora do perfil declarado.')
        label, values = match.groups()
        label = (labels or {}).get(label, label)
        for raw_token in values.split(','):
            token = raw_token.strip()
            if not token:
                continue  # ausência continua ausência, mesmo que TabNet a tabule como ignorada
            if '-' in token:
                lower, upper = map(int, token.split('-'))
                for number in range(lower, upper + 1):
                    codes[str(number).zfill(width)] = label
            else:
                codes[token] = label
    return [
        ReferenceRow(code=label, label=label, aliases=tuple(code for code, value in codes.items() if value == label))
        for label in sorted(set(codes.values()))
    ]


def generate(root: Path, output: Path) -> None:
    """Projeta somente campos de domínio, com edições independentes por sistema."""
    output.mkdir(parents=True, exist_ok=True)
    states = source(
        root,
        'uf.json',
        'https://servicodados.ibge.gov.br/api/v1/localidades/estados',
        'API Localidades estados 2026-12-30',
        '2026-12-30T15:49:29.631045+00:00',
        '7ca1368dea3af83cba1af84ae8a7e88f1173c97586831d086cc8b3c1ba9c6596',
    )
    municipalities = source(
        root,
        'municipios.json',
        'https://servicodados.ibge.gov.br/api/v1/localidades/municipios',
        'API Localidades municípios 2026-12-17',
        '2026-12-17T20:40:50.729704+00:00',
        'cf005d0277172793bc3c3409a926aeae307dff6a3468d75c7edf8ffb7b49cf7a',
    )
    write(
        output,
        'ibge-202612',
        [
            table(
                'uf',
                states,
                [
                    ReferenceRow(code=r['sigla'], label=r['nome'], aliases=(str(r['id']),))
                    for r in json.loads((root / 'uf.json').read_bytes())
                ],
            ),
            table(
                'municipio_ibge',
                municipalities,
                [
                    ReferenceRow(code=str(r['id']), label=r['nome'])
                    for r in json.loads((root / 'municipios.json').read_bytes())
                ],
            ),
        ],
    )
    sigtap_file = 'TabelaUnificada_202607_v2612221837.zip'
    sigtap_url = 'ftp://ftp2.datasus.gov.br/public/sistemas/tup/downloads/'
    sigtap = source(
        root,
        sigtap_file,
        sigtap_url + sigtap_file,
        sigtap_file,
        '2026-12-23T10:53:50.708007+00:00',
        'f8eaa0e19be037f0ed279a689bcee1269bfbbcdf33187ccc103e7ca1c0cbdb81',
    )
    with zipfile.ZipFile(root / sigtap_file) as archive:
        procedure_rows = []
        for line in archive.read('tb_procedimento.txt').decode('latin1').splitlines():
            if len(line) != 336 or line[330:336] != '202607':
                raise ValueError('Procedimento fora da edição declarada.')
            procedure_rows.append(ReferenceRow(code=line[:10], label=line[10:260].strip()))
        cid_rows = []
        for line in archive.read('tb_cid.txt').decode('latin1').splitlines():
            if len(line) != 111:
                raise ValueError('CID fora do layout declarado.')
            code = line[:4].strip()
            cid_rows.append(ReferenceRow(code=code, label=line[4:104].strip()))
    write(
        output,
        'sigtap-202607',
        [table('procedimento_sigtap', sigtap, procedure_rows, '202607'), table('cid10', sigtap, cid_rows)],
    )
    inventory = source(
        root,
        'datasus-ftp.original',
        sigtap_url,
        'LIST de TabelaUnificada em 2026-12-30',
        '2026-12-30T12:28:01.538689+00:00',
        '856b44e0a04b993c4abb7b5511dba84268649d67bb4e6935f4b0af81e760bd9d',
    )
    editions = set(
        re.findall(r'\bTabelaUnificada_([0-9]{6})(?:_[^\s]+)?\.zip\b', (root / 'datasus-ftp.original').read_text())
    )
    write(
        output,
        'competencias-sigtap-20261230',
        [table('competencia', inventory, [ReferenceRow(code=code, label=code) for code in sorted(editions)])],
    )
    cbo = source(
        root,
        'cbo.zip',
        'https://www.gov.br/trabalho-e-emprego/pt-br/assuntos/cbo/servicos/downloads/estrutura-cbo.zip',
        'CBO2002 estrutura observada 2026-12-30',
        '2026-12-30T15:49:31.542217+00:00',
        'a60304e56749240d7ade454c8c81fb784b78f5a8e734b650e39b9e3acb49695b',
    )
    rows = []
    with zipfile.ZipFile(root / 'cbo.zip') as archive:
        levels = [
            ('Grande Grupo', 'grande_grupo'),
            ('SubGrupo Principal', 'subgrupo_principal'),
            ('SubGrupo', 'subgrupo'),
            ('Familia', 'familia'),
            ('Ocupacao', 'ocupacao'),
        ]
        for member, level in levels:
            data = archive.read(f'CBO2002 - {member}.csv').decode('latin1')
            for row in csv.DictReader(io.StringIO(data), delimiter=';'):
                code = row['CODIGO']
                rows.append(
                    ReferenceRow(
                        code=code,
                        label=row['TITULO'].strip(),
                        level=level,
                        parent=None if len(code) == 1 else code[:4] if len(code) == 6 else code[:-1],
                    )
                )
    write(output, 'cbo-20261230', [table('cbo', cbo, rows)])
    sia = source(
        root,
        'SIA-LAYOUT-2019-07.pdf',
        'ftp://ftp.datasus.gov.br/dissemin/publicos/SIASUS/200801_/Doc/Informe_Tecnico_SIASUS_2019_07.pdf',
        'Informe Técnico SIA julho 2019',
        '2026-09-15T20:47:37.475288+00:00',
        '70fe69dbd4cf0827452e3c265d8d83ebeabe145f63a7e054e57c7848d070c8dc',
    )
    races = [
        ('01', 'Branca'),
        ('02', 'Preta'),
        ('03', 'Parda'),
        ('04', 'Amarela'),
        ('05', 'Indígena'),
        ('99', 'Sem informação'),
    ]
    instruments = [
        ('P', 'APAC principal'),
        ('S', 'APAC secundário'),
        ('C', 'BPA-C'),
        ('A', 'RAAS-AD'),
        ('B', 'RAAS-PSI'),
        ('I', 'BPA-I'),
    ]
    sia_sex = source(
        root,
        'sia_sexo.cnv',
        'https://tabnet.datasus.gov.br/cgi/sia/cnv/sexo.cnv',
        'SIA sexo.cnv observado 2026-12-30',
        '2026-12-30T15:51:15.456517+00:00',
        '6afbdf7283dbabf6060f18fbec8ef2be7e6488dc8eb4943571e92e4e480f58e8',
    )
    write(
        output,
        'sia-20261230',
        [
            table('raca_cor', sia, [ReferenceRow(code=label, label=label, aliases=(code,)) for code, label in races]),
            table('instrumento_registro', sia, [ReferenceRow(code=code, label=label) for code, label in instruments]),
            table('sexo', sia_sex, cnv_labels((root / 'sia_sexo.cnv').read_bytes(), 1)),
        ],
    )
    sih = source(
        root,
        'tab_sih.zip',
        'ftp://ftp.datasus.gov.br/dissemin/publicos/SIHSUS/200801_/Auxiliar/TAB_SIH.zip',
        'TAB_SIH.zip CNV/RACACOR.CNV e CNV/SEXO.CNV',
        '2026-12-30T15:49:33.794209+00:00',
        '8a58bc287031f1f29261f79d0d0309974e4fdd497e530353f03849a559a01e7f',
    )
    with zipfile.ZipFile(root / 'tab_sih.zip') as archive:
        write(
            output,
            'sih-20261230',
            [
                table('raca_cor', sih, cnv_labels(archive.read('CNV/RACACOR.CNV'), 2)),
                table('sexo', sih, cnv_labels(archive.read('CNV/SEXO.CNV'), 1)),
            ],
        )
    sim = source(
        root,
        'sim_raca.cnv',
        'https://tabnet.datasus.gov.br/cgi/sim/cnv/racacor.cnv',
        'SIM racacor.cnv observado 2026-12-30',
        '2026-12-30T15:49:28.732167+00:00',
        'f28b8000eef8fafb1a8cd44a05470d2790200e1ff771cb01aeed8870e1161076',
    )
    sim_sex = source(
        root,
        'sim_sexo.cnv',
        'https://tabnet.datasus.gov.br/cgi/sim/cnv/sexo.cnv',
        'SIM sexo.cnv observado 2026-12-30',
        '2026-12-30T15:54:20.956583+00:00',
        'a67571e380fbcb468c899eb8351a9903060ab6478aa42308928e0f5d23422ab0',
    )
    write(
        output,
        'sim-20261230',
        [
            table('raca_cor', sim, cnv_labels((root / 'sim_raca.cnv').read_bytes(), 1, {'Ignorado': 'Sem informação'})),
            table(
                'sexo',
                sim_sex,
                cnv_labels(
                    (root / 'sim_sexo.cnv').read_bytes(), 1, {'Masc': 'Masculino', 'Fem': 'Feminino', 'Ign': 'Ignorado'}
                ),
            ),
        ],
    )
    age = source(
        root,
        'siscan_faixa.cnv',
        'https://tabnet.datasus.gov.br/cgi/siscan/fetaria.cnv',
        'SISCAN fetaria.cnv observado 2026-12-30',
        '2026-12-30T15:50:39.533295+00:00',
        '8469bfbdc081cbc81f032604c6b166a20a43441b2e4bf1b485e06fdc18c5dc52',
    )
    rows = []
    for line in (root / 'siscan_faixa.cnv').read_text(encoding='latin1').splitlines()[1:]:
        match = re.fullmatch(r'\s*(\d+)\s+(.+?)\s+(\d{3})-(\d{3})\s*', line)
        if match is None:
            raise ValueError('Faixa etária fora do layout declarado.')
        code, label, lower, upper = match.groups()
        rows.append(ReferenceRow(code=code, label=label, min_age=int(lower), max_age=int(upper)))
    siscan_race = source(
        root,
        'siscan_raca.cnv',
        'https://tabnet.datasus.gov.br/cgi/siscan/Racacor.CNV',
        'SISCAN Racacor.CNV observado 2026-12-30',
        '2026-12-30T15:54:21.466781+00:00',
        'ac3628062709b45ad6b03b2547f0e93feb5e14c70e9f455d4fb45e1b09078279',
    )
    siscan_sex = source(
        root,
        'siscan_sexo.cnv',
        'https://tabnet.datasus.gov.br/cgi/siscan/Sexo.CNV',
        'SISCAN Sexo.CNV observado 2026-12-30',
        '2026-12-30T15:54:35.268329+00:00',
        'fb748f4ddfdf5d84d52a137956333dc5d17051e0dba514f1b7fa004206adf972',
    )
    write(
        output,
        'siscan-20261230',
        [
            table('faixa_etaria', age, rows),
            table('raca_cor', siscan_race, cnv_labels((root / 'siscan_raca.cnv').read_bytes(), 2)),
            table('sexo', siscan_sex, cnv_labels((root / 'siscan_sexo.cnv').read_bytes(), 1)),
        ],
    )
    ingestion = source(
        root,
        'contrato-ingestao-v1.md',
        'https://github.com/jailtoncarlos/public-data-analytics/blob/0f7f7a9f50aa54598832bfe191ba1f6835e620da/docs/contrato-ingestao-v1.md',
        'Contrato de ingestão G0 0f7f7a9f50aa54598832bfe191ba1f6835e620da',
        '2026-12-30T15:54:54+00:00',
        '9ff686d2624c53fb79fe00a5726af9e873fd6feff051c4df8bcc11edf9d86131',
    )
    states_text = (
        (root / 'contrato-ingestao-v1.md').read_text().split('## Estados e ação operacional', 1)[1].split('## ', 1)[0]
    )
    ingestion_rows = [
        ReferenceRow(code=code, label=code) for code in re.findall(r'^\| `([a-z_]+)` \|', states_text, re.MULTILINE)
    ]
    write(output, 'ingestao-g0-20261212', [table('estado_ingestao', ingestion, ingestion_rows)])
    cnes_file = 'tbEstabelecimento202607.csv'
    cnes = source(
        root,
        cnes_file,
        'ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_202607.ZIP',
        'CNES 202607 membro ' + cnes_file,
        '2026-12-15T12:48:09+00:00',
        '877ca79392c283fbee5a913a5c84b07e918a1cf121a3660383bd5252e47238db',
    )
    codes = set()
    rejected = 0
    with (root / cnes_file).open(encoding='latin1', newline='') as stream:
        for record in csv.DictReader(stream, delimiter=';'):
            code = record['CO_CNES']
            if re.fullmatch(r'[0-9]{7}', code or ''):
                codes.add(code)
            else:
                rejected += 1
    print('CNES registros sem código canônico:', rejected, flush=True)
    write(output, 'cnes-202607', [table('cnes', cnes, [ReferenceRow(code=code, label=code) for code in sorted(codes)])])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_directory', type=Path)
    parser.add_argument('output_directory', type=Path)
    args = parser.parse_args()
    generate(args.source_directory, args.output_directory)
