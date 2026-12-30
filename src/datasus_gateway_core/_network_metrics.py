"""Contagem opcional de tentativas de rede, isolada por execução de item."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal


@dataclass
class NetworkAttempts:
    """Requisições HTTP e tentativas de sessão FTP efetivamente iniciadas."""

    http_requests: int = 0
    ftp_sessions: int = 0


_active: ContextVar[NetworkAttempts | None] = ContextVar('network_attempts', default=None)


@contextmanager
def measure_network(attempts: NetworkAttempts) -> Iterator[None]:
    """Ativa uma contagem durante a operação corrente, inclusive seus retries."""
    token = _active.set(attempts)
    try:
        yield
    finally:
        _active.reset(token)


def record_network(protocol: Literal['http', 'ftp']) -> None:
    """Registra tentativa sem reter URL, cabeçalhos ou dados."""
    attempts = _active.get()
    if attempts is not None:
        if protocol == 'http':
            attempts.http_requests += 1
        else:
            attempts.ftp_sessions += 1
