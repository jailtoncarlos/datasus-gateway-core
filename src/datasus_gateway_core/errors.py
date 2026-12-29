"""Erros comuns da aquisição; cada gateway pode especializá-los."""


class GatewayError(Exception):
    """Falha de aquisição ou leitura que o chamador deve tratar."""


class SourceUnavailableError(GatewayError):
    """A fonte não publica o arquivo pedido, ou não há cópia local para o modo offline."""


class SourceIntegrityError(GatewayError):
    """Bytes, tamanho, hash ou estrutura divergem do esperado."""


class LayoutError(GatewayError):
    """O arquivo não tem os campos ou o formato que o chamador exige."""


class SourceConnectionError(GatewayError):
    """A fonte está inacessível ou interrompeu a transferência; admite nova tentativa."""


class StorageError(GatewayError):
    """O armazenamento das camadas recusou a operação ou não respondeu."""


class ObjectNotFoundError(StorageError, FileNotFoundError):
    """Não há objeto com essa chave no armazenamento."""


class ManifestError(GatewayError, ValueError):
    """O manifesto não segue o contrato e não deve ser entregue nem publicado."""
