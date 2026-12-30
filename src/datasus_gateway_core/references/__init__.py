"""Edições oficiais observadas, distribuídas com o pacote para estudo reproduzível."""

import gzip
import zlib
from importlib.resources import files
from typing import Literal

from datasus_gateway_core.domains import DomainError, DomainStandard

ReferenceEdition = Literal[
    'ibge-202612',
    'sigtap-202607',
    'competencias-sigtap-20261230',
    'cnes-202607',
    'cbo-20261230',
    'sia-20261230',
    'sih-20261230',
    'sim-20261230',
    'siscan-20261230',
    'ingestao-g0-20261212',
]

PACKAGED_EDITIONS: tuple[ReferenceEdition, ...] = (
    'ibge-202612',
    'sigtap-202607',
    'competencias-sigtap-20261230',
    'cnes-202607',
    'cbo-20261230',
    'sia-20261230',
    'sih-20261230',
    'sim-20261230',
    'siscan-20261230',
    'ingestao-g0-20261212',
)


def read_packaged_standard(edition: ReferenceEdition) -> DomainStandard:
    """Carrega e valida a edição solicitada, inclusive integridade dos registros."""
    if edition not in PACKAGED_EDITIONS:
        raise DomainError('Edição de referência empacotada desconhecida.')
    try:
        data = files(__package__).joinpath(f'{edition}.json.gz').read_bytes()
        return DomainStandard.model_validate_json(gzip.decompress(data))
    except (OSError, ValueError, EOFError, zlib.error):
        raise DomainError('Edição de referência empacotada inválida.') from None
