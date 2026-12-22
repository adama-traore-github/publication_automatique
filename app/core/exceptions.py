"""Exceptions métier découplées de la couche HTTP et des SDK externes."""


class AppError(Exception):
    """Racine des erreurs applicatives."""


class ExternalServiceError(AppError):
    """Erreur retournée par une API tierce (sans fuite de secrets)."""


class ConfigurationError(AppError):
    """Erreur de configuration serveur manquante ou invalide."""


class MediaValidationError(AppError):
    """Erreur de validation sur un média soumis par le client."""
