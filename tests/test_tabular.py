"""Gravação em Parquet e digest lógico das linhas (#46)."""

import hashlib
import io
import json
import sys
import tomllib
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from datasus_gateway_core import tabular
from datasus_gateway_core.errors import LayoutError, SourceIntegrityError
from datasus_gateway_core.manifest import validate_table_parts
from datasus_gateway_core.object_storage import LocalStorage
from datasus_gateway_core.tabular import (
    ROW_GROUP_ROWS,
    WRITER_VERSION,
    LogicalDigest,
    batches_from_rows,
    parquet_digest,
    write_parquet,
)

SCHEMA = pa.schema(
    [
        ('cnes', pa.string()),
        ('quantidade', pa.int32()),
        ('valor', pa.decimal128(12, 2)),
        ('taxa', pa.float64()),
        ('nascimento', pa.date32()),
        ('gerado_em', pa.timestamp('us', tz='America/Sao_Paulo')),
        ('ativo', pa.bool_()),
    ]
)
NOON = datetime(2026, 7, 1, 12, tzinfo=UTC)
ROWS = [
    {
        'cnes': '0000001',
        'quantidade': 2,
        'valor': Decimal('10.50'),
        'taxa': 0.1,
        'nascimento': date(1970, 1, 2),
        'gerado_em': NOON,
        'ativo': True,
    },
    {
        'cnes': 'São José "A"',
        'quantidade': -1,
        'valor': Decimal('0.00'),
        'taxa': -0.0,
        'nascimento': date(1969, 12, 31),
        'gerado_em': NOON + timedelta(microseconds=5),
        'ativo': False,
    },
    dict.fromkeys(SCHEMA.names),
]
# Calculado uma vez e fixado: se mudar, toda edição já gravada perde a identidade.
GOLDEN = '789ffe5bc631d20f552162eaf9e4d58bb6dc01e2c9c6569ca673e334101f58bc'


def digest(rows=ROWS, schema=SCHEMA, size=65_536):
    total = LogicalDigest(schema)
    for batch in batches_from_rows(schema, rows, size):
        total.update(batch)
    return total.hexdigest()


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / 'dados')


def write(storage, rows=ROWS, schema=SCHEMA, key='sia/silver/pa/part-0.parquet', size=65_536):
    return write_parquet(storage, key, schema, batches_from_rows(schema, rows, size))


def test_digest_is_the_registered_one():
    assert digest() == GOLDEN


def test_digest_can_be_redone_from_the_description():
    """Outra implementação, escrita só com o que a documentação do módulo diz."""
    header = '["linhas-v1",[["ativo","logico"],["cnes","texto"],["gerado_em","instante"],["nascimento","data"],'
    header += '["quantidade","inteiro"],["taxa","real"],["valor","decimal"]]]'
    lines = [
        '[true,"0000001","2026-07-01T12:00:00+00:00","1970-01-02",2,0.1,"10.5"]',
        '[false,"São José \\"A\\"","2026-07-01T12:00:00.000005+00:00","1969-12-31",-1,0.0,"0"]',
        '[null,null,null,null,null,null,null]',
    ]
    hashes = sorted(hashlib.sha256(line.encode()).digest() for line in lines)
    assert hashlib.sha256(header.encode() + b'\n' + b''.join(hashes)).hexdigest() == digest()


def test_same_rows_written_twice_and_in_any_order_have_the_same_digest(storage):
    first = write(storage, key='a.parquet')
    again = write(storage, key='b.parquet')
    shuffled = write(storage, rows=[ROWS[2], ROWS[0], ROWS[1]], key='c.parquet', size=1)
    assert first.logical_digest == again.logical_digest == shuffled.logical_digest == digest()
    assert first.sha256 == again.sha256 != shuffled.sha256
    for key in ('a.parquet', 'c.parquet'):
        assert parquet_digest(io.BytesIO(storage.read(key))) == digest()


def test_order_does_not_matter_with_many_rows():
    schema = pa.schema([('n', pa.int64()), ('t', pa.string())])
    rows = [{'n': n % 700, 't': str(n % 11)} for n in range(5_000)]
    assert digest(rows, schema) == digest(rows[::-1], schema, size=333)


def test_another_writer_changes_the_file_and_not_the_digest(storage):
    """É o que acontece ao trocar a versão do escritor."""
    part = write(storage)
    table = pq.read_table(io.BytesIO(storage.read(part.key)))
    other = io.BytesIO()
    pq.write_table(table, other, compression='snappy', version='1.0', use_dictionary=False, row_group_size=1)
    assert hashlib.sha256(other.getvalue()).hexdigest() != part.sha256
    assert parquet_digest(io.BytesIO(other.getvalue())) == part.logical_digest


def test_column_order_and_physical_width_do_not_matter():
    wide = pa.schema([field.with_type(pa.int64()) if field.name == 'quantidade' else field for field in SCHEMA][::-1])
    wide = wide.set(wide.get_field_index('cnes'), pa.field('cnes', pa.large_string()))
    assert digest(schema=wide) == digest()
    table = pa.Table.from_batches(batches_from_rows(SCHEMA, ROWS))
    encoded = table.set_column(0, 'cnes', table['cnes'].dictionary_encode())
    total = LogicalDigest(encoded.schema)
    for batch in encoded.to_batches():
        total.update(batch)
    assert total.hexdigest() == digest()


@pytest.mark.parametrize(
    'change',
    [
        {'cnes': '0000002'},
        {'cnes': '000001'},
        {'cnes': ''},
        {'cnes': None},
        {'quantidade': 3},
        {'valor': Decimal('10.51')},
        {'taxa': 0.10000000000000002},
        {'nascimento': date(1970, 1, 3)},
        {'gerado_em': NOON + timedelta(microseconds=1)},
        {'ativo': None},
    ],
)
def test_any_changed_value_changes_the_digest(change):
    assert digest([ROWS[0] | change, *ROWS[1:]]) != digest()


def test_repeated_missing_and_retyped_rows_change_the_digest():
    text = pa.schema([field.with_type(pa.string()) if field.name == 'quantidade' else field for field in SCHEMA])
    different = {
        digest([*ROWS, ROWS[0]]),
        digest(ROWS[:2]),
        digest([]),
        digest([ROWS[0] | {'quantidade': '2'}, ROWS[1] | {'quantidade': '-1'}, ROWS[2]], text),
        digest([], text),
    }
    assert len(different | {digest()}) == 6


def test_equal_values_written_differently_are_the_same_row():
    same = {
        'valor': Decimal('10.5'),
        'gerado_em': NOON.astimezone(timezone(timedelta(hours=-3))),
    }
    assert digest([ROWS[0] | same, ROWS[1] | {'taxa': 0.0}, ROWS[2]]) == digest()
    wide = pa.schema([('v', pa.decimal128(38, 4))])
    big = Decimal('1234567890123456789012345678901234.5000')
    assert digest([{'v': big}], wide) != digest([{'v': big + Decimal('0.0001')}], wide)
    assert digest([{'v': Decimal(100)}], wide) != digest([{'v': Decimal(1)}], wide)


def test_part_has_what_the_manifest_needs(storage):
    part = write(storage)
    data = storage.read(part.key)
    assert (part.sha256, part.byte_size, part.rows) == (hashlib.sha256(data).hexdigest(), len(data), 3)
    assert part.writer == f'pyarrow {WRITER_VERSION}'
    assert pq.read_table(io.BytesIO(data)).to_pylist()[0]['cnes'] == '0000001'
    assert json.dumps(part.__dict__)


def test_writer_version_is_the_locked_one(storage, monkeypatch):
    project = tomllib.loads((Path(__file__).resolve().parents[1] / 'pyproject.toml').read_text())
    pinned = f'pyarrow=={WRITER_VERSION}'
    assert project['project']['optional-dependencies']['parquet'] == [pinned]
    assert pinned in project['dependency-groups']['dev']
    monkeypatch.setattr(tabular.pa, '__version__', '99.0.0')
    with pytest.raises(LayoutError, match='escritor fixado'):
        write(storage)
    assert list(storage.list_objects()) == []


def test_file_does_not_depend_on_how_the_rows_arrived(storage):
    schema = pa.schema([('n', pa.int32())])
    rows = [{'n': n} for n in range(ROW_GROUP_ROWS + 10)]
    one = write(storage, rows, schema, 'a.parquet', size=len(rows))
    many = write(storage, rows, schema, 'b.parquet', size=1_000)
    assert one.sha256 == many.sha256
    metadata = pq.ParquetFile(io.BytesIO(storage.read('b.parquet'))).metadata
    assert [metadata.row_group(i).num_rows for i in range(metadata.num_row_groups)] == [ROW_GROUP_ROWS, 10]


def test_empty_table_is_valid(storage):
    part = write(storage, rows=[])
    assert part.rows == 0
    assert parquet_digest(io.BytesIO(storage.read(part.key))) == part.logical_digest == digest([])


def test_repeating_is_harmless_and_other_content_is_refused(storage):
    part = write(storage)
    assert write(storage) == part
    with pytest.raises(SourceIntegrityError, match='outra chave'):
        write(storage, rows=ROWS[:1])
    assert hashlib.sha256(storage.read(part.key)).hexdigest() == part.sha256


def test_failure_in_the_middle_writes_nothing(storage):
    def broken():
        yield from batches_from_rows(SCHEMA, ROWS)
        raise RuntimeError('queda')

    with pytest.raises(RuntimeError):
        write_parquet(storage, 'a.parquet', SCHEMA, broken())
    assert list(storage.list_objects()) == []


@pytest.mark.parametrize(
    'row',
    [
        {name: None for name in SCHEMA.names if name != 'cnes'},
        dict.fromkeys([*SCHEMA.names, 'extra']),
        ROWS[0] | {'quantidade': 'segredo-123'},
        ROWS[0] | {'quantidade': 2**40},
        ROWS[0] | {'valor': Decimal('1.234')},
    ],
)
def test_row_outside_the_schema_is_refused_without_showing_the_value(row):
    with pytest.raises(LayoutError) as error:
        digest([row])
    assert 'segredo-123' not in str(error.value)
    # O rastro também não mostra: o erro do Arrow, que repete o valor, fica fora dele.
    assert error.value.__context__ is None or error.value.__suppress_context__


@pytest.mark.parametrize(
    ('kind', 'value'),
    [
        (pa.float64(), float('nan')),
        (pa.float64(), float('inf')),
        (pa.timestamp('ns'), 1),
        (pa.list_(pa.int32()), [1]),
        (pa.binary(), b'1'),
    ],
)
def test_value_without_a_canonical_form_is_refused(kind, value):
    schema = pa.schema([('c', kind)])
    with pytest.raises(LayoutError, match='coluna c'):
        LogicalDigest(schema).update(pa.record_batch([pa.array([value], kind)], schema=schema))


def test_other_schema_key_and_unreadable_file_are_refused(storage):
    other = pa.schema([('n', pa.int32())])
    with pytest.raises(LayoutError, match='schema diferente'):
        write_parquet(storage, 'a.parquet', other, batches_from_rows(SCHEMA, ROWS))
    with pytest.raises(LayoutError, match='schema diferente'):
        LogicalDigest(other).update(next(batches_from_rows(SCHEMA, ROWS)))
    with pytest.raises(LayoutError, match=r'\.parquet'):
        write(storage, key='a.jsonl')
    with pytest.raises(LayoutError, match='nomes únicos'):
        LogicalDigest(pa.schema([('a', pa.int8()), ('a', pa.int8())]))
    with pytest.raises(SourceIntegrityError):
        parquet_digest(io.BytesIO(b'texto'))


def test_missing_extra_says_what_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, 'pyarrow', None)
    monkeypatch.delitem(sys.modules, 'datasus_gateway_core.tabular')
    with pytest.raises(ImportError, match='extra `parquet`'):
        __import__('datasus_gateway_core.tabular')


def test_written_part_goes_to_the_manifest_with_the_writer_version(tmp_path):
    written = write_parquet(
        LocalStorage(tmp_path), 'sia/silver/pa/part-0.parquet', SCHEMA, batches_from_rows(SCHEMA, ROWS)
    )
    entry = json.loads(json.dumps(written.manifest_entry()))
    validate_table_parts([entry])
    assert entry['escritor'] == f'pyarrow {WRITER_VERSION}'
    assert entry['linhas'] == len(ROWS) and entry['digest_logico'] == written.logical_digest
    assert entry['sha256'] == hashlib.sha256((tmp_path / entry['chave']).read_bytes()).hexdigest()
    assert entry['bytes'] == (tmp_path / entry['chave']).stat().st_size


def test_same_rows_in_another_order_do_not_replace_the_part(tmp_path):
    """O digest lógico é o mesmo, mas a chave guarda bytes: só o mesmo SHA-256 repete."""
    storage, key = LocalStorage(tmp_path), 'sia/silver/pa/part-0.parquet'
    first = write_parquet(storage, key, SCHEMA, batches_from_rows(SCHEMA, ROWS))
    assert write_parquet(storage, key, SCHEMA, batches_from_rows(SCHEMA, ROWS)) == first
    other = write_parquet(LocalStorage(tmp_path / 'x'), key, SCHEMA, batches_from_rows(SCHEMA, ROWS[::-1]))
    assert other.logical_digest == first.logical_digest and other.sha256 != first.sha256
    with pytest.raises(SourceIntegrityError):
        write_parquet(storage, key, SCHEMA, batches_from_rows(SCHEMA, ROWS[::-1]))


@pytest.mark.parametrize('name', SCHEMA.names)
def test_dictionary_encoded_column_has_the_same_digest(name, tmp_path):
    """Todos os tipos aceitos, com ausente e com -0.0, codificados ou não."""
    (batch,) = batches_from_rows(SCHEMA, ROWS)
    position = SCHEMA.get_field_index(name)
    encoded = batch.set_column(position, name, batch.column(position).dictionary_encode())
    assert pa.types.is_dictionary(encoded.schema.field(name).type)
    plain, other = LogicalDigest(SCHEMA), LogicalDigest(encoded.schema)
    plain.update(batch)
    other.update(encoded)
    assert other.hexdigest() == plain.hexdigest()
    storage, key = LocalStorage(tmp_path), 'sia/silver/pa/part-0.parquet'
    part = write_parquet(storage, key, encoded.schema, [encoded])
    assert part == write_parquet(storage, key, SCHEMA, [batch])
    foreign = io.BytesIO()
    pq.write_table(pa.Table.from_batches([encoded]), foreign)
    assert parquet_digest(foreign) == part.logical_digest == plain.hexdigest()


def test_each_batch_may_bring_its_own_dictionary_and_a_null_inside_it(tmp_path):
    """Lotes de uma coluna em pedaços: índices iguais apontam para valores diferentes."""

    def encoded(indices, values):
        dictionary = pa.array(values, pa.decimal128(9, 2))
        return pa.DictionaryArray.from_arrays(pa.array(indices, pa.int32()), dictionary)

    one, two = Decimal('1.50'), Decimal('2.00')
    chunked = pa.chunked_array([encoded([0, 1, None], [one, two]), encoded([0, 1, 0], [two, None])])
    batches = pa.table({'valor': chunked}).to_batches()
    assert len(batches) == 2
    plain = pa.record_batch([pa.array([one, two, None, two, None, two], pa.decimal128(9, 2))], names=['valor'])
    storage = LocalStorage(tmp_path)
    part = write_parquet(storage, 'a/part-0.parquet', batches[0].schema, batches)
    assert part == write_parquet(storage, 'a/part-0.parquet', plain.schema, [plain])
    assert part.rows == 6


def test_nan_in_a_dictionary_encoded_column_is_refused():
    column = pa.array([float('nan')]).dictionary_encode()
    batch = pa.record_batch([column], names=['taxa'])
    with pytest.raises(LayoutError, match='NaN'):
        LogicalDigest(batch.schema).update(batch)
