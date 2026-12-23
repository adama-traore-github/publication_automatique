"""Utilitaires HTTP partagés entre les adaptateurs d'API externes."""

import httpx


def safe_json_error_summary(resp: httpx.Response) -> str:
    """Extrait `code` / `message` d'une erreur JSON sans exposer de secrets."""
    try:
        body = resp.json()
    except ValueError:
        return "réponse non-JSON"
    # On ignore volontairement tout le reste du corps pour ne pas fuiter de tokens ou d'infos sensibles
    err = body.get("error", {}) if isinstance(body, dict) else {}
    code = err.get("code", "unknown")
    message = err.get("message", "")
    return f"{code} - {message}" if message else str(code)
