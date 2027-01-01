# Social Publisher — TikTok & Facebook Publishing Pipeline

API FastAPI de publication sur TikTok et sur des Pages Facebook (texte, vidéos, image unique et carrousels photo).

## Fonctionnalités

- Publication de **vidéos locales** via `FILE_UPLOAD` (`POST /publish/video/upload`)
- Publication de **vidéos par URL vérifiée** via `PULL_FROM_URL` (`POST /publish/video`)
- Publication d'**image unique ou carrousel local** (1 à 35 images, conversion PNG→JPEG + hébergement temporaire sécurisé sur domaine vérifié) (`POST /publish/photos/upload`)
- Publication d'**image unique ou carrousel par URL vérifiée** (`POST /publish/carousel`)
- Déclenchement via webhook (`POST /webhook`)
- Authentification obligatoire par en-tête `X-API-Key` (fail-closed)
- Validation stricte des limites UTF-16 TikTok (`title` ≤ 90 et `description` ≤ 4000 pour les photos, `description` ≤ 2200 pour les vidéos)
- Routes légales & OAuth prêtes pour TikTok for Developers (`/terms`, `/privacy`, `/auth/callback`)
- Publication sur **Pages Facebook** via Meta Graph API (System User token permanent) : texte/lien, image unique, carrousel (2 à 10 photos), vidéo locale (+ miniature `thumb`), **Stories** photo/vidéo, **Reels** (publié / brouillon / programmé), **programmation** (`scheduled_publish_time`), **cache `page_token` TTL** (empreinte SHA-256), **diagnostic token** (`/facebook/token-check`) et **statistiques / insights quotidiens** (repli métrique par métrique, permission `read_insights`)
- Persistance **SQLite optionnelle** pour les jobs asynchrones (`JOBS_DB_PATH`), Infrastructure as Code (`render.yaml`), suite de tests `pytest` et CI GitHub Actions (`.github/workflows/ci.yml`)

## Structure du projet (architecture SOLID)

```
Tiktok/
├── app/
│   ├── core/
│   │   ├── config.py          # Settings typés centralisés (env)
│   │   ├── exceptions.py      # Exceptions métier découplées de HTTP
│   │   ├── limits.py          # Constantes de tailles et MIME partagées
│   │   └── security.py        # Auth X-API-Key fail-closed (temps constant)
│   ├── http/
│   │   └── uploads.py         # Helpers d'upload borné & MIME vidéo
│   ├── ports/
│   │   └── publisher.py       # Interfaces fines (Protocols : ISP / LSP / DIP)
│   ├── adapters/
│   │   ├── http_utils.py      # Résumé d'erreurs JSON sans fuite de secrets
│   │   ├── media_store.py     # Validation Pillow, JPEG/WebP, TTL (ImageStorage)
│   │   ├── tiktok_adapter.py  # API TikTok Content Posting & OAuth v2
│   │   └── facebook_adapter.py# Meta Graph API Pages Facebook
│   ├── services/
│   │   ├── jobs.py            # Jobs asynchrones bornés en mémoire (async_mode)
│   │   └── publishing.py      # Orchestration + registre webhook (OCP)
│   ├── routers/
│   │   ├── system.py          # /health, /terms, /privacy, /auth/callback, /media
│   │   ├── tiktok.py          # /publish/*, /webhook
│   │   └── facebook.py        # /facebook/*
│   ├── dependencies.py        # Câblage DI FastAPI & pool httpx partagé
│   ├── models.py              # Modèles Pydantic & validation UTF-16 TikTok
│   └── main.py                # Factory app, lifespan & handlers d'erreurs globaux
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── TUTORIAL_TOKEN.md          # Obtenir et rafraîchir les tokens OAuth TikTok
├── TUTORIAL_FACEBOOK.md       # Token permanent Meta Business (System User)
├── refresh_token.py           # Rafraîchit l'access token TikTok
├── .env.example
└── README.md
```

## Installation

```bash
# Docker
docker compose up --build

# Ou en local
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Variables d'environnement

Voir `.env.example` :

| Variable | Description |
|----------|-------------|
| `TIKTOK_ACCESS_TOKEN` | Token OAuth TikTok (expire ~2h) |
| `TIKTOK_OPEN_ID` | Identifiant du compte TikTok (optionnel) |
| `TIKTOK_CLIENT_KEY` / `TIKTOK_CLIENT_SECRET` | Requis pour `refresh_token.py` et `/auth/callback` |
| `TIKTOK_REFRESH_TOKEN` | Requis pour `refresh_token.py` (rotation à chaque appel) |
| `API_KEY` | Clé secrète obligatoire pour `X-API-Key` sur `/publish/*` et `/webhook` |
| `PUBLIC_BASE_URL` | URL HTTPS vérifiée dans TikTok Developer Portal (ex. `https://publication-automatique.onrender.com`) |
| `TIKTOK_REDIRECT_URI` | Callback OAuth enregistré dans Login Kit (défaut : `{PUBLIC_BASE_URL}/auth/callback`) |
| `MEDIA_TTL_SECONDS` | Rétention des images temporaires en secondes (défaut : `1800`) |
| `FB_SYSTEM_USER_TOKEN` | Token d'un *System User* Meta (recommandé : expiration *Jamais*) |
| `FB_PAGE_ID` | ID numérique de la Page Facebook par défaut (optionnel si passé en requête) |
| `FB_PAGE_ALIASES` | Mapping JSON optionnel `alias -> page_id` (ex. `{"page1":"123...","page2":"456..."}`) |
| `FB_GRAPH_VERSION` | Version Meta Graph API (défaut : `v22.0`) |
| `PORT` | Port HTTP d'écoute uvicorn dans Docker / Render (défaut : `8000`) |
| `JOBS_DB_PATH` | Chemin SQLite optionnel pour persister l'état des jobs async (défaut : mémoire uniquement) |

## Endpoints API

| Méthode | Endpoint | Auth | Description |
|---------|----------|------|-------------|
| `GET` | `/` | Non | Page d'accueil (Website URL) |
| `GET` | `/health` | Non | Health check & état config |
| `GET` | `/tiktok{token}.txt` | Non | Sert les fichiers de vérification de domaine TikTok à la racine |
| `GET` | `/terms` | Non | Conditions d'utilisation |
| `GET` | `/privacy` | Non | Politique de confidentialité |
| `GET` | `/auth/callback` | Non | Callback OAuth Login Kit (n'affiche jamais les tokens) |
| `GET` | `/media/{filename}` | Non | Sert temporairement les images uploadées pour `PULL_FROM_URL` |
| `POST` | `/publish/video/upload` | `X-API-Key` | Publie une vidéo locale (`FILE_UPLOAD`, MP4/MOV/WebM ≤ 200 Mo) |
| `POST` | `/publish/photos/upload` | `X-API-Key` | Publie 1 image ou un carrousel local (1 à 35, JPEG/WebP/PNG ≤ 20 Mo) |
| `POST` | `/publish/video` | `X-API-Key` | Publie une vidéo depuis une URL vérifiée (`PULL_FROM_URL`) |
| `POST` | `/publish/carousel` | `X-API-Key` | Publie 1 image ou un carrousel depuis des URLs vérifiées |
| `POST` | `/webhook` | `X-API-Key` | Webhook générique (`video`, `carousel`, `carrousel`, `image`, `photo`) |
| `GET` | `/facebook/pages` | `X-API-Key` | Liste les Pages Facebook accessibles (sans tokens) — ✅ testé |
| `GET` | `/facebook/token-check` | `X-API-Key` | Diagnostique les permissions actives du token Meta (`read_insights_granted`, Pages, sans secrets) — ✅ testé en live |
| `POST` | `/facebook/publish/text` | `X-API-Key` | Publie ou programme un texte (avec lien optionnel) — ⏳ non testé en live |
| `POST` | `/facebook/publish/photos/upload` | `X-API-Key` | Publie ou programme 1 image ou un carrousel (2 à 10, JPEG/WebP/PNG ≤ 10 Mo) — ✅ testé en live (carrousel 4 images) |
| `POST` | `/facebook/publish/video/upload` | `X-API-Key` | Publie ou programme une vidéo locale (MP4/MOV/WebM ≤ 200 Mo, `thumbnail` JPEG/PNG, `async_mode=true` → `202`) — ⏳ non testé en live |
| `POST` | `/facebook/publish/story/photo` | `X-API-Key` | Publie une Photo Story (`/photo_stories`, JPEG/WebP/PNG ≤ 10 Mo) — ⏳ non testé en live |
| `POST` | `/facebook/publish/story/video` | `X-API-Key` | Publie une Video Story (`/video_stories`, 9:16, 3–60 s recommandé, `async_mode=true` → `202`) — ✅ testé en live (`async_mode=true`, 1080×1920, 33 Mo, ~41s) |
| `POST` | `/facebook/publish/reel` | `X-API-Key` | Publie, met en brouillon (`draft=true`) ou programme un Reel (`/video_reels`, `thumbnail` JPEG/PNG, `async_mode=true` → `202`) — ✅ testé en live (publication + miniature) |
| `GET` | `/facebook/jobs/{job_id}` | `X-API-Key` | Consulte l'état d'un job asynchrone (`pending`, `running`, `completed`, `failed`) — ✅ testé en live |
| `PATCH` | `/facebook/posts/{post_id}` | `X-API-Key` | Modifie le texte (`message`) d'un post Facebook existant (médias non modifiables) — ✅ testé en live |
| `DELETE` | `/facebook/posts/{post_id}` | `X-API-Key` | Supprime un post Facebook existant — ⏳ non testé en live |
| `GET` | `/facebook/insights` | `X-API-Key` | Stats de base + courbes quotidiennes (`days` 1–90, repli métrique par métrique, requiert `read_insights`) — ✅ testé en live |
| `GET` | `/facebook/reels` | `X-API-Key` | Liste les derniers Reels publiés (`id`, vues, date, durée, `limit` 1–100) — ✅ testé en live |
| `GET` | `/facebook/reels/{video_id}/insights` | `X-API-Key` | Métriques détaillées d'un Reel (lectures, temps moyen, rétention, requiert `read_insights`) — ✅ testé en live |

## Contrainte TikTok importante

- **Vidéos** : `FILE_UPLOAD` (push binaire depuis le local) **et** `PULL_FROM_URL`.
- **Photos / Carrousels (`media_type: "PHOTO"`)** : TikTok n'accepte **que** `PULL_FROM_URL` depuis un domaine vérifié. Les fichiers envoyés sur `/publish/photos/upload` sont donc stockés temporairement (UUID aléatoire, métadonnées EXIF retirées, TTL 30 min) puis servis sur `PUBLIC_BASE_URL/media/{uuid}.(jpg|webp)`.
- En environnement non audité / Sandbox, `privacy_level` doit être `SELF_ONLY`.

## Exemples d'utilisation

### Publier une vidéo locale (`FILE_UPLOAD`)

```bash
curl -X POST https://publication-automatique.onrender.com/publish/video/upload \
  -H "X-API-Key: $API_KEY" \
  -F "file=@./video.mp4" \
  -F "description=Ma vidéo locale #exemple" \
  -F "privacy_level=SELF_ONLY"
```

### Publier une image unique locale

```bash
curl -X POST https://publication-automatique.onrender.com/publish/photos/upload \
  -H "X-API-Key: $API_KEY" \
  -F "files=@./photo.png" \
  -F "title=Titre court (<= 90 car.)" \
  -F "description=Description plus longue (<= 4000 car.)" \
  -F "privacy_level=SELF_ONLY"
```

### Publier un carrousel local

```bash
curl -X POST https://publication-automatique.onrender.com/publish/photos/upload \
  -H "X-API-Key: $API_KEY" \
  -F "files=@./1.jpg" \
  -F "files=@./2.jpg" \
  -F "files=@./3.webp" \
  -F "title=Mon carrousel" \
  -F "description=Légende complète." \
  -F "privacy_level=SELF_ONLY"
```

### Publier par URL vérifiée / Webhook

```bash
curl -X POST https://publication-automatique.onrender.com/webhook \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -d '{
    "content_type": "carousel",
    "images": ["https://publication-automatique.onrender.com/media/exemple1.jpg"],
    "title": "Titre court",
    "description": "Description détaillée.",
    "privacy_level": "SELF_ONLY"
  }'
```

Le flux OAuth complet (authorization code, scopes, cron de rafraîchissement via `refresh_token.py`) est décrit dans [TUTORIAL_TOKEN.md](TUTORIAL_TOKEN.md).

### Facebook Pages (Meta Graph API)

> **⚠️ Mode Live obligatoire (ne pas publier en mode Développement)** : si l'app Meta n'est **pas publiée en ligne (*Live*)**, les publications créées via l'API (Reels, vidéos, carrousels, posts) sont **bloquées pour le public** — seuls les **admins, développeurs et testeurs** de l'app peuvent les voir (vues plafonnées à ~0–3). Passe l'app en ligne via **Meta for Developers → Publier** avant d'utiliser le pipeline en production (détails dans [TUTORIAL_FACEBOOK.md](TUTORIAL_FACEBOOK.md#5-passer-lapp-en-ligne-live--obligatoire-avant-de-publier)).

> **Statut (2026-12-24)** : **Facebook opérationnel** pour la publication — `GET /facebook/pages`, `POST /facebook/publish/photos/upload` (carrousel 4 images JPEG, ~33s), `POST /facebook/publish/reel` (vidéo 1080×1920, 65s, 34 Mo + miniature PNG, ~3m25s), `POST /facebook/publish/story/video` (`async_mode=true`, vidéo 1080×1920, 65,3s, 33 Mo : ~21s upload + ~20s Meta), `GET /facebook/jobs/{job_id}` et `PATCH /facebook/posts/{post_id}` (édition de légende) validés en live sur Render. Prévoir un timeout client ≥ 300s pour les vidéos synchrones (ou passer `async_mode=true`). Les autres endpoints (`text`, `video/upload`, `story/photo`, `DELETE /facebook/posts/{post_id}`, programmation/brouillon) restent à valider en live.

```bash
# Lister les Pages accessibles (sans exposer les tokens)
curl -H "X-API-Key: $API_KEY" \
  https://publication-automatique.onrender.com/facebook/pages

# Publier un post texte (+ lien optionnel)
curl -X POST https://publication-automatique.onrender.com/facebook/publish/text \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -d '{"message": "Bonjour Facebook !", "link": "https://exemple.com"}'

# Publier une image unique ou un carrousel (2 à 10 photos)
curl -X POST https://publication-automatique.onrender.com/facebook/publish/photos/upload \
  -H "X-API-Key: $API_KEY" \
  -F "files=@./1.jpg" \
  -F "files=@./2.png" \
  -F "caption=Nouveau post !"

# Publier une vidéo locale (avec miniature optionnelle JPEG/PNG)
curl -X POST https://publication-automatique.onrender.com/facebook/publish/video/upload \
  -H "X-API-Key: $API_KEY" \
  -F "file=@./video.mp4" \
  -F "thumbnail=@./miniature.jpg" \
  -F "title=Titre vidéo" \
  -F "description=Description de la vidéo"

# Publier une Photo Story / Video Story
curl -X POST https://publication-automatique.onrender.com/facebook/publish/story/photo \
  -H "X-API-Key: $API_KEY" -F "file=@./story.jpg"

curl -X POST https://publication-automatique.onrender.com/facebook/publish/story/video \
  -H "X-API-Key: $API_KEY" -F "file=@./story.mp4"

# Publier ou programmer un Reel (mode asynchrone recommandé pour les grosses vidéos : HTTP 202 + job_id)
curl -X POST https://publication-automatique.onrender.com/facebook/publish/reel \
  -H "X-API-Key: $API_KEY" \
  -F "file=@./reel.mp4" \
  -F "thumbnail=@./miniature.png" \
  -F "description=Mon nouveau Reel !" \
  -F "async_mode=true" \
  -F "scheduled_publish_time=$(( $(date +%s) + 3600 ))"

# Suivre un job asynchrone (retourne pending / running / completed / failed)
curl -H "X-API-Key: $API_KEY" \
  https://publication-automatique.onrender.com/facebook/jobs/<job_id>

# Modifier le texte d'un post existant (médias non modifiables chez Meta)
curl -X PATCH https://publication-automatique.onrender.com/facebook/posts/<post_id> \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -d '{"message": "Texte mis à jour !"}'

# Supprimer un post existant
curl -X DELETE "https://publication-automatique.onrender.com/facebook/posts/<post_id>" \
  -H "X-API-Key: $API_KEY"

# Récupérer les stats et courbes quotidiennes de la Page (requiert read_insights)
curl -H "X-API-Key: $API_KEY" \
  "https://publication-automatique.onrender.com/facebook/insights?page_id=<page_id>&days=14"

# Diagnostiquer les permissions du token Meta actif (sans exposer les secrets)
curl -H "X-API-Key: $API_KEY" \
  "https://publication-automatique.onrender.com/facebook/token-check"

# Lister les derniers Reels publiés (IDs, vues, date, durée)
curl -H "X-API-Key: $API_KEY" \
  "https://publication-automatique.onrender.com/facebook/reels?page_id=<page_id>&limit=20"

# Récupérer les insights détaillés d'un Reel (lectures, temps moyen, rétention)
curl -H "X-API-Key: $API_KEY" \
  "https://publication-automatique.onrender.com/facebook/reels/<video_id>/insights?page_id=<page_id>"
```

> **Note `read_insights` (Meta Graph API v22+)** : les anciennes métriques `page_impressions` / `page_fans` sont dépréciées ; `/facebook/insights` utilise `page_media_view`, `page_total_media_view_unique`, `page_follows`, `page_daily_follows_unique`, `page_views_total` et `page_post_engagements`. Le champ `read_insights_available` indique immédiatement si la permission est active sur le token déployé.

> **Note sur `async_mode=true`** : disponible sur `/facebook/publish/video/upload`, `/facebook/publish/story/video` et `/facebook/publish/reel`. Défaut `false` (synchrone, rétrocompatible). Sans `JOBS_DB_PATH`, les jobs sont stockés en mémoire (mono-worker, max 2 en parallèle, TTL 1h, max 100 entrées) : perdus en cas de redémarrage serveur. Avec `JOBS_DB_PATH`, ils persistent sur disque SQLite *(note : sur Render sans Persistent Disk payant, le disque local reste éphémère à chaque redeploy)*.

## Tests & CI

```bash
pip install -r requirements-dev.txt
pytest -v
```

Le workflow GitHub Actions [`.github/workflows/ci.yml`](.github/workflows/ci.yml) exécute automatiquement `pytest` sur chaque push/PR vers `main`. La configuration de déploiement Render est versionnée dans [`render.yaml`](render.yaml).

Passe `page_id` dans le JSON ou le formulaire pour cibler une autre Page attribuée au même *System User*. `scheduled_publish_time` (timestamp Unix, 10 min à 29 jours) est accepté sur `/text`, `/photos/upload`, `/video/upload` et `/reel`.

La procédure complète pour créer un token Meta permanent (sans expiration) et ajouter plusieurs Pages est décrite dans [TUTORIAL_FACEBOOK.md](TUTORIAL_FACEBOOK.md).
