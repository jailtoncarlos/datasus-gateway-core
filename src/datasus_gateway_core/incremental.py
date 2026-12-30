"""Aquisição incremental de originais públicos, com recibos separados dos manifestos Bronze."""

import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

from datasus_gateway_core._network_metrics import NetworkAttempts, measure_network
from datasus_gateway_core.errors import (
    GatewayError,
    ObjectNotFoundError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
    StorageError,
)
from datasus_gateway_core.http import HttpClient, HttpStatusError, _strong_etag
from datasus_gateway_core.inventory import InventoryPage
from datasus_gateway_core.object_storage import LayerLayout, ObjectStorage, check_key
from datasus_gateway_core.provenance import SourceFile, aware, is_official_url
from datasus_gateway_core.sources import AcquisitionSources, SelectedSource
from datasus_gateway_core.storage import FileCache, atomic_json, canonical, extraction_lock, sha256_bytes, sha256_file
from datasus_gateway_core.transport import RemoteValidators, Transport, check_name
from datasus_gateway_core.zipremote import fetch_member_into, list_members

State = Literal['new', 'version_changed', 'validated_reused', 'requery_required', 'unavailable', 'failed']
_SHA = re.compile(r'[0-9a-f]{64}')
_SECRET = re.compile(r'token|secret|password|passwd|credential|signature|api.?key|auth|session|cookie', re.I)


def _safe_url(value: str) -> None:
    parsed = urlsplit(value)
    if (
        parsed.scheme not in ('ftp', 'http', 'https', 'file')
        or (parsed.scheme != 'file' and not parsed.hostname)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or any(ord(c) <= 32 or ord(c) == 127 for c in value)
        or any(_SECRET.search(key) for key, _ in parse_qsl(parsed.query))
    ):
        raise ValueError('Origem pública inválida para recibo de aquisição.')


def _segment(value: str) -> None:
    if '/' in value:
        raise ValueError('Identificador precisa ser um segmento.')
    try:
        check_key(value)
    except StorageError as exc:
        raise ValueError('Identificador de aquisição inválido.') from exc


class AcquisitionItem(BaseModel):
    """Seleção explícita; a revisão/data do catálogo sinalizam mudança, separadas dos validadores do arquivo."""

    model_config = ConfigDict(frozen=True, extra='forbid')
    key: str
    name: str
    url: str
    catalog_revision: str | None = None
    catalog_date: str | None = None
    inventory_sha256: tuple[str, ...] = ()
    expected_sha256: str | None = None
    member: str | None = None
    available: bool = True
    min_bytes: int = Field(default=1, ge=0)

    @model_validator(mode='after')
    def _validate(self) -> 'AcquisitionItem':
        _segment(self.key)
        check_name(self.name, None)
        _safe_url(self.url)
        if self.expected_sha256 is not None and not _SHA.fullmatch(self.expected_sha256):
            raise ValueError('SHA-256 esperado inválido.')
        if any(not _SHA.fullmatch(value) for value in self.inventory_sha256):
            raise ValueError('Hash do inventário inválido.')
        if self.member is not None:
            check_name(Path(self.member).name, None)
            if any(part in ('', '.', '..') for part in self.member.split('/')) or '\\' in self.member:
                raise ValueError('Nome do membro ZIP inválido.')
        return self

    @property
    def artifact(self) -> str:
        """Nome do original adquirido, inclusive membro quando selecionado."""
        return Path(self.member or self.name).name


def inventory_items(
    page: InventoryPage, names: Sequence[str], *, catalog_revision: str | None = None, catalog_date: str | None = None
) -> tuple[AcquisitionItem, ...]:
    """Seleciona arquivos exatos da listagem; a ausência exige consulta do inventário completo."""
    if not names or len(names) != len(set(names)):
        raise ValueError('Seleção de inventário vazia ou repetida.')
    return tuple(
        AcquisitionItem(
            key='file-' + sha256_bytes(name.encode()),
            name=name,
            url=page.select_file(name).url,
            catalog_revision=catalog_revision,
            catalog_date=catalog_date,
            inventory_sha256=tuple(e.sha256 for e in page.evidence),
        )
        for name in names
    )


@dataclass(frozen=True)
class IncrementalPolicy:
    """Limites e frescor por fonte; revalidação completa periódica e retomada optativa."""

    max_bytes: int = 256 * 1024**2
    full_refresh_after: timedelta = timedelta(days=30)
    conditional: bool = True
    range_bytes: int = 4 * 1024**2
    resume: bool = True
    workers: int = 1
    max_items: int = 5000
    require_confirmed: bool = False

    def __post_init__(self) -> None:
        """Recusa limites e prazos inválidos."""
        if (
            any(type(n) is not int or n <= 0 for n in (self.max_bytes, self.range_bytes, self.workers, self.max_items))
            or self.full_refresh_after.total_seconds() < 0
        ):
            raise ValueError('Limites da aquisição incremental inválidos.')


class Observation(BaseModel):
    """Recibo de uma representação imutável, com evidência da observação atual."""

    model_config = ConfigDict(frozen=True, extra='forbid')
    item: AcquisitionItem
    original: SourceFile
    object_key: str
    observed_at: datetime
    full_download_at: datetime
    verification: tuple[str, ...]
    object_created: bool
    transferred_bytes: int = Field(ge=0)
    resumed_bytes: int = Field(ge=0, default=0)
    calls: int = Field(ge=0)
    http_requests: int = Field(default=0, ge=0)
    ftp_sessions: int = Field(default=0, ge=0)
    elapsed_seconds: float = Field(ge=0)

    @model_validator(mode='after')
    def _validate_receipt(self) -> 'Observation':
        _safe_url(self.original.url)
        if aware(self.full_download_at) > aware(self.observed_at):
            raise ValueError('Aquisição posterior à observação.')
        if self.original.filename != self.item.artifact:
            raise ValueError('Original não pertence ao item observado.')
        return self


class ItemResult(BaseModel):
    """Resultado de um item; erro contém categoria estável, sem texto de terceiros."""

    model_config = ConfigDict(frozen=True, extra='forbid')
    key: str
    state: State
    observation: Observation | None = None
    error: str | None = None
    failed_bytes: int = Field(default=0, ge=0)
    failed_calls: int = Field(default=0, ge=0)
    failed_http_requests: int = Field(default=0, ge=0)
    failed_ftp_sessions: int = Field(default=0, ge=0)
    failed_seconds: float = Field(default=0, ge=0)
    discarded_objects_created: int = Field(default=0, ge=0)
    discarded_objects_reused: int = Field(default=0, ge=0)

    @model_validator(mode='after')
    def _validate_state(self) -> 'ItemResult':
        success = self.state in ('new', 'version_changed', 'validated_reused')
        if success != (self.observation is not None) or success == (self.error is not None):
            raise ValueError('Estado e observação de item incoerentes.')
        if self.state == 'requery_required':
            raise ValueError('Estado de planejamento não representa resultado de aquisição.')
        return self


class ObservationReceipt(BaseModel):
    """Documento de aquisição, independente do contrato F01 e da publicação Gold."""

    model_config = ConfigDict(frozen=True, extra='forbid')
    version: Literal[1] = 1
    source: str
    scope: str
    selection: tuple[AcquisitionItem, ...]
    results: tuple[ItemResult, ...]
    observed_at: datetime

    @model_validator(mode='after')
    def _validate_selection(self) -> 'ObservationReceipt':
        _segment(self.source)
        _segment(self.scope)
        aware(self.observed_at)
        selected = {item.key: item for item in self.selection}
        if (
            not selected
            or len(selected) != len(self.selection)
            or len({r.key for r in self.results}) != len(self.results)
        ):
            raise ValueError('Seleção ou resultados duplicados/incompletos.')
        if any(
            r.key not in selected or (r.observation is not None and r.observation.item != selected[r.key])
            for r in self.results
        ):
            raise ValueError('Resultado fora da seleção declarada.')
        return self

    @property
    def complete(self) -> bool:
        """Todas as seleções terminaram com original íntegro observado nesta execução."""
        return (
            bool(self.selection)
            and len(self.selection) == len(self.results)
            and not {'oficial', 'espelho'} <= {r.observation.original.origin for r in self.results if r.observation}
            and all(
                item.key == result.key
                and result.observation is not None
                and result.observation.item == item
                and result.state in ('new', 'version_changed', 'validated_reused')
                for item, result in zip(self.selection, self.results, strict=True)
            )
        )

    @property
    def metrics(self) -> dict[str, int | float]:
        """Agrega operações, bytes úteis e soma dos tempos por item, inclusive falhas."""
        observations = [r.observation for r in self.results if r.observation is not None]
        return {
            'selected': len(self.selection),
            'observed': len(observations),
            'unavailable': sum(r.state == 'unavailable' for r in self.results),
            'failed': sum(r.state == 'failed' for r in self.results),
            'transferred_bytes': sum(o.transferred_bytes for o in observations)
            + sum(r.failed_bytes for r in self.results),
            'resumed_bytes': sum(o.resumed_bytes for o in observations),
            'calls': sum(o.calls for o in observations) + sum(r.failed_calls for r in self.results),
            'http_requests': sum(o.http_requests for o in observations)
            + sum(r.failed_http_requests for r in self.results),
            'ftp_sessions': sum(o.ftp_sessions for o in observations)
            + sum(r.failed_ftp_sessions for r in self.results),
            'item_seconds': sum(o.elapsed_seconds for o in observations) + sum(r.failed_seconds for r in self.results),
            'objects_created': sum(o.object_created for o in observations),
            'objects_reused': sum(not o.object_created for o in observations),
            'discarded_objects_created': sum(r.discarded_objects_created for r in self.results),
            'discarded_objects_reused': sum(r.discarded_objects_reused for r in self.results),
            'zero_transfer_reuses': sum(
                not r.observation.object_created
                and r.observation.original.byte_size > 0
                and not (r.observation.transferred_bytes or r.observation.resumed_bytes or r.failed_bytes)
                for r in self.results
                if r.observation is not None
            ),
        }

    @property
    def edition_id(self) -> str | None:
        """Identidade estável dos originais no recorte, independente das tentativas."""
        if not self.complete:
            return None
        originals = sorted(
            (r.key, r.observation.item.artifact, r.observation.original.sha256, r.observation.original.byte_size)
            for r in self.results
            if r.observation
        )
        return sha256_bytes(
            canonical({'version': self.version, 'source': self.source, 'scope': self.scope, 'originals': originals})
        )


@dataclass(frozen=True)
class OfflineReplay:
    """Leitura offline explícita de um recibo fixado, sem comprovação de frescor atual."""

    receipt: ObservationReceipt
    receipt_sha256: str
    freshness: Literal['offline'] = 'offline'


@dataclass
class _Metrics:
    calls: int = 0
    transferred: int = 0
    resumed: int = 0
    network: NetworkAttempts = field(default_factory=NetworkAttempts)


class IncrementalAcquirer:
    """Coordena observações por coleção; os adaptadores continuam montando seus manifestos F01.

    Todos os escritores do mesmo recorte usam o mesmo workdir POSIX, inclusive quando
    o backend é S3. O armazenamento publica somente ponteiros para recibos completos.
    """

    def __init__(
        self,
        storage: ObjectStorage,
        workdir: Path,
        source: str,
        transport: HttpClient | Transport | AcquisitionSources,
        *,
        policy: IncrementalPolicy = IncrementalPolicy(),
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """Valida origem, limite e política de concorrência antes de consultar."""
        _segment(source)
        if isinstance(transport, HttpClient) and transport.policy.max_redirects:
            raise ValueError('Aquisição de originais exige identidade de URL sem redirecionamento.')
        if isinstance(transport, AcquisitionSources) and policy.workers != 1:
            raise ValueError('Seleção oficial/espelho exige execução sequencial por coleção.')
        self.storage, self.workdir, self.source, self.transport = storage, Path(workdir), source, transport
        self.policy, self.now = policy, now
        self.layout = LayerLayout(source)

    def _base(self, scope: str) -> str:
        _segment(scope)
        return check_key(f'{self.source}/observations/{scope}')

    def _object_key(self, item: AcquisitionItem, digest: str) -> str:
        extension = Path(item.artifact).suffix.lstrip('.')
        return self.layout.original(digest, extension if re.fullmatch(r'[A-Za-z0-9_-]+', extension) else 'bin')

    def _verify(self, observation: Observation) -> None:
        if observation.object_key != self._object_key(observation.item, observation.original.sha256):
            raise SourceIntegrityError('Chave de original diverge da identidade do recibo.')
        if not observation.item.min_bytes <= observation.original.byte_size <= self.policy.max_bytes:
            raise SourceIntegrityError('Original fora do limite da política.')
        if observation.item.expected_sha256 and observation.item.expected_sha256 != observation.original.sha256:
            raise SourceIntegrityError('Original preservado diverge do SHA-256 esperado.')
        stat = self.storage.stat(observation.object_key)
        if stat is None or stat.size != observation.original.byte_size:
            raise SourceIntegrityError('Original ausente ou com tamanho divergente.')
        digest = hashlib.sha256()
        count = 0
        with self.storage.open(observation.object_key) as stream:
            while block := stream.read(1024**2):
                count += len(block)
                if count > observation.original.byte_size:
                    raise SourceIntegrityError('Objeto preservado acima do tamanho observado.')
                digest.update(block)
        if count != observation.original.byte_size or digest.hexdigest() != observation.original.sha256:
            raise SourceIntegrityError('SHA-256 ou tamanho do original preservado diverge.')

    def _load_receipt(self, scope: str, digest: str) -> ObservationReceipt:
        if not _SHA.fullmatch(digest):
            raise SourceIntegrityError('Identidade de recibo inválida.')
        try:
            payload = self.storage.read(f'{self._base(scope)}/receipts/{digest}.json')
            if sha256_bytes(payload) != digest:
                raise ValueError
            receipt = ObservationReceipt.model_validate_json(payload)
            if receipt.source != self.source or receipt.scope != scope:
                raise ValueError
            return receipt
        except (ValueError, TypeError, ObjectNotFoundError) as exc:
            raise SourceIntegrityError('Recibo de aquisição inválido.') from exc

    def _read_receipt(self, scope: str, pointer: str) -> tuple[ObservationReceipt, str] | None:
        base = self._base(scope)
        try:
            data = self.storage.read(f'{base}/{pointer}.json')
        except ObjectNotFoundError:
            return None
        try:
            reference = json.loads(data)
            digest = reference['sha256']
            if not isinstance(digest, str):
                raise ValueError
            receipt = self._load_receipt(scope, digest)
            if (pointer == 'current' and not receipt.complete) or reference.get('edition_id') != receipt.edition_id:
                raise ValueError
            return receipt, digest
        except (ValueError, KeyError, TypeError) as exc:
            raise SourceIntegrityError('Ponteiro de aquisição inválido.') from exc

    @staticmethod
    def _official_key(item: AcquisitionItem) -> str:
        return sha256_bytes(canonical([item.key, unquote(item.url)]))

    @staticmethod
    def _is_official(observation: Observation) -> bool:
        original = observation.original
        return (
            observation.item.member is None
            and original.origin == 'oficial'
            and original.confirmation_valid
            and unquote(original.url) == unquote(observation.item.url)
        )

    @staticmethod
    def _validate_official_index(index: object) -> dict[str, str]:
        if not isinstance(index, dict) or any(
            not isinstance(identity, str)
            or not _SHA.fullmatch(identity)
            or not isinstance(digest, str)
            or not _SHA.fullmatch(digest)
            for identity, digest in index.items()
        ):
            raise SourceIntegrityError('Índice de observações oficiais inválido.')
        return index

    def _write_official_index(self, scope: str, index: dict[str, str]) -> None:
        self.storage.replace(f'{self._base(scope)}/official.json', canonical({'version': 1, 'items': index}))

    @staticmethod
    def _official_modified(observation: Observation) -> tuple[str, str] | None:
        validators = observation.original.validators
        modified = validators.modified if validators else None
        match = re.fullmatch(r'([0-9]{14})(?:\.([0-9]+))?', modified or '')
        if match is None:
            return None
        try:
            datetime.strptime(match.group(1), '%Y%m%d%H%M%S')
        except ValueError:
            return None
        return match.group(1), (match.group(2) or '').rstrip('0')

    def _rebuild_official_index(self, scope: str, excluded: set[str]) -> dict[str, str]:
        """Migra índices antigos, incluindo recibos preservados antes de falha na publicação do índice."""
        latest: dict[str, tuple[datetime, dict[tuple[str, str | None], tuple[Observation, str]]]] = {}
        for stored in self.storage.list_objects(f'{self._base(scope)}/receipts/'):
            digest = Path(stored.key).stem
            receipt = self._load_receipt(scope, digest)
            for result in receipt.results:
                observation = result.observation
                if observation is None or not self._is_official(observation):
                    continue
                identity = self._official_key(observation.item)
                if identity in excluded:
                    continue
                observed = aware(observation.observed_at)
                previous = latest.get(identity)
                if previous is None or observed > previous[0]:
                    latest[identity] = observed, {}
                if observed == latest[identity][0]:
                    original = observation.original
                    modified = original.validators.modified if original.validators else None
                    latest[identity][1][(original.sha256, modified)] = observation, digest
        index = {}
        for identity, (_, candidates) in latest.items():
            # O relógio injetável pode coincidir. Só MDTM válidos de observações
            # oficiais ordenam conteúdos distintos nesse caso; empate permanece ambíguo.
            entries = list(candidates.values())
            ordered = [(self._official_modified(observation), observation, digest) for observation, digest in entries]
            different = len({entry[0].original.sha256 for entry in entries}) > 1
            if different and any(order is None for order, _, _ in ordered):
                raise SourceIntegrityError('Histórico oficial legado com edições de ordem ambígua.')
            highest = max((order or ('', '') for order, _, _ in ordered))
            winners = [
                (observation, digest) for order, observation, digest in ordered if (order or ('', '')) == highest
            ]
            if len({observation.original.sha256 for observation, _ in winners}) > 1:
                raise SourceIntegrityError('Histórico oficial legado com edições de ordem ambígua.')
            index[identity] = winners[0][1]
        return index

    def _official_index(self, scope: str) -> dict[str, str]:
        """Recupera índice e transação oficial pendente antes de consultar qualquer origem."""
        base = self._base(scope)
        pending_key = f'{base}/official-pending.json'
        try:
            pending = json.loads(self.storage.read(pending_key))
        except ObjectNotFoundError:
            pending = None
        except (ValueError, TypeError) as exc:
            raise SourceIntegrityError('Registro oficial pendente inválido.') from exc
        recovered: dict[str, str] = {}
        if pending is not None:
            entries = self._validate_official_index(pending)
            if len(entries) != 1:
                raise SourceIntegrityError('Registro oficial pendente deve identificar um único item.')
            identity, digest = next(iter(entries.items()))
            if self.storage.stat(f'{base}/receipts/{digest}.json') is not None:
                self._official_observation(scope, identity, digest)
                recovered[identity] = digest
        try:
            document = json.loads(self.storage.read(f'{base}/official.json'))
        except ObjectNotFoundError:
            document = None
        except (ValueError, TypeError) as exc:
            raise SourceIntegrityError('Índice de observações oficiais inválido.') from exc
        versioned = (
            isinstance(document, dict) and document.get('version') == 1 and set(document) == {'version', 'items'}
        )
        if versioned:
            index = self._validate_official_index(document['items'])
        else:
            if document is not None:
                self._validate_official_index(document)
            # O marcador, quando presente, estabelece a ordem causal desse item
            # inclusive se reconstruímos um índice ausente com relógio empatado.
            index = self._rebuild_official_index(scope, set(recovered))
        if not versioned or recovered:
            index.update(recovered)
            self._write_official_index(scope, index)
        if pending is not None:
            # Sem recibo, a operação foi interrompida antes de preservá-lo.
            # Se o índice já foi atualizado, aplicar a mesma identidade é idempotente.
            self.storage.replace(pending_key, canonical(None))
        return index

    def _official_observation(self, scope: str, identity: str, digest: str) -> Observation:
        receipt = self._load_receipt(scope, digest)
        for result in receipt.results:
            observation = result.observation
            if (
                observation is not None
                and self._is_official(observation)
                and self._official_key(observation.item) == identity
            ):
                self._verify(observation)
                return observation
        raise SourceIntegrityError('Índice oficial aponta para recibo de outro item ou origem.')

    def _record(
        self,
        receipt: ObservationReceipt,
        pointer: str,
        *,
        official_index: dict[str, str] | None = None,
        observation: Observation | None = None,
    ) -> str:
        data = canonical(receipt.model_dump(mode='json'))
        digest = sha256_bytes(data)
        base = self._base(receipt.scope)
        key = f'{base}/receipts/{digest}.json'
        official_identity = None
        if official_index is not None and observation is not None and self._is_official(observation):
            official_identity = self._official_key(observation.item)
            # O marcador vem primeiro. Uma falha após criar o recibo será reconciliada
            # mesmo quando o índice anterior existe e contém outras edições oficiais.
            self.storage.replace(f'{base}/official-pending.json', canonical({official_identity: digest}))
        self.storage.create(key, data)
        if self.storage.read(key) != data:
            raise SourceIntegrityError('Recibo imutável diverge dos bytes publicados.')
        if official_index is not None and official_identity is not None:
            official_index[official_identity] = digest
            self._write_official_index(receipt.scope, official_index)
            self.storage.replace(f'{base}/official-pending.json', canonical(None))
        self.storage.replace(f'{base}/{pointer}.json', canonical({'sha256': digest, 'edition_id': receipt.edition_id}))
        return digest

    def _previous(self, scope: str) -> dict[str, Observation]:
        found = {}
        for pointer in ('current', 'checkpoint'):
            loaded = self._read_receipt(scope, pointer)
            if loaded:
                found.update({r.key: r.observation for r in loaded[0].results if r.observation is not None})
        return found

    @staticmethod
    def _same(item: AcquisitionItem, old: Observation) -> bool:
        return (item.url, item.name, item.member, item.catalog_revision, item.catalog_date, item.expected_sha256) == (
            old.item.url,
            old.item.name,
            old.item.member,
            old.item.catalog_revision,
            old.item.catalog_date,
            old.item.expected_sha256,
        )

    def plan(self, scope: str, items: Sequence[AcquisitionItem]) -> dict[str, State]:
        """Classifica a seleção sem rede; somente aquisição/revalidação prova frescor."""
        self._check_selection(items)
        previous = self._previous(scope)
        return {
            item.key: (
                'unavailable'
                if not item.available
                else 'new'
                if item.key not in previous
                else 'requery_required'
                if self._same(item, previous[item.key])
                else 'version_changed'
            )
            for item in items
        }

    def replay(self, scope: str, *, receipt_sha256: str | None = None) -> OfflineReplay:
        """Recupera edição completa atual ou explicitamente fixada, conferindo todos os objetos."""
        if receipt_sha256 is None:
            loaded = self._read_receipt(scope, 'current')
            if loaded is None:
                raise SourceUnavailableError('Coleção sem edição completa preservada.')
            receipt, receipt_sha256 = loaded
        else:
            if not _SHA.fullmatch(receipt_sha256):
                raise ValueError('SHA-256 de recibo inválido.')
            receipt = self._load_receipt(scope, receipt_sha256)
            if not receipt.complete:
                raise SourceIntegrityError('Recibo fixado não representa uma coleção completa.')
        for result in receipt.results:
            assert result.observation is not None
            self._verify(result.observation)
        return OfflineReplay(receipt, receipt_sha256)

    def acquire(
        self, scope: str, items: Sequence[AcquisitionItem], *, force_refresh: bool = False
    ) -> ObservationReceipt:
        """Atualiza seleção explícita; checkpoint sobreviverá à falha sem promover lote incompleto."""
        selection = tuple(items)
        self._check_selection(selection)
        stage = self.workdir / self._base(scope)
        with extraction_lock(stage):
            previous = self._previous(scope)
            official_index = self._official_index(scope) if not isinstance(self.transport, HttpClient) else {}
            results: dict[str, ItemResult] = {}
            started = aware(self.now())

            def snapshot() -> ObservationReceipt:
                return ObservationReceipt(
                    source=self.source,
                    scope=scope,
                    selection=selection,
                    results=tuple(results[item.key] for item in selection if item.key in results),
                    observed_at=started,
                )

            def acquire_item(item: AcquisitionItem, selected: SelectedSource | None = None) -> ItemResult:
                return self._acquire_item(
                    stage / item.key,
                    scope,
                    item,
                    previous.get(item.key),
                    force_refresh,
                    official_index.get(self._official_key(item)),
                    selected,
                )

            def record(result: ItemResult) -> None:
                results[result.key] = result
                self._record(snapshot(), 'checkpoint', official_index=official_index, observation=result.observation)

            if isinstance(self.transport, AcquisitionSources) and self.transport.mirror is not None:
                sources = self.transport

                def operation(selected: SelectedSource) -> None:
                    # Reinicia a seleção ao trocar de origem, preservando a base oficial
                    # já registrada e o custo da tentativa interrompida.
                    discarded = results.copy()
                    results.clear()
                    official_terminal_failure = False
                    for item in selection:
                        result = acquire_item(item, selected)
                        prior = discarded.get(item.key)
                        if prior is not None:
                            observation = prior.observation
                            result = result.model_copy(
                                update={
                                    'failed_bytes': result.failed_bytes
                                    + prior.failed_bytes
                                    + (observation.transferred_bytes if observation else 0),
                                    'failed_calls': result.failed_calls
                                    + prior.failed_calls
                                    + (observation.calls if observation else 0),
                                    'failed_http_requests': result.failed_http_requests
                                    + prior.failed_http_requests
                                    + (observation.http_requests if observation else 0),
                                    'failed_ftp_sessions': result.failed_ftp_sessions
                                    + prior.failed_ftp_sessions
                                    + (observation.ftp_sessions if observation else 0),
                                    'failed_seconds': result.failed_seconds
                                    + prior.failed_seconds
                                    + (observation.elapsed_seconds if observation else 0),
                                    'discarded_objects_created': result.discarded_objects_created
                                    + prior.discarded_objects_created
                                    + int(observation is not None and observation.object_created),
                                    'discarded_objects_reused': result.discarded_objects_reused
                                    + prior.discarded_objects_reused
                                    + int(observation is not None and not observation.object_created),
                                }
                            )
                        record(result)
                        if selected.origin == 'oficial' and result.error is not None:
                            if result.error != 'connection':
                                official_terminal_failure = True
                            elif sources.mode == 'auto' and not official_terminal_failure:
                                raise SourceConnectionError('Conexão oficial interrompida durante a coleção.')

                sources.run(operation)
            else:
                with ThreadPoolExecutor(max_workers=self.policy.workers) as pool:
                    futures = [pool.submit(acquire_item, item) for item in selection]
                    for future in as_completed(futures):
                        record(future.result())
            receipt = snapshot()
            origins = {r.observation.original.origin for r in receipt.results if r.observation}
            if isinstance(self.transport, AcquisitionSources) and len(origins) > 1:
                raise SourceIntegrityError('Coleção com origens misturadas; promoção recusada.')
            if receipt.complete:
                for result in receipt.results:
                    assert result.observation is not None
                    self._verify(result.observation)
                self._record(receipt, 'current')
            return receipt

    def _check_selection(self, items: Sequence[AcquisitionItem]) -> None:
        if not items or len(items) > self.policy.max_items or len({item.key for item in items}) != len(items):
            raise ValueError('Coleção vazia, acima do limite ou com chaves repetidas.')

    def _acquire_item(
        self,
        stage: Path,
        scope: str,
        item: AcquisitionItem,
        old: Observation | None,
        force: bool,
        official_digest: str | None,
        selected: SelectedSource | None,
    ) -> ItemResult:
        if not item.available:
            return ItemResult(key=item.key, state='unavailable', error='not-listed')
        started = aware(self.now())
        clock = time.monotonic()
        metrics = _Metrics()
        fresh = (
            old is not None
            and self._same(item, old)
            and not force
            and started - aware(old.full_download_at) < self.policy.full_refresh_after
        )
        try:
            stage.mkdir(parents=True, exist_ok=True)
            if force:
                self._discard(stage)
            with measure_network(metrics.network):
                if isinstance(self.transport, HttpClient):
                    original, path, proof = self._http(stage, item, old if fresh else None, metrics)
                else:
                    official = (
                        self._official_observation(scope, self._official_key(item), official_digest)
                        if official_digest is not None
                        and isinstance(self.transport, AcquisitionSources)
                        and self.transport.mode != 'oficial'
                        else None
                    )
                    original, path, proof = self._transport(
                        stage,
                        item,
                        self.transport,
                        not fresh or not self.policy.conditional,
                        metrics,
                        official,
                        selected,
                    )
            _safe_url(original.url)
            if original.byte_size < item.min_bytes or original.byte_size > self.policy.max_bytes:
                raise SourceIntegrityError('Original fora dos limites declarados.')
            if item.expected_sha256 and original.sha256 != item.expected_sha256:
                self._discard(stage)
                raise SourceIntegrityError('Original diverge do SHA-256 esperado.')
            if self.policy.require_confirmed and not original.confirmation_valid:
                raise SourceIntegrityError('Fonte exige confirmação oficial da edição.')
            object_key = self._object_key(item, original.sha256)
            created = False
            if path is not None:
                created = self.storage.create(object_key, path)
            observed = aware(self.now())
            observation = Observation(
                item=item,
                original=original,
                object_key=object_key,
                observed_at=observed,
                full_download_at=(
                    old.full_download_at
                    if old and original.sha256 == old.original.sha256 and path is None
                    else min(aware(original.downloaded_at), observed)
                ),
                verification=proof,
                object_created=created,
                transferred_bytes=metrics.transferred,
                resumed_bytes=metrics.resumed,
                calls=metrics.calls,
                http_requests=metrics.network.http_requests,
                ftp_sessions=metrics.network.ftp_sessions,
                elapsed_seconds=time.monotonic() - clock,
            )
            self._verify(observation)
            self._discard(stage)
            (stage / 'download').unlink(missing_ok=True)
            state: State = (
                'new'
                if old is None
                else ('validated_reused' if original.sha256 == old.original.sha256 else 'version_changed')
            )
            return ItemResult(key=item.key, state=state, observation=observation)
        except SourceUnavailableError:
            return ItemResult(
                key=item.key,
                state='unavailable',
                error='source-unavailable',
                failed_bytes=metrics.transferred,
                failed_calls=metrics.calls,
                failed_http_requests=metrics.network.http_requests,
                failed_ftp_sessions=metrics.network.ftp_sessions,
                failed_seconds=time.monotonic() - clock,
            )
        except (GatewayError, OSError, ValueError) as exc:
            error = (
                'connection'
                if isinstance(exc, SourceConnectionError)
                else 'storage'
                if isinstance(exc, StorageError)
                else 'integrity'
                if isinstance(exc, SourceIntegrityError)
                else 'acquisition'
            )
            return ItemResult(
                key=item.key,
                state='failed',
                error=error,
                failed_bytes=metrics.transferred,
                failed_calls=metrics.calls,
                failed_http_requests=metrics.network.http_requests,
                failed_ftp_sessions=metrics.network.ftp_sessions,
                failed_seconds=time.monotonic() - clock,
            )

    def _http(
        self, stage: Path, item: AcquisitionItem, old: Observation | None, metrics: _Metrics
    ) -> tuple[SourceFile, Path | None, tuple[str, ...]]:
        client = self.transport
        assert isinstance(client, HttpClient)
        if item.member is not None:
            raise ValueError('ZIP seletivo exige transporte de faixas de arquivo.')
        headers = {}
        if old and self.policy.conditional and old.original.validators and _strong_etag(old.original.validators.etag):
            headers['If-None-Match'] = old.original.validators.etag or ''
        metadata = None
        try:
            metrics.calls += 1
            metadata = client.head(item.url, headers=headers, refresh=True, use_cache=False)
        except HttpStatusError as exc:
            if exc.status not in (405, 501):
                raise
        if metadata and metadata.status == 304:
            if not old or not headers or metadata.url != item.url:
                raise SourceIntegrityError('304 sem uma identidade local forte.')
            expected = old.original.validators
            assert expected is not None
            returned = metadata.headers.get('etag')
            size = metadata.headers.get('content-length')
            version = metadata.headers.get('x-amz-version-id')
            if (
                (returned is not None and returned != expected.etag)
                or (size is not None and (not size.isdecimal() or int(size) != old.original.byte_size))
                or (version is not None and version != expected.version_id)
            ):
                raise SourceIntegrityError('304 diverge da edição observada.')
            self._verify(old)
            return old.original, None, ('sha256-local', 'strong-etag-304')
        tag = metadata.headers.get('etag') if metadata else None
        version = metadata.headers.get('x-amz-version-id') if metadata else None
        size_text = metadata.headers.get('content-length') if metadata else None
        total = int(size_text) if size_text is not None and size_text.isdecimal() else None
        path = stage / 'download'
        if (
            metadata
            and self.policy.resume
            and total is not None
            and self.policy.range_bytes < total <= self.policy.max_bytes
            and _strong_etag(tag)
            and metadata.headers.get('accept-ranges', '').lower() == 'bytes'
        ):
            assert tag is not None
            chunk = min(self.policy.range_bytes, client.policy.max_response_bytes)
            identity = sha256_bytes(canonical([item.url, tag, version, total]))
            try:
                path = self._chunks(
                    stage,
                    total,
                    identity,
                    chunk,
                    lambda start, end: client.read_range(
                        item.url, start, end, total_size=total, expected_etag=tag, expected_version=version
                    ),
                    metrics,
                )
                digest = sha256_file(path)
                original = SourceFile(
                    item.artifact,
                    item.url,
                    digest,
                    aware(self.now()),
                    total,
                    RemoteValidators(metadata.headers.get('last-modified'), total, tag, version),
                )
                return original, path, ('sha256', 'content-range', 'strong-etag')
            except SourceIntegrityError:
                self._discard(stage)
                metrics.resumed = 0
                path = stage / 'download'
        metrics.calls += 1
        result = client.download(
            item.url,
            path,
            max_bytes=self.policy.max_bytes,
            expected_sha256=item.expected_sha256,
            expected_etag=tag if _strong_etag(tag) else None,
            expected_version=version,
        )
        metrics.transferred += result.size
        self._discard(stage)
        original = SourceFile(
            item.artifact,
            result.url,
            result.sha256,
            result.fetched_at,
            result.size,
            RemoteValidators(result.last_modified, result.size, result.etag, result.version_id),
        )
        return original, path, result.verification

    @staticmethod
    def _discard(stage: Path) -> None:
        (stage / 'partial').unlink(missing_ok=True)
        (stage / 'partial.json').unlink(missing_ok=True)

    def _chunks(
        self, stage: Path, total: int, identity: str, chunk: int, read: Callable[[int, int], bytes], metrics: _Metrics
    ) -> Path:
        """Persiste apenas prefixo completo e hasheado; uma interrupção descarta excesso não atestado."""
        path, record = stage / 'partial', stage / 'partial.json'
        offset = 0
        digest = hashlib.sha256()
        try:
            previous = json.loads(record.read_bytes())
            offset = previous['offset']
            if (
                previous['identity'] != identity
                or type(offset) is not int
                or not 0 <= offset <= total
                or path.stat().st_size < offset
            ):
                raise ValueError
            with path.open('r+b') as stream:
                stream.truncate(offset)
                while block := stream.read(1024**2):
                    digest.update(block)
            if digest.hexdigest() != previous['sha256']:
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError):
            self._discard(stage)
            offset, digest = 0, hashlib.sha256()
        metrics.resumed += offset
        with path.open('ab') as stream:
            while offset < total:
                end = min(total, offset + chunk) - 1
                metrics.calls += 1
                data = read(offset, end)
                if len(data) != end - offset + 1:
                    raise SourceIntegrityError('Faixa parcial ou divergente.')
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                digest.update(data)
                offset += len(data)
                metrics.transferred += len(data)
                atomic_json(record, {'identity': identity, 'offset': offset, 'sha256': digest.hexdigest()})
        return path

    def _transport(
        self,
        stage: Path,
        item: AcquisitionItem,
        transport: Transport | AcquisitionSources,
        force: bool,
        metrics: _Metrics,
        official: Observation | None,
        selected: SelectedSource | None,
    ) -> tuple[SourceFile, Path | None, tuple[str, ...]]:
        configured = transport.official if isinstance(transport, AcquisitionSources) else transport
        if unquote(configured.url(item.name)) != unquote(item.url):
            raise ValueError('URL do item diverge da origem de transporte.')
        if item.member is not None:
            if isinstance(transport, AcquisitionSources):
                raise ValueError('ZIP seletivo exige uma origem de transporte explícita.')
            return self._zip(stage, item, transport, metrics)
        if self.policy.resume and item.expected_sha256 and not isinstance(transport, AcquisitionSources):
            metrics.calls += 1
            validators = transport.metadata(item.name)
            total = validators.size
            if total is not None and self.policy.range_bytes < total <= self.policy.max_bytes:
                identity = sha256_bytes(canonical([item.url, total, item.expected_sha256]))
                try:
                    path = self._chunks(
                        stage,
                        total,
                        identity,
                        self.policy.range_bytes,
                        lambda start, end: transport.read_range(item.name, start, end),
                        metrics,
                    )
                    if sha256_file(path) != item.expected_sha256:
                        raise SourceIntegrityError('SHA-256 final diverge após retomada FTP.')
                    metrics.calls += 1
                    if transport.metadata(item.name) != validators:
                        raise SourceIntegrityError('Edição mudou durante as faixas FTP.')
                    observed = aware(self.now())
                    confirmed = is_official_url(item.url, item.name)
                    original = SourceFile(
                        item.name,
                        item.url,
                        item.expected_sha256,
                        observed,
                        total,
                        validators,
                        origin='oficial' if confirmed else None,
                        official_url=item.url,
                        confirmed=confirmed,
                        confirmed_at=observed if confirmed else None,
                        confirmation_reason='Obtido do oficial e SHA-256 esperado conferido.' if confirmed else None,
                    )
                    return original, path, ('sha256', 'expected-sha256', 'ftp-range')
                except SourceIntegrityError:
                    self._discard(stage)
                    metrics.resumed = 0
                except SourceConnectionError:
                    # REST incompatível ou esgotado: tentar transferência integral.
                    # Conservar o prefixo para outra execução se a transferência falhar.
                    metrics.resumed = 0
        metrics.calls += 1
        cache = FileCache(stage / 'cache', transport, max_bytes=self.policy.max_bytes, now=self.now)
        if official is not None:
            source = official.original
            configured_url = configured.url(source.filename)
            if source.url != configured_url and unquote(source.url) == unquote(configured_url):
                source = replace(source, url=configured_url, official_url=configured_url)
            cache.restore_official(source, lambda: self.storage.open(official.object_key))
        downloaded = False

        def observe_transfer(size: int) -> None:
            nonlocal downloaded
            downloaded = True
            metrics.transferred += size

        path, original = cache.acquire(
            item.name,
            min_bytes=item.min_bytes,
            force_transfer=force,
            require_current=True,
            observe_transfer=observe_transfer,
            selected=selected,
        )
        if original.url != item.url and unquote(original.url) == unquote(item.url):
            original = replace(
                original,
                url=item.url,
                official_url=item.url if original.official_url == original.url else original.official_url,
            )
        if not downloaded and (
            original.origin != 'espelho' or not original.validators or not _strong_etag(original.validators.etag)
        ):
            raise SourceIntegrityError('Cópia anterior sem revalidação forte na execução atual.')
        self._discard(stage)
        return original, path, ('sha256', 'file-cache', 'remote-validation')

    def _zip(
        self, stage: Path, item: AcquisitionItem, transport: Transport, metrics: _Metrics
    ) -> tuple[SourceFile, Path, tuple[str, ...]]:
        metrics.calls += 1
        before = transport.metadata(item.name)
        if before.size is None:
            raise SourceIntegrityError('ZIP remoto sem tamanho para seleção de membro.')
        metrics.calls += 1
        members = list_members(transport, item.name, before.size)
        matching = [member for member in members if member.name == item.member]
        if len(matching) != 1:
            raise SourceUnavailableError('Membro ZIP ausente ou ambíguo.')
        member = matching[0]
        if member.crc32 is None:
            raise SourceIntegrityError('Membro sem CRC verificável.')
        path = stage / 'download'
        metrics.calls += 1
        fetch_member_into(transport, item.name, member, path, max_member_bytes=self.policy.max_bytes)
        metrics.transferred += member.compressed_size
        metrics.calls += 1
        if transport.metadata(item.name) != before:
            raise SourceIntegrityError('Metadados do ZIP mudaram durante a aquisição do membro.')
        metrics.calls += 1
        if list_members(transport, item.name, before.size) != members:
            raise SourceIntegrityError('Inventário do ZIP mudou durante a aquisição do membro.')
        source = SourceFile(
            item.artifact,
            item.url,
            sha256_file(path),
            aware(self.now()),
            path.stat().st_size,
            RemoteValidators(before.modified, member.uncompressed_size, crc32=member.crc32),
        )
        return source, path, ('sha256', 'zip-member-crc', 'zip-inventory-after')
