# Tutoriel : Token permanent Facebook Pages (Meta Graph API)

Procédure pour obtenir un token **sans expiration** via un **Utilisateur système** (*System User*) Meta, sans dépendre d'un mot de passe personnel ni soumettre d'App Review (pour tes propres Pages).

## 1. Créer l'app sur Meta for Developers

1. Va sur **https://developers.facebook.com/** → **Mes apps** → **Créer une app**.
2. Cas d'utilisation : clique sur **Tout (20)** → choisis **« Tout gérer sur votre Page »** (*Manage everything on your Page*).
3. Dans le tableau de bord → **Cas d'utilisation** → **Personnaliser**, vérifie/ajoute ces **4 permissions** :
   - `pages_manage_posts`
   - `pages_read_engagement`
   - `pages_show_list`
   - `read_insights` *(requis pour `/facebook/insights` et `/facebook/reels/{video_id}/insights`)*

## 2. Configurer l'Utilisateur système (token « Jamais »)

1. Ouvre **https://business.facebook.com/latest/settings/** → sélectionne ton **Portefeuille Business**.
2. Vérifie que ton **App** (*Comptes → Apps*) et ta/tes **Pages** (*Comptes → Pages*) sont rattachées à ce même portefeuille.
3. Va dans **Utilisateur(ice)s système** → **Ajouter** :
   - Nom : ex. `mon-bot-fb`
   - Rôle : **Employé** *(recommandé — les portefeuilles non vérifiés limitent les *Admin* à 1 ; moindre privilège).*
4. Sélectionne `mon-bot-fb` → **Attribuer des actifs** :
   - **Apps** → coche ton app → **Accès total**.
   - **Pages** → coche chaque Page cible → **Accès total**.
5. Clique **Générer un token** :
   - App : ton app
   - Expiration : **Jamais** (*Never*)
   - Autorisations : coche **uniquement** `pages_manage_posts`, `pages_read_engagement`, `pages_show_list`, `read_insights`
   - Copie le token immédiatement (Meta ne le réaffiche plus).

> **Ajout d'une permission plus tard** : un token OAuth déjà émis n'est pas modifiable. Ajoute d'abord la permission dans **Meta for Developers → Cas d'utilisation → Personnaliser**, puis génère un nouveau token et remplace `FB_SYSTEM_USER_TOKEN`. Attention : le bouton **« Révoquer les tokens »** invalide **tous** les tokens de ce System User d'un coup.

> **Sécurité** : ne committe et ne partage jamais ce token. S'il est exposé, révoque-le immédiatement dans **Utilisateurs système → Révoquer les tokens**, puis génère-en un nouveau.

## 3. Récupérer les `PAGE_ID` disponibles

Mets le token dans `.env` (ou dans **Render → Environment Variables**, **pas** dans *Secret Files*) :

```env
FB_SYSTEM_USER_TOKEN=ton_token_utilisateur_systeme
FB_PAGE_ID=id_page_par_defaut
FB_GRAPH_VERSION=v22.0
```

Liste toutes les Pages accessibles (sans exposer les tokens de page) :

```bash
curl -H "X-API-Key: $API_KEY" \
  https://publication-automatique.onrender.com/facebook/pages
```

*(Le `page_access_token` de chaque Page est résolu dynamiquement côté serveur via `GET /me/accounts`.)*

## 4. Ajouter une 2ᵉ Page Facebook

**Aucune nouvelle variable d'environnement nécessaire** :
1. Dans **Meta Business Settings → Utilisateurs système → `mon-bot-fb` → Attribuer des actifs → Pages**, coche la nouvelle Page (**Accès total**).
2. Récupère son `id` via `GET /facebook/pages`.
3. Passe `page_id` dans le JSON ou le formulaire des appels `/facebook/publish/*`. *(Sans `page_id`, `FB_PAGE_ID` est utilisé par défaut.)*

## 5. Passer l'app en ligne (**Live**) — OBLIGATOIRE avant de publier

> [!WARNING]
> **Ne publie pas tant que l'app Meta n'est pas en ligne (*Live*).**
> En mode *Développement*, les publications faites via l'API (Reels, vidéos, carrousels, posts) restent restreintes aux seuls **admins, développeurs et testeurs** de l'app : le public ne les voit pas (les vues plafonnent typiquement à 0–3, contre plusieurs centaines/milliers en publication manuelle).

1. Dans **Meta for Developers → Paramètres de l'app → Général**, renseigne :
   - **URL de la Politique de confidentialité** : `https://publication-automatique.onrender.com/privacy`
   - **URL des conditions de service** : `https://publication-automatique.onrender.com/terms`
   - **Catégorie** : **Entreprise et Pages** (*Business and Pages*)
   - Clique **Enregistrer**.
2. Dans la barre latérale gauche, ouvre **Publier** (*Publish*), descends en bas de la page et passe l'app **En ligne (Live)**. *(Sur les anciennes interfaces, le basculeur se trouve dans la barre supérieure.)*
3. **Important** : les anciens posts publiés avant le passage en *Live* peuvent rester invisibles ; republie un nouveau post pour vérifier la portée publique.

## 6. Limites à connaître

- **Propres Pages uniquement** : aucune *App Review* nécessaire, **mais le mode *Live* reste obligatoire** pour que le public voie les publications API.
- **Pages de clients externes** : *App Review* Meta + mode *Live* + vérification d'entreprise requis.
- **Stories** (`/photo_stories`, `/video_stories`) : pas de légende native ; vidéo 9:16 de 3 à 60 s recommandée.
- **Programmation (`scheduled_publish_time`)** : timestamp Unix entre **10 minutes et 29 jours** dans le futur (sur `/text`, `/photos/upload`, `/video/upload` et `/reel`).
