"""Application errors mapped to HTTP responses by the API layer."""


class DocumentError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class WriteNotAllowed(DocumentError):
    def __init__(self, message: str = "Document uploads and deletion are disabled in the hosted portfolio demo.") -> None:
        super().__init__(message, status_code=403)


class DocumentNotFound(DocumentError):
    def __init__(self, message: str = "Document not found or no longer available.") -> None:
        super().__init__(message, status_code=404)


class GatewayError(Exception):
    """Cloud AI failed. Callers should surface the message and use extractive fallback."""


class RetrievalUnavailable(GatewayError):
    """Semantic retrieval failed before generation. Lexical retrieval may replace it only when authorized."""
