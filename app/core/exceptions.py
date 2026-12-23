"""Exceptions métier découplées de la couche HTTP et des SDK externes.

Les adaptateurs et services lèvent ces erreurs ; `app/main.py` les convertit ensuite
en codes HTTP (422, 502, 503).
"""


class AppError(Exception):
    """Racine des erreurs applicatives (permet aussi le rattrapage unifié dans les jobs)."""


class ExternalServiceError(AppError):
    """Erreur retournée par une API tierce (sans fuite de secrets)."""


class ConfigurationError(AppError):
    """Erreur de configuration serveur manquante ou invalide."""


class MediaValidationError(AppError):
    """Erreur de validation sur un média soumis par le client."""
