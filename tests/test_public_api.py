"""A API de repetição e o erro de fonte fora do ar são públicos no pacote (#17, CA02 e CA06)."""

import datasus_gateway_core
from datasus_gateway_core import GatewayError, LimitedReceiver, SourceConnectionError, retry_call
from datasus_gateway_core.errors import SourceConnectionError as ErrorsSourceConnectionError
from datasus_gateway_core.transport import LimitedReceiver as TransportLimitedReceiver
from datasus_gateway_core.transport import retry_call as transport_retry_call


def test_retry_api_is_exported_from_package():
    for name in ('SourceConnectionError', 'retry_call', 'LimitedReceiver'):
        assert name in datasus_gateway_core.__all__
    assert SourceConnectionError is ErrorsSourceConnectionError
    assert retry_call is transport_retry_call
    assert LimitedReceiver is TransportLimitedReceiver
    assert issubclass(SourceConnectionError, GatewayError)
