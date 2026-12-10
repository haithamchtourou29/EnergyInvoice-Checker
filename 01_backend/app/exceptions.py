# File: backend/app/exceptions.py
"""
Exceptions explicites du pipeline d'extraction.
Aucun fallback caché — chaque erreur est traçable et transparente.
"""


class PPOCRUnavailableError(Exception):
    """Levée quand PaddleOCR (Kaggle ou local) est injoignable."""

    def __init__(self, detail: str, endpoint: str = ""):
        self.detail = detail
        self.endpoint = endpoint
        super().__init__(detail)
