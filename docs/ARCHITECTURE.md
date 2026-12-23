# Architecture de l'agent de conformité

Ce document explique comment le code est organisé, ce que fait chaque module, comment une analyse se déroule, et pourquoi les choix techniques ont été faits. Il complète le [README](../README.md).

---

## 1. Vue d'ensemble

```
                 ┌──────────────────────────── Navigateur ou client API ───────────────────────────┐
                 │                                                                                   │
                 ▼                                                                                   ▼
        web/pages.py (HTML)                                                                 web/api.py (JSON)
                 │                                                                                   │
                 └──────────────────────────────► services.py ◄──────────────────────────────────────┘
                                                      │
          ┌───────────────────┬───────────────────────┼─────────────────────────┬────────────────────┐
          ▼                   ▼                       ▼                         ▼                    ▼
   ingestion/lecteurs   executeur.py ──► pipeline.py ──► extraction / controles / garde_fous    rapport.py
   (au dépôt)           (workers)              │                    │                           (HTML/PDF/JSON)
                                               ▼                    ▼
                                         journal.py           llm/ (Claude, Ollama, cache)
                                               │
                                               ▼
                                   modeles.py + db.py (SQLite / PostgreSQL)
```

Trois idées structurent le code :

1. **Le référentiel est une donnée, pas du code.** La loi et la grille sont des fichiers JSON (`data/referentiel/`). Le code lit la grille ; il ne réécrit jamais une règle juridique en dur, sauf la façon de la détecter.
2. **Une seule interface pour le modèle de langage.** Tout passe par `generer_json(systeme, utilisateur, schema, nom_outil)`. Changer de fournisseur ne touche pas le pipeline.
3. **Le code vérifie ce que le modèle affirme.** Le modèle propose ; `garde_fous.py` contrôle chaque citation contre la loi et contre le document avant qu'un humain ne voie le constat.

---

## 2. Les modules un par un

### `referentiel.py` — la base juridique

- `charger_loi()` lit `loi_2024_017_articles.json` : 75 articles, chacun découpé en alinéas.
- `charger_grille()` lit `grille_controle_loi_2024_017.json` : 66 contrôles, chacun avec sa question, ses articles, ses critères d'écart, sa gravité, sa méthode (`regle`, `llm`, `mixte`), sa condition d'application et sa correction type.
- `Loi.existe("Art. 9 al. 2")` et `Loi.texte(...)` servent aux garde-fous et aux prompts : le texte cité vient toujours d'ici.

### `ingestion/lecteurs.py` — du fichier aux segments

Chaque format a son lecteur ; tous produisent des `SegmentBrut(texte, page, genre)` :

| Format | Bibliothèque | Particularités |
|---|---|---|
| PDF | pypdf | Les lignes d'un même paragraphe sont recollées ; titres et puces repérés ; sans couche texte → OCR si installé |
| Word | python-docx | Paragraphes et tableaux dans l'ordre ; une ligne de tableau devient « Rubrique : valeur » |
| HTML | BeautifulSoup | Texte bloc par bloc ; **champs de formulaire** décrits (libellé, obligatoire, pré-coché) ; l'état d'une case est écrit dans le texte (`[Case pré-cochée] …`) pour pouvoir le citer |
| Markdown, texte | — | Titres, listes, tableaux |
| Image | Tesseract (option) | OCR en français |

**Type du document.** Choisi au dépôt, sinon deviné : `type_d_apres_nom()` cherche des mots entiers du nom (`MOTS_TYPE` : « form » ne reconnaît pas « formation » ni « information »), puis `extraction.deviner_type_contenu()` regarde le contenu (un titre de politique avec au moins 3 thèmes de `motifs.PERTINENCE` → politique, même avec quelques champs ; sinon un champ qui collecte une donnée personnelle → formulaire ; sinon un titre de politique avec 2 thèmes → politique ; sinon annexe). L'origine du type est gardée dans `meta["type_origine"]` (`choisi`, `nom`, `contenu`, `defaut`). `services.avertissements_document()` ajoute aux avertissements de lecture ceux qui portent sur le type : type deviné d'après le contenu ou non reconnu, formulaire sans aucun champ de saisie (et qui ressemble à une politique, le cas échéant). Ils sont calculés à l'affichage, donc valent aussi pour les documents déjà déposés, et apparaissent sur le dossier, sur l'analyse, dans l'API et au journal.

**Changer le type après le dépôt** (`services.changer_type_document`, bouton « Changer le type », `POST /api/documents/{id}/type`). Les ancres du document changent de préfixe (`FOR-p1-§8` devient `POL-p1-§8`) ; l'ancien préfixe est gardé dans `meta["codes_precedents"]`. Les analyses déjà faites ne changent pas : leurs constats gardent l'ancre d'origine, et `retrouver_segment()` la résout par ce préfixe et la position (page, ordre), pour que la page d'un constat montre toujours son passage. Un code qu'un document a porté n'est jamais attribué à un autre document du dossier (`_code_libre`). Le changement est refusé pendant une analyse en cours, et journalisé (`document_type_modifie`).

Au dépôt (`services.ajouter_document`), chaque segment reçoit une **ancre stable** : `POL-p2-§4` = politique, page 2, quatrième segment. Les ancres permettent de citer un passage et de le retrouver. Un document dont l'empreinte SHA-256 est déjà connue n'est pas relu.

### `texte.py` — chercher sans perdre la citation

`normaliser()` passe le texte en minuscules sans accents **en gardant la même longueur**. Une position trouvée dans le texte normalisé vaut donc dans le texte d'origine : `phrase_autour()` renvoie la phrase exacte, telle qu'écrite dans le document. C'est ce qui garantit qu'une citation produite par une règle passe toujours le garde-fou « extrait réel ».

### `pseudonymisation.py`

Avant tout appel à un modèle externe, les e-mails, téléphones camerounais, numéros de CNI et noms précédés d'une civilité deviennent `[EMAIL_1]`, `[TEL_1]`, `[CNI_1]`, `[PERSONNE_1]`. La même valeur donne toujours le même jeton. La table de correspondance reste en mémoire le temps de l'analyse ; elle n'est ni stockée ni journalisée. Les réponses du modèle sont restaurées avant d'être vérifiées et affichées. Les segments, la fiche consolidée et les indices des règles sont tous pseudonymisés (un test le vérifie).

### `extraction.py` — fiche consolidée et indicateurs

- `extraire_heuristique()` remplit les 20 champs du `schema_extraction` de la grille en cherchant rubriques et mots-clés ; chaque valeur garde les ancres qui la justifient.
- `extraire_avec_llm()` demande la même fiche au modèle, puis complète les champs vides avec l'heuristique.
- `evaluer_pertinence()` vérifie d'abord que les documents décrivent un traitement de données personnelles : au moins deux thèmes de `motifs.PERTINENCE` (finalités, conservation, droits…) ou un champ de formulaire qui collecte une donnée personnelle. Sinon l'indicateur `hors_champ` écarte tous les contrôles, aucun appel au modèle n'est fait et l'analyse est classée « Hors champ », sans score. `forcer=True` (bouton « Analyser quand même », `?forcer=true` dans l'API) passe outre ; l'indicateur `hors_champ_force` le garde en mémoire.
- `calculer_indicateurs()` produit les faits qui décident des contrôles applicables : `mineurs`, `transfert`, `profilage`, `decision_auto`, `sensibles`, `bancaire`, `consentement_base`, `duree_chiffree`, etc. Ils s'appuient sur des **affirmations** : une phrase négative (« aucun transfert n'a lieu ») ou l'énoncé d'un droit (« droit de ne pas faire l'objet d'une décision automatisée ») ne compte pas.

### `controles/` — le moteur de contrôles

| Fichier | Rôle |
|---|---|
| `motifs.py` | Le vocabulaire : listes d'expressions régulières par thème (finalités vagues, bases légales du RGPD, données sensibles, services étrangers, droits de l'art. 21…). C'est le fichier à enrichir en premier. |
| `contexte.py` | La classe `Contexte` : segments, champs du formulaire, fiche, indicateurs, et les recherches utiles (`premier`, `section`, `chercher_affirmatif`, `segment_du_champ`). Quand un titre et le texte qui le suit contiennent le motif, `premier` cite le texte. |
| `selection.py` | Une fonction par condition de la grille (« Des personnes de moins de 18 ans sont concernées » → `indicateurs["mineurs"]`). Un contrôle écarté devient `non_applicable` avec sa raison. |
| `regles.py` | Les 66 contrôles en Python, chacun décoré par `@controle("ID")`. Pour les contrôles `regle`, la fonction fait foi ; pour `llm` et `mixte`, elle sert en mode hors ligne et d'indice pour le modèle. `absent()` écrit les constats d'absence : il ne cite que les documents lus, et rend « information manquante » (pas « écart ») si un document où l'information se trouve d'habitude n'a pas été fourni. La minimisation et les données sensibles se lisent dans les champs du formulaire et dans les listes de données (`extraction.segments_donnees` : rubriques du registre, section « Quelles données ? » de la politique). |
| `evaluation.py` | L'orchestration : règles d'abord, puis un appel au modèle par catégorie ; un contrôle oublié est relancé seul, puis remplacé par la règle (signalé) ; `contre_lecture()` pour les écarts critiques. |

### `garde_fous.py`

Voir le tableau du README. Points d'implémentation :

- la similarité d'un passage est calculée avec `rapidfuzz.partial_ratio` sur le texte compacté, d'abord dans le segment cité, puis dans tous les segments du même document (l'ancre est corrigée si le passage est ailleurs) ;
- une ancre recopiée par le modèle en tête du passage (`[POL-p1-§8] …`, motif `ANCRE_EN_TETE`) est retirée avant la comparaison, et reprise comme localisation si celle-ci manque ;
- un écart dont la citation n'est pas retrouvée devient « à vérifier » : on ne montre jamais comme établi un écart fondé sur un passage introuvable ;
- `_verifier_piece()` : un écart sans passage cité, sur un contrôle (hors REG-01) dont un document nécessaire n'a pas été fourni, devient « information manquante » si les règles concluent de même (garde-fou `piece_manquante`). Les écarts appuyés sur un passage réel ne sont pas touchés ;
- la **priorité** d'un constat (1 = à revoir en premier) dépend de sa gravité, de son verdict et de sa confiance.

### `pipeline.py` — les étapes 2 à 6

`executer_analyse(analyse_id, fournisseur)` ouvre sa propre session, enchaîne les étapes, met à jour `analyse.etape` et `analyse.progression` (affichées en direct), écrit chaque étape au journal, enregistre les 66 constats (un par contrôle, y compris les non applicables), puis calcule le score. Toute exception met l'analyse en statut `erreur` avec son message, et la trace au journal.

### `executeur.py`

Un `ThreadPoolExecutor` de `CONFORMITE_WORKERS` fils. `soumettre(analyse_id)` est la seule interface utilisée ; la remplacer par une file Redis (arq, Celery) ne change que ce fichier.

### `services.py`

Toutes les règles métier hors pipeline : création de dossier, dépôt (taille maximale, type deviné, cache par empreinte), lot ZIP (un répertoire = un dossier, aucune extraction sur disque), décisions humaines (droits, motifs, propagation), validation du rapport, comparaison de deux analyses.

**Pièces à fournir.** `score.pieces_a_fournir()` regroupe les constats « information manquante » des contrôles qui ont besoin d'un document non fourni (d'après les indicateurs `registre_fourni`, `formulaire_fourni`, `politique_fourni`, pris au moment de l'analyse), et calcule les points de score qu'ils retirent. `file_de_revue()` est la file examinée un par un : elle les exclut. `constats_a_revoir()` les garde, car la validation du rapport les attend. `confirmer_pieces_manquantes()` les valide en une fois, une décision tracée par constat. Le rapport les présente dans une section « Pièces à fournir » et non parmi les écarts.

### `journal.py`

`journaliser()` lit la dernière empreinte du dossier, calcule la nouvelle sur un JSON canonique (clés triées), et valide immédiatement. `verifier_chaine()` recalcule tout et renvoie la première entrée altérée. Un verrou par dossier garantit l'ordre dans le processus.

### `rapport.py`

Construit les données du rapport à partir des **verdicts effectifs** (décision humaine si elle existe, proposition sinon). Rend `web/templates/rapport.html` en HTML, puis en PDF avec WeasyPrint. Le JSON reprend les mêmes données.

### `llm/`

| Fichier | Rôle |
|---|---|
| `base.py` | `FournisseurLLM` (interface), `ClientLLM` (cache par empreinte, mesure du temps, trace de chaque appel et de chaque échec) ; `ErreurLLM` (réponse inutilisable : on réessaie puis on se replie) et `ModeleIndisponible` (service injoignable : plus aucun appel, le reste de l'analyse passe aux règles) |
| `anthropic_fournisseur.py` | API Claude : sortie structurée (`output_config.format`) ; schéma adapté (`additionalProperties: false`, sans bornes numériques) ; réponses tronquées ou refusées rejetées ; erreurs du SDK converties en `ErreurLLM` / `ModeleIndisponible` |
| `compatible_openai.py` | Ollama, vLLM, LM Studio… : `response_format=json_object`, extraction robuste du JSON |
| `prompts.py` | Prompts système et schémas de sortie ; `VERSION_PROMPTS` enregistrée dans chaque analyse |

Le prompt d'évaluation donne au modèle, pour chaque contrôle : la question, les critères d'écart, la condition, la note de la grille, la correction type, et **le texte officiel des articles autorisés**. Il reçoit aussi la fiche consolidée, les indices des règles (contrôles `mixte`) et tous les segments avec leurs ancres.

---

## 3. Modèle de données

| Table | Contenu principal |
|---|---|
| `utilisateur` | nom, rôle (analyste, referent, admin) |
| `dossier` | nom du traitement, organisation |
| `document` | type, nom, chemin, empreinte, taille, métadonnées (champs de formulaire, avertissements) |
| `segment` | document, ancre, page, ordre, genre, texte |
| `analyse` | dossier, statut, étape, progression, versions (grille, prompts), fournisseur, modèle, fiche, indicateurs, score, classement, durée, statut du rapport |
| `constat` | analyse, contrôle, source (regle, heuristique, llm, systeme), verdict, gravité, extrait (document, passage, ancre), articles, correction, confiance, citation vérifiée, garde-fous, priorité ; et la décision humaine : statut, verdict final, gravité finale, correction finale |
| `decision` | constat, utilisateur, action, état avant, état après, motif, commentaire, horodatage |
| `journal` | dossier, analyse, type, contenu JSON, horodatage, empreinte précédente, empreinte |
| `cache_llm` | empreinte de la requête, modèle, réponse |

Les tables sont créées au démarrage (`db.initialiser_base()`), avec trois utilisateurs de démonstration. Pour faire évoluer le schéma en production, ajouter Alembic.

---

## 4. Déroulé d'une analyse

```
POST /api/dossiers/{id}/analyses
  └─ services.lancer_analyse        crée la ligne « analyse » (versions, fournisseur), soumet aux workers → 202
       └─ pipeline.executer_analyse
            ├─ journal : analyse_demarree (documents + empreintes)
            ├─ construire_contexte : segments + champs de formulaire du dossier
            ├─ pertinence → journal (hors champ : aucun contrôle évalué, aucun appel au modèle)
            ├─ [LLM] pseudonymisation → journal : nombre de jetons par catégorie
            ├─ extraction (LLM, repli heuristique si échec) → fiche + indicateurs → journal
            ├─ selection → applicables / non applicables (avec raisons) → journal
            ├─ evaluation, catégorie par catégorie (progression 40 → 80 %)
            │    ├─ contrôles « regle » : regles.py
            │    └─ autres : LLM (indices des règles pour « mixte ») ou heuristiques hors ligne
            ├─ garde-fous sur chaque constat (+ contre-lecture des critiques en mode LLM ; impossible → « à vérifier »)
            ├─ enregistrement des 66 constats → journal : constats_proposes, appel_llm (×n)
            └─ score → journal : analyse_terminee
```

Puis, côté humain : chaque `POST /api/constats/{id}/decision` enregistre une `decision`, écrit `decision_humaine` au journal et recalcule le score ; `POST /api/analyses/{id}/validation` vérifie qu'il ne reste rien à décider et écrit `rapport_valide`.

---

## 5. Choix techniques et leurs raisons

| Choix | Raison | Alternative écartée |
|---|---|---|
| Règles **et** LLM, avec les mêmes garde-fous | Les règles sont reproductibles, gratuites et testables ; le modèle comprend les paraphrases. Les garde-fous rendent le modèle vérifiable. | Tout LLM : coûteux, non reproductible, difficile à tester. Tout règles : rate les formulations imprévues. |
| Un appel LLM par **catégorie** | Une quinzaine d'appels par dossier au lieu de 50 ; les contrôles d'une même catégorie partagent le même contexte. | Un appel par contrôle : plus cher et plus lent. |
| Sortie structurée (`output_config.format`) | Le JSON respecte le schéma ; Pydantic valide en plus. | Analyse de texte libre : fragile. Appel d'outil forcé : refusé par les modèles Claude récents. |
| Repli sur les règles si le modèle échoue | Une panne du modèle ne doit pas faire échouer l'audit ; le mode dégradé est signalé. | Arrêter l'analyse en erreur. |
| Citations vérifiées par similarité | Le modèle peut reformuler ou inventer un passage ; on accepte une petite variation (espaces, apostrophes) mais pas plus. | Faire confiance au modèle. |
| Ancres de segment | Une citation pointe vers un endroit précis, que l'écran de revue surligne. | Numéros de ligne : instables selon le format. |
| Journal chaîné | Preuve d'intégrité simple, vérifiable sans infrastructure. | Signature par horodatage externe : plus lourd, à envisager plus tard. |
| Pages rendues côté serveur | Un seul service, aucune compilation de front, fonctionne sans JavaScript. | Next.js : prévu si l'interface s'enrichit ; l'API est déjà complète. |
| SQLite par défaut, PostgreSQL en production | Démarrage sans installation ; même code. | — |
| pypdf | Licence permissive. | PyMuPDF (AGPL). |

---

## 6. Sécurité et protection des données de l'outil

L'outil manipule lui-même des documents qui peuvent contenir des données personnelles : il est soumis à la loi qu'il contrôle.

- **Pseudonymisation** avant tout appel externe (désactivable seulement pour un modèle local).
- **Modèle local** possible (Ollama) : aucun document ne quitte le serveur.
- **Hébergement** : un serveur ou une API hors du Cameroun est un transfert (art. 5 et 32). Pour une démo avec des documents fictifs, c'est acceptable ; en production, héberger au Cameroun ou obtenir l'autorisation de transfert.
- **Lots ZIP** lus en mémoire : pas d'extraction sur disque, donc pas de traversée de répertoires ; taille par fichier et nombre de fichiers plafonnés.
- **Fichiers déposés** stockés sous un nom assaini préfixé de leur empreinte.
- **À faire avant la production** : authentification, HTTPS, chiffrement du stockage, durée de conservation des documents déposés, registre propre à l'outil.

---

## 7. Faire évoluer l'agent

**Améliorer une détection.** Ajouter le motif dans `controles/motifs.py`. Exemple : une politique écrit « vos informations sont gardées sans limitation de durée » → ajouter `r"sans limitation de duree"` à `DUREE_VAGUE`. Lancer `python -m pytest` et `python -m conformite evaluer`.

**Ajouter un contrôle.**
1. L'ajouter dans `data/referentiel/grille_controle_loi_2024_017.json` (identifiant, catégorie, question, articles, critères, gravité, méthode, correction type, condition éventuelle) et incrémenter la version de la grille.
2. Écrire sa fonction dans `controles/regles.py` avec `@controle("NOUVEL-ID")`.
3. Si le contrôle a une condition, l'ajouter dans `controles/selection.py`.
4. Les tests `test_referentiel.py` échouent tant qu'une étape manque.

**Changer de modèle.** Régler `CONFORMITE_FOURNISSEUR_LLM` et `CONFORMITE_MODELE_LLM`. Pour un nouveau fournisseur : une classe avec `nom`, `modele` et `generer_json()`, puis une ligne dans `llm/creer_fournisseur()`.

**Passer à Redis.** Réécrire `executeur.soumettre()` pour pousser `analyse_id` dans une file, et lancer des workers qui appellent `pipeline.executer_analyse()`.

**Nouvelle version de la grille.** Relancer les analyses : la page du dossier affiche le différentiel (nouveaux écarts, écarts disparus) entre les deux dernières analyses.
