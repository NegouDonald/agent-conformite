# Agent de conformité — loi camerounaise n° 2024/017

**Défi 2, « Conformité à l'échelle ».** L'agent lit les documents qui décrivent un traitement de données personnelles (fiche de registre, formulaire de collecte, politique de confidentialité), repère les écarts avec la loi n° 2024/017 et les bonnes pratiques, propose des corrections en citant ses sources, et laisse un humain valider chaque constat.

> **L'agent propose, le code vérifie, l'humain décide.**

| | |
|---|---|
| Entrées | Registre, formulaire, politique de confidentialité, annexes — PDF, Word, HTML, Markdown, texte, images scannées |
| Sorties | Constats sourcés et validés, rapport de conformité (HTML, PDF, JSON), journal d'audit chaîné |
| Référentiels | Texte de la loi (75 articles, 78 alinéas) et grille de 66 contrôles en 15 catégories, dans `data/referentiel/` |
| Moteurs | Mode hors ligne (règles, sans clé API) ou mode LLM (API Claude, ou modèle local via Ollama) |

---

## Sommaire

1. [Démarrage rapide](#1-démarrage-rapide)
2. [Essayer avec les dossiers d'exemple](#2-essayer-avec-les-dossiers-dexemple)
3. [Comment fonctionne l'agent](#3-comment-fonctionne-lagent)
4. [Structure du projet](#4-structure-du-projet)
5. [Mode hors ligne et mode LLM](#5-mode-hors-ligne-et-mode-llm)
6. [Garde-fous](#6-garde-fous)
7. [Revue humaine et rôles](#7-revue-humaine-et-rôles)
8. [Traçabilité](#8-traçabilité)
9. [Score de conformité](#9-score-de-conformité)
10. [API](#10-api)
11. [Configuration](#11-configuration)
12. [Tests et évaluation de la qualité](#12-tests-et-évaluation-de-la-qualité)
13. [Écarts entre la conception et ce MVP](#13-écarts-entre-la-conception-et-ce-mvp)
14. [Limites connues et suite](#14-limites-connues-et-suite)
15. [Travailler sur le projet](#15-travailler-sur-le-projet)

Documentation complémentaire :
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — chaque module en détail, le modèle de données, le déroulé d'une analyse, les choix techniques.
- [`docs/GUIDE_EQUIPE.md`](docs/GUIDE_EQUIPE.md) — comprendre et expliquer le projet : pitch, lexique, scénario de démo, questions probables du jury.

---

## 1. Démarrage rapide

### Sans Docker (Python 3.11 ou plus)

```bash
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -r requirements.txt
python -m conformite serveur
```

Ouvrez <http://localhost:8000>. La documentation interactive de l'API est sur <http://localhost:8000/docs>.

Sans configuration, l'agent tourne **en mode hors ligne** : aucune clé API n'est nécessaire, et les 66 contrôles sont évalués par des règles. Pour l'export PDF du rapport, installez aussi `weasyprint` (voir [Configuration](#11-configuration)).

### Avec Docker (PostgreSQL, export PDF et OCR inclus)

```bash
cp .env.example .env               # facultatif : clé API, choix du modèle
docker compose up --build
```

---

## 2. Essayer avec les dossiers d'exemple

Cinq dossiers fictifs sont fournis dans `exemples/dossiers/`, avec des écarts connus à l'avance (`exemples/attendus.json`) :

| Dossier | Formats | Ce qu'il contient |
|---|---|---|
| `ecole-les-manguiers` | Markdown, HTML | École privée : mineurs sans consentement parental, case pré-cochée, « région d'origine » et « religion » collectées, « intérêt légitime » comme base légale, réclamation renvoyée vers la CNIL, durée « aussi longtemps que nécessaire », Mailchimp et WhatsApp non déclarés |
| `microfinance-epargne-plus` | Word, PDF, HTML | Microcrédit : scoring (profilage), décision automatique sans recours humain, relevés bancaires, hébergement AWS en Irlande sans autorisation de transfert, violation notifiée aux personnes « en cas de risque élevé » seulement |
| `boutique-kmer-artisanat` | Markdown, HTML | Boutique en ligne **conforme** : sert à vérifier que l'agent ne voit pas d'écart là où il n'y en a pas |
| `hors-champ-rapport-technique` | Markdown | Compte rendu de tests de charge d'une API, **sans traitement de données personnelles** : l'agent doit le classer « hors champ » au lieu de le noter |
| `carte-fidelite-mboa` | Markdown | Carte de fidélité, **politique seule** (dossier incomplet) : carte ouverte dès « 16 ans révolus », coordonnées cédées aux banques et opérateurs pour leurs propres offres, numéro de CNI collecté, archivage « pour une durée indéterminée ». Sert aussi à vérifier que l'agent ne conclut pas à un écart sur ce qu'il n'a pas pu lire (« pièces à fournir ») |

```bash
# Analyser un dossier en ligne de commande (rapport HTML écrit à côté)
python -m conformite analyser exemples/dossiers/ecole-les-manguiers

# Mesurer la qualité de l'agent sur les dossiers d'exemple
python -m conformite evaluer

# Préparer une archive pour l'import par lot (page « Import par lot »)
python -m conformite lot exemples/dossiers -o lot.zip
```

Dans l'interface : **Nouveau dossier** → déposez les fichiers d'un exemple → **Créer et analyser** → **Commencer la revue**.

**Vidéo de démonstration** : `python scripts/demo_video.py` lance un serveur sur une base temporaire (mode hors ligne, la base de travail n'est pas touchée), rejoue un parcours complet dans Chromium en 1280×720 et écrit `donnees/demo_video.mp4` (environ 2 min 30) avec ses sous-titres (`donnees/demo_video.srt`). Parcours : dossier « Carte de fidélité Mboa+ », dépôt de sa politique en PDF, analyse, validation de FIN-04, rejet d'INF-03 pour faux positif, tentative de l'analyste sur PRF-01 refusée (point réservé au référent), validation de PRF-01 par le référent, journal, rapport. Mise en scène : page zoomée à 125 %, bandeau de titre d'étape, élément encadré en rouge avant chaque action, pauses de 7 s sur les écrans clés et de 3 s ailleurs, sous-titres incrustés. Prérequis : `pip install playwright`, `python -m playwright install chromium`, `ffmpeg` (avec libass). Options : `--pdf`, `--sortie`, `--sous-titres incrustes|piste|aucun`, `--port`, `--visible`, `--llm` (moteur du `.env`, appels payants).

**Avec une page web enregistrée** (Ctrl+S, « Page web, HTML uniquement »), choisissez le type au dépôt : le titre d'une page, qui devient le nom du fichier, dit rarement s'il s'agit d'une politique ou d'un formulaire. Sans choix, le type est deviné d'après les mots entiers du nom (`politique`, `confidentialite`, `mentions`, `formulaire`, `inscription`, `registre`…), puis d'après le contenu (titre de politique et vocabulaire de la protection des données, ou champs qui collectent des données personnelles). Un avertissement s'affiche sur le dossier et sur l'analyse quand le type a été deviné d'après le contenu, quand il n'a pas été reconnu, ou quand un « formulaire » ne contient aucun champ de saisie : c'est le cas d'un formulaire affiché par JavaScript, absent du fichier enregistré. Un type faux se corrige sur la page du dossier, bouton **Changer le type**, puis en relançant l'analyse : les analyses déjà faites ne changent pas et gardent leurs citations.

---

## 3. Comment fonctionne l'agent

Une analyse traverse huit étapes. Les étapes 2 à 6 tournent sans intervention ; rien n'entre dans le rapport sans passer par la revue humaine (étape 7).

| # | Étape | Ce qui se passe | Module |
|---|---|---|---|
| 1 | Dépôt | Un dossier par traitement ; chaque fichier reçoit une empreinte SHA-256 et un type (registre, formulaire, politique, annexe) : choisi au dépôt, sinon deviné d'après le nom puis le contenu | `services.py` |
| 2 | Ingestion | Conversion en texte, découpage en **segments ancrés** (ex. `POL-p1-§12`) ; pour un formulaire HTML : champs, champs obligatoires, cases pré-cochées | `ingestion/lecteurs.py` |
| 3 | Pseudonymisation | E-mails, téléphones, CNI, noms remplacés par des jetons avant tout appel à un modèle externe | `pseudonymisation.py` |
| 4 | Pertinence, extraction | Les documents décrivent-ils un traitement de données personnelles ? Sinon : **hors champ**, rien n'est évalué. Puis fiche consolidée (20 champs) et **indicateurs** : mineurs, transfert, profilage, données sensibles… | `extraction.py` |
| 5 | Contrôles | Sélection des contrôles applicables, puis évaluation : règles Python, heuristiques ou LLM | `controles/` |
| 6 | Garde-fous | Article existant et pertinent, extrait retrouvé mot pour mot, points délicats réservés à l'humain | `garde_fous.py` |
| 7 | Revue humaine | Valider, modifier ou rejeter chaque constat, avec motif | `services.py`, `web/` |
| 8 | Rapport | Synthèse, score, écarts et corrections, empreintes et tête du journal | `rapport.py` |

Chaque étape écrit dans le **journal d'audit** (`journal.py`).

### Un constat, concrètement

```json
{
  "controle_id": "INF-04",
  "verdict": "ecart",
  "constat": "La réclamation est renvoyée vers une autorité étrangère au lieu de l'Autorité camerounaise…",
  "extrait_document": { "document": "politique", "passage": "Vous pouvez introduire une réclamation auprès de la CNIL.", "localisation": "POL-p1-§21" },
  "articles_cites": ["Art. 21"],
  "correction_proposee": "Compléter la section « Vos droits » avec les droits manquants et le moyen de les exercer.",
  "confiance": 0.9,
  "citation_verifiee": true,
  "garde_fous": [{ "nom": "extrait_reel", "ok": true, "detail": "Passage retrouvé (100 %)." }],
  "validation": { "statut": "en_attente" }
}
```

---

## 4. Structure du projet

```
agent-conformite/
├── conformite/                 Le code de l'agent
│   ├── config.py               Paramètres (variables CONFORMITE_*)
│   ├── referentiel.py          Chargement de la loi et de la grille ; vérification des références « Art. N al. M »
│   ├── texte.py                Normalisation sans accents, recherche de motifs, phrase exacte autour d'un motif
│   ├── ingestion/lecteurs.py   PDF, Word, HTML (avec champs de formulaire), Markdown, texte, images (OCR)
│   ├── pseudonymisation.py     Jetons [EMAIL_1], [TEL_1], [CNI_1], [PERSONNE_1] et restauration
│   ├── extraction.py           Fiche consolidée et indicateurs (heuristique ou LLM)
│   ├── controles/
│   │   ├── motifs.py           Vocabulaire de détection : à enrichir en priorité
│   │   ├── contexte.py         Ce qu'un contrôle peut consulter (segments, champs, fiche, indicateurs)
│   │   ├── selection.py        Condition d'application de chaque contrôle
│   │   ├── regles.py           Les 66 contrôles en Python (règles et heuristiques)
│   │   └── evaluation.py       Orchestration : règles, appels LLM par catégorie, relance, repli, contre-lecture
│   ├── llm/                    Interface commune, API Claude, API compatible OpenAI (Ollama), prompts, cache
│   ├── garde_fous.py           Vérifications en code de chaque constat
│   ├── score.py                Score et classement
│   ├── journal.py              Journal en ajout seul, chaîné par empreintes
│   ├── pipeline.py             Les étapes 2 à 6, dans l'ordre
│   ├── executeur.py            Workers d'analyse en arrière-plan
│   ├── services.py             Dossiers, dépôts, lots, décisions, validation du rapport, comparaison
│   ├── rapport.py              Rapport HTML, PDF et JSON
│   ├── qualite.py              Mesure de la qualité sur des dossiers annotés
│   ├── modeles.py, db.py       Tables SQLAlchemy et connexion (SQLite ou PostgreSQL)
│   ├── web/                    FastAPI : API REST (api.py), pages (pages.py), gabarits et feuille de style
│   └── __main__.py             Ligne de commande : serveur, analyser, evaluer, lot, init
├── data/referentiel/           loi_2024_017_articles.json, grille_controle_loi_2024_017.json
├── exemples/                   Dossiers fictifs, sources Markdown, verdicts attendus
├── scripts/generer_exemples.py Génère les exemples Word et PDF
├── scripts/demo_video.py      Enregistre une vidéo de démonstration de l'interface (Playwright, MP4)
├── tests/                      113 tests pytest (hors ligne, sans clé API)
├── docs/                       ARCHITECTURE.md, GUIDE_EQUIPE.md
├── Dockerfile, docker-compose.yml, .env.example, Makefile, .github/workflows/tests.yml
```

---

## 5. Mode hors ligne et mode LLM

| | Mode hors ligne (par défaut) | Mode LLM |
|---|---|---|
| Configuration | rien | `CONFORMITE_FOURNISSEUR_LLM=anthropic` + clé, ou `openai_compatible` (Ollama) |
| Contrôles « regle » (16) | fonction Python | fonction Python (fait foi) |
| Contrôles « llm » et « mixte » (50) | heuristiques par mots-clés | un appel au modèle par catégorie ; résultats des règles donnés comme indices pour les « mixte » |
| Extraction | heuristique | modèle, complété par l'heuristique pour les champs vides |
| Double lecture des écarts critiques | — | un second appel cherche à contester l'écart |
| Données envoyées hors du serveur | aucune | texte pseudonymisé (API Claude) ou aucune (Ollama) |
| Coût | nul | environ 16 appels par dossier, soit environ 0,33 $ avec `claude-sonnet-5-5` ; zéro pour un dossier déjà analysé (cache) |
| Si le modèle échoue | — | l'analyse se termine quand même : les contrôles concernés passent aux règles (voir [Garde-fous](#6-garde-fous)) |

Le mode hors ligne sert à la démo sans réseau, aux tests et à l'intégration continue. Le mode LLM comprend les formulations que les mots-clés ratent (paraphrases, sous-entendus, contextes). Dans les deux modes, les mêmes garde-fous s'appliquent.

> Le mode LLM est testé avec un faux modèle (`tests/test_llm.py`). Avec l'API Claude, la réponse est contrainte par une **sortie structurée** (`output_config.format`, JSON Schema) : les modèles récents refusent l'appel d'outil forcé et le paramètre `temperature`, qui ne sont donc plus envoyés.
>
> **Première mesure avec un vrai modèle** (`claude-sonnet-5-5`, dossier `carte-fidelite-mboa`, prompts 1.2.0) : rappel des écarts critiques 100 %, précision 93 %, exactitude 89 % (17 verdicts sur 19), citations vérifiées 97 %, 16 appels, 105 s, 0,33 $. Les deux défauts relevés sont corrigés dans les prompts 1.3.0 : le modèle recopiait l'ancre (`[POL-p1-§8]`) au début du passage cité, qui n'était alors plus retrouvé ; et il concluait à un écart quand le document à lire (ici le registre) n'avait pas été fourni. Rejouées avec le code corrigé, les mêmes réponses donnent 19 verdicts sur 19. Restent à mesurer : les prompts 1.3.0 en appel réel, et les quatre autres dossiers.

---

## 6. Garde-fous

Aucun constat n'atteint l'humain sans ces vérifications en code (`garde_fous.py`) :

| Garde-fou | Vérification | En cas d'échec |
|---|---|---|
| Article existant | Chaque article cité existe dans le texte de la loi, alinéa compris | Article retiré |
| Article pertinent | L'article cité fait partie des articles du contrôle | Article retiré ; base du contrôle rétablie si plus rien |
| Bonne pratique | Un contrôle de bonne pratique ne cite aucun article comme une obligation | Articles retirés, références de bonne pratique ajoutées |
| Extrait réel | Le passage cité se retrouve dans le document (similarité ≥ 90 %) ; une ancre recopiée en tête du passage est retirée avant la comparaison | Ancre corrigée si le passage est ailleurs ; sinon « citation non vérifiée » et verdict « à vérifier » |
| Pièce non fournie | Un écart sans passage cité, alors qu'un document nécessaire au contrôle manque au dossier, et que les règles concluent aussi à une information manquante | Verdict « information manquante » : l'absence n'est pas établie, le constat rejoint les « pièces à fournir ». Un écart appuyé sur un passage réel n'est pas touché |
| Point délicat | Les écarts des contrôles marqués `verdict_par_defaut` (BAS-02, SEN-01, PRF-01…) vont à l'humain | Verdict forcé à « à vérifier » |
| Pertinence | Au moins 2 thèmes de la protection des données (finalités, conservation, droits…) ou un formulaire qui collecte des données personnelles | Dossier « hors champ » : aucun contrôle évalué, aucun appel au modèle, pas de score ; bouton « Analyser quand même » |
| Format | Sortie structurée de l'API, puis revalidation Pydantic ; réponse tronquée, refusée ou illisible rejetée | Contrôle relancé seul, puis repli sur les règles (signalé) |
| Modèle indisponible | Réseau, clé, droits, quota ou panne après les relances du SDK, ou 3 échecs d'affilée | Plus aucun appel au modèle : extraction et contrôles restants passent aux règles ; « mode dégradé » affiché sur l'analyse et dans le rapport, motif au journal |
| Confiance | Confiance < 0,6 | Constat remonté dans la file de revue |
| Double lecture | Écart critique relu par un second appel chargé de le contester (mode LLM) | Désaccord ou contre-lecture impossible → « à vérifier » |

---

## 7. Revue humaine et rôles

| Rôle | Peut faire |
|---|---|
| Analyste | Valider, modifier ou rejeter les constats ordinaires |
| Référent juridique | Trancher les points « à vérifier », valider le rapport final |
| Administrateur | Tout ce qui précède |

- Modifier ou rejeter exige un motif (faux positif, mauvaise citation, hors champ, déjà corrigé, autre + commentaire).
- Valider un point « à vérifier » confirme l'écart ; le rejeter l'écarte.
- Le rapport final ne peut être validé que lorsque tous les écarts, points à vérifier et informations manquantes ont reçu une décision.
- **Pièces à fournir** : quand un document manque au dossier (registre, formulaire, politique), les contrôles qui en ont besoin sont classés « information manquante » et regroupés dans un bloc à part, hors de la file de revue. Le mieux est de déposer la pièce et de relancer l'analyse ; sinon, un bouton les confirme en une fois (une décision « validé » tracée par constat).
- Un constat d'absence ne cite que les documents réellement lus. Si un document où l'information se trouve d'habitude n'a pas été fourni, l'absence est une « information manquante », pas un écart.
- **Revue groupée** : une décision peut s'appliquer aux constats identiques (même contrôle, même passage) d'autres dossiers.
- Dans le MVP, l'utilisateur se choisit dans l'en-tête de l'interface (et par l'en-tête HTTP `X-Utilisateur` dans l'API). Il n'y a pas de mot de passe : voir [Limites](#14-limites-connues-et-suite).

---

## 8. Traçabilité

Chaque événement est inscrit dans un journal **en ajout seul, chaîné par empreintes** (une chaîne par dossier) :

```
h_n = SHA-256( h_{n-1} || type || analyse || horodatage || contenu )
```

Événements journalisés : création du dossier, dépôt de chaque document (empreinte, type et son origine), changement de type d'un document, démarrage de l'analyse (versions de la grille, des prompts, du modèle), pseudonymisation (nombre de jetons, jamais les valeurs), extraction et indicateurs, sélection des contrôles, constats proposés et garde-fous échoués, chaque appel au modèle (empreinte du prompt, réponse brute) et chaque échec d'appel (motif), le passage éventuel en mode dégradé, chaque décision humaine (avant, après, motif, auteur), validation du rapport.

La page **Journal** et la route `GET /api/dossiers/{id}/journal` recalculent la chaîne et signalent la première entrée altérée. Le rapport porte les empreintes des documents et l'empreinte de tête du journal.

---

## 9. Score de conformité

```
score = 100 × (1 − somme des poids des écarts / somme des poids des contrôles applicables)
```

Un dossier **hors champ** (aucun traitement de données personnelles décrit) n'a pas de score : il est classé « Hors champ », pas « non conforme ». Poids : critique 10, majeure 5, mineure 2. Une information manquante compte pour moitié. Un point « à vérifier » n'entre dans le score qu'après décision. Les points perdus faute de pièces (voir [Revue humaine](#7-revue-humaine-et-rôles)) sont affichés à part, sur la page d'analyse et dans le rapport, pour distinguer un traitement non conforme d'un dossier incomplet. **Un seul écart critique classe le traitement « non conforme »**, quel que soit le score. Au-delà de 90 : « globalement conforme » ; entre 70 et 90 : « partiellement conforme » (convention du MVP, réglable dans `score.py`). Le score est recalculé à chaque décision humaine.

---

## 10. API

| Méthode | Route | Rôle |
|---|---|---|
| POST | `/api/dossiers` | Créer un dossier `{"nom", "organisation"}` |
| GET | `/api/dossiers`, `/api/dossiers/{id}` | Lister, lire |
| POST | `/api/dossiers/{id}/documents` | Déposer un document (`fichier`, `type` facultatif) |
| POST | `/api/documents/{id}/type` | Corriger le type d'un document déposé `{"type"}` (en-tête `X-Utilisateur`) ; relancer ensuite l'analyse |
| POST | `/api/dossiers/{id}/analyses` | Lancer une analyse (asynchrone, 202) ; `?forcer=true` audite un dossier jugé hors champ |
| POST | `/api/lots` | Déposer une archive ZIP de plusieurs dossiers |
| GET | `/api/analyses/{id}` | Statut, progression, score, fiche et indicateurs |
| GET | `/api/analyses/{id}/constats` | Constats, filtres `gravite`, `categorie`, `statut`, `verdict` |
| POST | `/api/constats/{id}/decision` | Valider, modifier, rejeter (en-tête `X-Utilisateur`, option `propager`) |
| POST | `/api/analyses/{id}/pieces-manquantes` | Confirmer en une fois les « pièces à fournir » (en-tête `X-Utilisateur`) ; leur liste est dans `pieces_a_fournir` de `GET /api/analyses/{id}` |
| POST | `/api/analyses/{id}/validation` | Valider le rapport final (référent) |
| GET | `/api/analyses/{id}/rapport?format=json\|html\|pdf` | Rapport |
| GET | `/api/analyses/{id}/comparaison/{autre}` | Différentiel entre deux analyses d'un même dossier |
| GET | `/api/dossiers/{id}/journal` | Journal et vérification de la chaîne |
| GET | `/api/referentiel/controles`, `/api/referentiel/articles/{n}` | Grille et texte de la loi |

```bash
curl -X POST localhost:8000/api/dossiers -H 'Content-Type: application/json' -d '{"nom":"Inscriptions"}'
curl -X POST localhost:8000/api/dossiers/1/documents -F fichier=@exemples/dossiers/ecole-les-manguiers/registre_inscriptions.md
curl -X POST localhost:8000/api/dossiers/1/analyses
curl localhost:8000/api/analyses/1/constats?statut=en_attente
curl -X POST localhost:8000/api/constats/12/decision -H 'X-Utilisateur: 2' -H 'Content-Type: application/json' \
     -d '{"action":"rejeter","motif":"faux_positif","commentaire":"Mention présente en annexe"}'
```

---

## 11. Configuration

Variables d'environnement (ou fichier `.env`, voir `.env.example`) :

| Variable | Défaut | Rôle |
|---|---|---|
| `CONFORMITE_FOURNISSEUR_LLM` | `hors_ligne` | `hors_ligne`, `anthropic` ou `openai_compatible` |
| `CONFORMITE_MODELE_LLM` | `claude-sonnet-5-5` | Nom du modèle |
| `CONFORMITE_ANTHROPIC_API_KEY` | — | Clé de l'API Claude. `ANTHROPIC_API_KEY` est aussi lue, mais celle-ci l'emporte : utile si une ancienne clé est exportée dans le shell, qui passe avant le fichier `.env` |
| `CONFORMITE_OPENAI_BASE_URL` | `http://localhost:11434/v1` | Adresse d'Ollama ou d'un serveur compatible |
| `CONFORMITE_BASE_DE_DONNEES` | SQLite dans `donnees/` | URL SQLAlchemy (PostgreSQL : `postgresql+psycopg://…`) |
| `CONFORMITE_WORKERS` | `4` | Analyses en parallèle |
| `CONFORMITE_PSEUDONYMISER` | `true` | Pseudonymiser avant tout appel au modèle |
| `CONFORMITE_DOUBLE_LECTURE` | `true` | Contre-lecture des écarts critiques |
| `CONFORMITE_SEUIL_EXTRAIT` | `90` | Similarité minimale d'un passage cité (0–100) |
| `CONFORMITE_SEUIL_CONFIANCE` | `0.6` | En dessous, le constat remonte dans la file |
| `CONFORMITE_MAX_TOKENS` | `16000` | Longueur maximale d'une réponse du modèle (la réflexion du modèle compte dedans) |
| `CONFORMITE_REPLI_SERVEUR` | `true` | API Claude : si les classifieurs de sécurité refusent une requête, l'API la rejoue sur le modèle de repli recommandé (paramètre `fallbacks`, en bêta ; modèles Claude 5 seulement) |

Options : `pip install weasyprint` pour l'export PDF (Pango requis ; déjà dans l'image Docker) ; `pip install pytesseract pdf2image` et Tesseract (langue `fra`) pour l'OCR des scans ; `pip install spacy` et `python -m spacy download fr_core_news_sm` pour détecter aussi les noms sans civilité.

---

## 12. Tests et évaluation de la qualité

```bash
python -m pytest              # 113 tests, environ 40 secondes, sans clé API
python -m conformite evaluer  # indicateurs de qualité sur les dossiers annotés
```

`evaluer` enregistre ses dossiers « [évaluation] » dans la base configurée. Pour ne pas encombrer la base de travail, pointez-le sur une base jetable : `CONFORMITE_BASE_DE_DONNEES=sqlite:////tmp/eval.db python -m conformite evaluer`. En mode LLM, chaque dossier noté coûte environ 0,33 $ (le dossier « hors champ » ne fait aucun appel).

Les tests couvrent : la complétude de la grille (chaque contrôle a sa règle, chaque condition son test, chaque article cité existe), la lecture des formats, la pseudonymisation, chaque garde-fou, l'altération du journal, les verdicts attendus des cinq dossiers, le classement « hors champ » d'un document sans données personnelles, le dossier incomplet (âge minimal, cession à des tiers, minimisation lue dans la politique, pièces à fournir et leur confirmation groupée), le mode LLM avec un faux modèle qui se trompe exprès (article inventé, passage inventé, contrôle oublié, contre-lecture en désaccord, absence de donnée identifiante dans les messages, cache), et le parcours complet par l'API (droits des rôles, motifs obligatoires, validation du rapport, lot, pages web).

Résultat de `python -m conformite evaluer` en mode hors ligne :

| Indicateur | Valeur | Cible |
|---|---|---|
| Rappel des écarts critiques | 100 % | ≥ 95 % |
| Précision (écarts signalés confirmés) | 100 % | ≥ 80 % |
| Exactitude des verdicts (112 verdicts annotés) | 100 % | suivi |
| Citations vérifiées | 100 % | 100 % |
| Temps moyen par dossier | 0,1 s | < 3 min |

> **À lire avant de citer ces chiffres.** Les règles ont été mises au point sur ces dossiers : ces 100 % montrent que la chaîne fonctionne, pas que l'agent généralise. Pour une mesure honnête, il faut un **jeu de test séparé**, rédigé par quelqu'un qui n'a pas écrit les règles, avec ses propres verdicts attendus dans un fichier `attendus.json`. C'est la tâche prioritaire de l'équipe « évaluation ».

L'intégration continue (`.github/workflows/tests.yml`) relance les tests et l'évaluation à chaque push.

---

## 13. Écarts entre la conception et ce MVP

| Conception | MVP | Pourquoi |
|---|---|---|
| Interface Next.js | Pages HTML rendues par FastAPI (Jinja2), sans JavaScript | Un seul service à lancer ; l'API REST complète permet d'ajouter un front Next.js sans toucher au cœur |
| File Redis + arq | Groupe de workers en fils d'exécution (`executeur.py`) | Même interface `soumettre(analyse_id)` ; passer à Redis ne change que ce fichier |
| PyMuPDF | pypdf | Licence : PyMuPDF est sous AGPL |
| 10 tables dont `organisation` | 9 tables métier + cache ; l'organisation est un champ du dossier | Suffisant pour le MVP |
| spaCy pour la pseudonymisation | Expressions régulières, spaCy en option | Pas de modèle à télécharger pour démarrer |
| Cache par empreinte | Documents déjà lus réutilisés ; réponses du LLM mises en cache par empreinte de la requête | Un dossier ré-analysé à l'identique ne coûte aucun appel |

---

## 14. Limites connues et suite

- **Authentification** : pas de mot de passe dans le MVP (sélecteur d'utilisateur de démonstration). En production : comptes nominatifs, mots de passe ou SSO.
- **Verrou du journal** : un verrou par dossier dans le processus. Lancer le serveur avec un seul processus (c'est le cas dans le Dockerfile) ; en multi-processus, utiliser un verrou PostgreSQL.
- **Heuristiques** : les mots-clés ratent les paraphrases et ne comprennent pas le contexte. C'est le rôle du mode LLM.
- **Points juridiques ouverts** : l'articulation des art. 48 et 66 (données sensibles) et des art. 44 et 65 (profilage) est laissée au référent juridique.
- **Textes d'application** : le référentiel de l'Autorité, les modalités d'autorisation et les délais (art. 13, 19, 25, 28, 32, 33, 35, 47, 53) ne sont pas encore intégrés. Les contrôles concernés portent `textes_application_attendus` dans la grille.
- **Hébergement** : un serveur ou une API de modèle hors du Cameroun constitue un transfert (art. 5 et 32). Acceptable pour une démo avec des documents fictifs ; en production, hébergement au Cameroun ou modèle local.
- **Texte de la loi** : issu d'un OCR relu à la main. Vérifier toute citation contre le PDF officiel avant un usage juridique.

Prochaines étapes : mesurer le mode LLM sur tous les dossiers d'exemple, constituer un jeu de test indépendant, ajouter l'authentification, intégrer le référentiel de l'Autorité dès sa publication.

---

## 15. Travailler sur le projet

| Pour… | Modifier |
|---|---|
| Détecter une nouvelle formulation | Ajouter un motif dans `conformite/controles/motifs.py` (texte sans accents, en minuscules) |
| Ajuster le contrôle « hors champ » | `PERTINENCE`, `PERTINENCE_THEMES_MIN` et `CHAMP_DONNEE_PERSONNELLE` dans `motifs.py` |
| Ajuster le type deviné au dépôt | `MOTS_TYPE` dans `ingestion/lecteurs.py` (nom du fichier) ; `TITRE_POLITIQUE` et `POLITIQUE_THEMES_SURS` dans `motifs.py` (contenu) |
| Corriger le comportement d'un contrôle | Sa fonction `@controle("ID")` dans `conformite/controles/regles.py` |
| Ajouter un contrôle | La grille JSON, sa fonction dans `regles.py`, sa condition éventuelle dans `selection.py` ; les tests vérifient que rien ne manque |
| Ajouter un dossier de test | Un répertoire dans `exemples/dossiers/` et ses verdicts dans `exemples/attendus.json` |
| Changer un prompt | `conformite/llm/prompts.py`, et incrémenter `VERSION_PROMPTS` |
| Brancher un autre modèle | Une classe avec `generer_json()` dans `conformite/llm/`, déclarée dans `llm/__init__.py` |

Avant chaque push : `python -m pytest` et `python -m conformite evaluer`.

---

*Les organismes, personnes et coordonnées des dossiers d'exemple sont fictifs. Cet outil est une aide à l'analyse : il ne remplace pas l'avis d'un juriste.*
