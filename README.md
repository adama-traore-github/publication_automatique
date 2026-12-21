# TikTok Publishing Pipeline

Pipeline de publication automatique sur TikTok (vidéos, carrousels d'images).

## Fonctionnalités

- Publication de vidéos
- Publication de carrousels d'images
- Ajout de titre, description, hashtags, etc.
- Déclenchement manuel via API
- Déclenchement via webhook

## Structure du projet

```
Tiktok/
├── app/
│   ├── __init__.py
│   ├── main.py          # FastAPI app & endpoints
│   ├── tiktok_client.py # Client API TikTok
│   ├── models.py        # Pydantic models
│   └── services/
│       └── publisher.py # Logique de publication
├── docker/
│   └── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── TUTORIAL_TOKEN.md     # Obtenir et rafraîchir les tokens OAuth
├── refresh_token.py      # Rafraîchit le access token
├── .env.example
└── README.md
```

## Installation

```bash
# Build Docker
docker compose up --build

# Ou avec docker-compose (v1)
# docker-compose up --build

# Ou en local
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Endpoints API

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/publish/video` | Publier une vidéo |
| POST | `/publish/carousel` | Publier un carrousel d'images |
| POST | `/webhook` | Recevoir un webhook de déclenchement |
| GET | `/health` | Health check |

## Variables d'environnement

Voir `.env.example` pour la configuration requise.

## Tokens TikTok (OAuth)

- `TIKTOK_ACCESS_TOKEN` : expire après **~2 heures** (valeur `expires_in`).
- `TIKTOK_REFRESH_TOKEN` : expire après **~180 jours** (`refresh_token_expires_in`) et est **roté à chaque rafraîchissement** — il faut toujours conserver la nouvelle valeur.
- `TIKTOK_OPEN_ID` : identifiant du compte TikTok/Login Kit du compte à publier.

Le flux OAuth complet (authorization code, scopes, cron de rafraîchissement via `refresh_token.py`) est décrit dans [TUTORIAL_TOKEN.md](TUTORIAL_TOKEN.md).

## Exemple d'utilisation

### Publier un carrousel

```bash
curl -X POST http://localhost:8000/publish/carousel \
  -H "Content-Type: application/json" \
  -d '{
    "images": [
      "https://exemple.com/1.jpg",
      "https://exemple.com/2.jpg",
      "https://exemple.com/3.jpg"
    ],
    "title": "Mon super carrousel 🚀",
    "description": "Une description plus longue pour compléter le titre.",
    "privacy_level": "PUBLIC_TO_EVERYONE"
  }'
```

### Publier une vidéo

```bash
curl -X POST http://localhost:8000/publish/video \
  -H "Content-Type: application/json" \
  -d '{
    "video_url": "https://exemple.com/video.mp4",
    "description": "Une description plus longue pour compléter le titre.",
    "privacy_level": "PUBLIC_TO_EVERYONE"
  }'
```

### Webhook

```bash
# Carrousel ("carrousel" est accepté aussi)
curl -X POST http://localhost:8000/webhook \
  -H "Content-Type: application/json" \
  -d '{
    "content_type": "carousel",
    "images": ["https://exemple.com/1.jpg", "https://exemple.com/2.jpg"],
    "title": "Contenu du webhook"
  }'
```

Le webhook exige `video_url` sans `images` pour `video`, et `images` sans `video_url` pour `carousel` (sinon 422).
