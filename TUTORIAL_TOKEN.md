## 🎯 Comment obtenir ton token TikTok

Voici la procédure étape par étape :

### 1️⃣ Crée une application développeur TikTok

1. Va sur https://developers.tiktok.com/
2. Inscris-toi (si tu n'es pas déjà connecté)
3. Clique sur "**Create App**"
4. Remplis le formulaire :
   - **App name** : Ex: "Mon Publisher"
   - **App type** : Sélectionne "**Other**"
   - **Description court** : Ex: "API de publication TikTok"
5. Valide → tu obtiens :
   - **Client Key** (identifiant de l'application)
   - **Client Secret** (clé secrète)

### 2️⃣ Active les "Login Kit" et les "Content Posting API"

1. Dans ton app, va dans **"Products"** et ajoute :
   - **Login Kit** (nécessaire pour OAuth / open_id)
   - **Content Posting API** (nécessaire pour publier)
2. Dans **"Basic Information"** / **"Redirect URI"** : ajoute l'URL de redirection exacte que tu utiliseras (doit être HTTPS en production).
3. Dans **"Scopes"**, coche au minimum :
   - `user.info.basic`
   - `video.publish`
   - `video.upload`

### 3️⃣ Effectue le flow OAuth (à la main pour le moment)

1. Ouvre le lien d'autorisation dans ton navigateur :

```
https://www.tiktok.com/v2/auth/authorize/?client_key={TON_CLIENT_KEY}&response_type=code&scope=user.info.basic,video.publish,video.upload&redirect_uri={TON_REDIRECT_URI}&state=xyz123
```

2. Connecte-toi à ton compte TikTok
3. Donne l'autorisation à ton app
4. Tu reçois un **`code`** dans l'URL (ex: `?code=ABC123`)

5. Échange ce code avec TikTok pour obtenir tes tokens :

```
POST https://open.tiktokapis.com/v2/oauth/token/
Content-Type: application/x-www-form-urlencoded
```

Corps de la requête :

```
client_key={TON_CLIENT_KEY}
client_secret={TON_CLIENT_SECRET}
grant_type=authorization_code
redirect_uri={TON_REDIRECT_URI}
code={LE_CODE_DANS_L_URL}
```

> ⚠️ `grant_type` vaut `authorization_code` pour un échange de code, pas `2`.

Réponse :

```json
{
  "access_token": "clt.xxxxx...",
  "refresh_token": "rt.xxxxx...",
  "refresh_token_expires_in": 15552000,
  "expires_in": 7200,
  "open_id": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
  "token_type": "Bearer",
  "scope": "user.info.basic,video.publish,video.upload"
}
```

6. **Le `open_id` vient de cette réponse OAuth**, pas du Client Key. Stocke-le dans `.env` si ton code en a besoin (ce projet n'en a pas besoin pour publier, l'access token suffit).

### 4️⃣ Utilise pour poster sur TikTok

Tu peux maintenant poster via tes endpoints.

---

## ⏰ Durée d'expiration des tokens

| Type de token | Durée | Ce qu'il faut faire |
|---------------|-------|---------------------|
| **Access Token** (`access_token`) | **~2 heures** (l'API renvoie `expires_in`, souvent 7200 s) | Rafraîchir avant expiration via un refresh |
| **Refresh Token** (`refresh_token`) | **~180 jours** (valeur renvoyée dans `refresh_token_expires_in`) | Rafraîchir régulièrement, avant expiration |
| **Open ID** | Ne change jamais (identifiant TikTok unique de l'app utilisateur) | À stocker une fois pour toutes |

> Les durées exactes sont celles renvoyées dans la réponse OAuth (`expires_in`, `refresh_token_expires_in`). Les valeurs ci-dessus sont les usages courants actuels ; fie-toi toujours à la réponse.

### ❗ Important : rotation des refresh tokens

Depuis le renouvellement des tokens, **chaque utilisation du refresh token génère un nouveau refresh token**. L'ancien ne fonctionne plus une fois le nouveau émis. Tu dois **toujours stocker le dernier** :

1. À chaque réponse OAuth/refresh, sauvegarde le `refresh_token` reçu
2. Si tu oublies → l'ancien token expire et tu devras ré-autoriser l'utilisateur
3. Programme un **rafraîchissement quotidien** avant l'expiration

### 🔄 La solution pour renouveler automatiquement

Crée un script `refresh_token.py` à la racine du projet (il est fourni) et lance-le via cron une fois par jour.

---

## 📝 Variables d'environnement

Crée un fichier `.env` :

```bash
cd /home/adama/projet_github/Tiktok
cp .env.example .env
code .env
```

Puis dans `.env` :

```bash
# ----- TikTok Credentials -----
TIKTOK_ACCESS_TOKEN=clt.xxx...
TIKTOK_OPEN_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
# Optionnel : uniquement pour le script de rafraîchissement
TIKTOK_CLIENT_KEY=ton_client_key
TIKTOK_CLIENT_SECRET=ton_client_secret
TIKTOK_REFRESH_TOKEN=rt.xxx...
```

👉 **Ne jamais commettre les secrets dans Git !** Ajoute `.env` à `.gitignore`.

---

## 🚀 Tutoriel : poster une vidéo

```bash
curl -X POST http://localhost:8000/publish/video \
  -H "Content-Type: application/json" \
  -d '{
    "video_url": "https://exemple.com/video.mp4",
    "title": "Ma super vidéo TikTok",
    "privacy_level": "PUBLIC_TO_EVERYONE"
  }'
```

### 🔄 Auto-raînchiffrement du token (cron)

Le script `refresh_token.py` lit `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` et `TIKTOK_REFRESH_TOKEN`,
appelle `/v2/oauth/token/` avec `grant_type=refresh_token` et affiche le nouvel `access_token` **et**
le nouveau `refresh_token` (à mettre à jour dans `.env`). Il écrit aussi le résultat dans `tokens.json`.

```bash
source .venv/bin/activate
python refresh_token.py
```

Programme-le en cron **tous les jours**, bien avant l'expiration du refresh token (~180 jours) :

```bash
crontab -e
```

Ajoute cette ligne (ex : tous les jours à 3h du matin) :

```
0 3 * * * cd /home/adama/projet_github/Tiktok && ./.venv/bin/python refresh_token.py >> /tmp/tiktok_refresh.log 2>&1
```

Notes :
- `/etc/cron.daily/` exécute le script **une fois par jour**, avec un horaire non contrôlé : préfère une entrée `crontab -e` comme ci-dessus.
- Vérifie le log `/tmp/tiktok_refresh.log` et mets à jour `.env` avec les nouveaux tokens affichés.
- Si tu réutilises un ancien refresh token après rotation, l'API renverra une erreur (`invalid_request` / token invalide) : récupère toujours le dernier `refresh_token` de la réponse.

---

💡 Besoin d'aide pour la rotation des tokens, l'authentification, ou la publication de contenus sur TikTok ?