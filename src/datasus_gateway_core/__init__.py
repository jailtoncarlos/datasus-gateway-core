"""Aquisição comum dos dados públicos do DATASUS.

Transporte FTP, leitura DBC/DBF, armazenamento por hash e proveniência, sem regras
de nenhum sistema. Famílias, leiautes, DTOs e o manifesto F01 ficam em cada gateway.
"""

from datasus_gateway_core.dbc import (
    DEFAULT_MAX_DBF_BYTES,
    declared_dbf_size,
    read_dbc,
    read_dbf,
    read_dbf_field_descriptors,
    read_dbf_fields,
)
from datasus_gateway_core.errors import GatewayError, LayoutError, SourceIntegrityError, SourceUnavailableError
from datasus_gateway_core.provenance import Batch, Listing, SourceFile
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
from datasus_gateway_core.transport import FtpTransport, LocalTransport, RemoteValidators, RetryPolicy, Transport
from datasus_gateway_core.zipremote import Member, MemberPlan, fetch_member, list_members, plan_members

__version__ = '0.1.0'

__all__ = [
    'DEFAULT_MAX_DBF_BYTES',
    'Batch',
    'FileCache',
    'FtpTransport',
    'GatewayError',
    'LayoutError',
    'Listing',
    'LocalTransport',
    'Member',
    'MemberPlan',
    'RemoteValidators',
    'RetryPolicy',
    'SourceFile',
    'SourceIntegrityError',
    'SourceUnavailableError',
    'Transport',
    'atomic_json',
    'atomic_write',
    'canonical',
    'declared_dbf_size',
    'extraction_lock',
    'fetch_member',
    'list_members',
    'plan_members',
    'read_dbc',
    'read_dbf',
    'read_dbf_field_descriptors',
    'read_dbf_fields',
    'sha256_bytes',
    'sha256_file',
    'validate_parts',
    'verify_object',
]
