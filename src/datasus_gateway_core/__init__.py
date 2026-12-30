"""Aquisição comum dos dados públicos do DATASUS.

Transporte FTP, leitura DBC/DBF, armazenamento por hash e proveniência, sem regras
de nenhum sistema. Famílias, leiautes, DTOs e a montagem do manifesto ficam em cada gateway.
"""

from datasus_gateway_core.dbc import (
    DEFAULT_MAX_DBF_BYTES,
    declared_dbf_size,
    read_dbc,
    read_dbf,
    read_dbf_field_descriptors,
    read_dbf_fields,
)
from datasus_gateway_core.errors import (
    GatewayError,
    LayoutError,
    SourceConnectionError,
    SourceIntegrityError,
    SourceUnavailableError,
)
from datasus_gateway_core.http import HttpClient, HttpDownload, HttpPolicy, HttpResponse, HttpStatusError
from datasus_gateway_core.https import HttpsTransport
from datasus_gateway_core.incremental import (
    AcquisitionItem,
    IncrementalAcquirer,
    IncrementalPolicy,
    ObservationReceipt,
    OfflineReplay,
    inventory_items,
)
from datasus_gateway_core.provenance import Batch, ConfirmationBasis, Listing, SourceFile
from datasus_gateway_core.sources import AcquisitionSources, SelectedSource, datasus_sources
from datasus_gateway_core.storage import (
    FileCache,
    atomic_json,
    atomic_write,
    canonical,
    extraction_lock,
    sha256_bytes,
    sha256_file,
    validate_parts,
    verify_object,
)
from datasus_gateway_core.transport import (
    FtpTransport,
    LimitedReceiver,
    LocalTransport,
    RemoteValidators,
    RetryPolicy,
    Transport,
    retry_call,
)
from datasus_gateway_core.zipremote import (
    Member,
    MemberPlan,
    fetch_member,
    fetch_member_into,
    list_members,
    plan_members,
)

__version__ = '0.2.0'

__all__ = [
    'DEFAULT_MAX_DBF_BYTES',
    'AcquisitionItem',
    'AcquisitionSources',
    'Batch',
    'ConfirmationBasis',
    'FileCache',
    'FtpTransport',
    'GatewayError',
    'HttpClient',
    'HttpDownload',
    'HttpPolicy',
    'HttpResponse',
    'HttpStatusError',
    'HttpsTransport',
    'IncrementalAcquirer',
    'IncrementalPolicy',
    'LimitedReceiver',
    'LayoutError',
    'Listing',
    'LocalTransport',
    'Member',
    'MemberPlan',
    'ObservationReceipt',
    'OfflineReplay',
    'RemoteValidators',
    'RetryPolicy',
    'SelectedSource',
    'SourceConnectionError',
    'SourceFile',
    'SourceIntegrityError',
    'SourceUnavailableError',
    'Transport',
    'atomic_json',
    'atomic_write',
    'canonical',
    'datasus_sources',
    'declared_dbf_size',
    'extraction_lock',
    'fetch_member',
    'fetch_member_into',
    'inventory_items',
    'list_members',
    'plan_members',
    'read_dbc',
    'read_dbf',
    'read_dbf_field_descriptors',
    'read_dbf_fields',
    'retry_call',
    'sha256_bytes',
    'sha256_file',
    'validate_parts',
    'verify_object',
]
