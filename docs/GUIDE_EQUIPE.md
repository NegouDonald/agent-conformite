# Guide d'équipe : comprendre et expliquer le projet

Ce guide sert à ce que chaque membre de l'équipe puisse expliquer le projet, le démontrer et répondre aux questions, même sur une partie qu'il n'a pas codée.

---

## 1. Le projet en une phrase, en 30 secondes, en 2 minutes

**En une phrase.** Un agent qui lit les documents décrivant un traitement de données personnelles, repère les écarts avec la loi camerounaise n° 2024/017, propose des corrections en citant l'article et le passage concernés, et laisse un humain valider.

**En 30 secondes.** Vérifier à la main qu'un traitement respecte la loi 2024/017 prend des heures par dossier, et une organisation en a des dizaines. Notre agent lit la fiche de registre, le formulaire et la politique de confidentialité, applique une grille de 66 contrôles tirée de la loi, et produit des constats qui citent toujours deux sources : l'article de loi et la phrase exacte du document. Du code vérifie chaque citation avant qu'un humain ne la voie, et c'est l'humain qui valide. Tout est tracé dans un journal infalsifiable.

**En 2 minutes**, dérouler ces quatre points :
1. **Le problème** : la loi 2024/017 s'applique pleinement depuis le 23 juin 2026 (fin du délai de 18 mois, art. 73). Les audits manuels ne passent pas à l'échelle.
2. **La réponse** : un pipeline en 8 étapes — dépôt, ingestion, pseudonymisation, extraction, contrôles, garde-fous, revue humaine, rapport.
3. **Ce qui le rend fiable** : le modèle ne cite jamais la loi de mémoire, chaque citation est vérifiée par du code, les points juridiquement délicats sont réservés au référent, et le journal est chaîné par empreintes.
4. **Ce qui le fait passer à l'échelle** : import par lot, analyses en parallèle, cache, tableau de bord multi-dossiers, revue groupée.

---

## 2. Ce qu'il faut savoir de la loi 2024/017

### Les quatre critères du défi

| Critère | Ce que dit la loi | Contrôles |
|---|---|---|
| Finalité | Déterminée, explicite et légitime ; pas de réutilisation incompatible (art. 11) | FIN-01 à FIN-04 |
| Base légale | Consentement préalable, libre, éclairé, spécifique et univoque ; trois exceptions seulement (art. 9) | BAS-01 à BAS-07 |
| Minimisation | Imposée en termes explicites pour les mineurs (art. 18) et l'interconnexion (art. 36) ; ailleurs, bonne pratique | MIN-01 à MIN-05 |
| Durée de conservation | Limitée à ce qui est nécessaire, précisée dans l'autorisation (art. 13 et 28) | CON-01 à CON-05 |

### Six points où la loi camerounaise diffère du RGPD européen

Ce sont les écarts que l'agent trouve le plus souvent dans des politiques copiées de modèles européens. À connaître par cœur pour la présentation.

1. **Pas d'« intérêt légitime » ni d'« exécution du contrat »** : l'art. 9 n'admet que le consentement et trois exceptions (obligation légale, mission d'intérêt public, préservation de la santé). → BAS-02
2. **Autorisation préalable** de l'Autorité pour tout traitement (art. 19) et pour tout transfert hors du Cameroun (art. 32). → FRM-01, TRF-02
3. **Violation de données** : informer sans délai l'Autorité **et** les personnes concernées, dans tous les cas (art. 22). → SEC-05
4. **Profilage** puni de 3 à 10 ans d'emprisonnement (art. 65). → PRF-01
5. **Données sensibles plus larges** : l'origine régionale ou linguistique et les transactions bancaires en font partie (art. 5). Un champ « région d'origine » dans un formulaire est donc une donnée sensible. → SEN-01
6. **La réclamation se fait auprès de l'Autorité camerounaise**, pas de la CNIL. → INF-04

### Deux points que la loi laisse ouverts

- L'art. 48 interdit le traitement de certaines données sensibles, mais l'art. 66 sanctionne leur conservation « sans le consentement exprès » : faut-il en déduire qu'avec un consentement exprès, c'est permis ?
- L'art. 65 punit le profilage sans exception, mais l'art. 44 admet les décisions automatisées avec consentement.

L'agent ne tranche pas ces points : il les marque « à vérifier » et le référent juridique décide. C'est un bon exemple à montrer du rôle de l'humain.

---

## 3. Lexique technique

| Terme | Sens dans le projet |
|---|---|
| Dossier | Un traitement de données à auditer, avec ses documents |
| Segment | Un morceau de document (paragraphe, élément de liste, ligne de tableau, champ de formulaire) |
| Ancre | L'adresse stable d'un segment : `POL-p1-§12` = politique, page 1, 12e segment |
| Contrôle | Une ligne de la grille (66 au total) : une question, des articles, des critères d'écart |
| Constat | Ce que l'agent conclut pour un contrôle : verdict, explication, extrait, articles, correction, confiance |
| Verdict | `conforme`, `ecart`, `information_manquante`, `non_applicable`, `a_verifier_humain` |
| Gravité | `critique` (poids 10), `majeure` (5), `mineure` (2) |
| Méthode | `regle` (vérifié en Python), `llm` (jugement du modèle), `mixte` (règle puis modèle) |
| Fiche consolidée | Les 20 informations clés du traitement extraites des documents (finalités, bases, durées…) |
| Indicateurs | Les faits qui décident des contrôles applicables : mineurs, transfert, profilage… |
| Garde-fou | Une vérification en code d'un constat (article existant, extrait réel…) |
| Point délicat | Un contrôle dont les écarts sont réservés au référent juridique (`verdict_par_defaut`) |
| Mode hors ligne | Tous les contrôles évalués par des règles : aucune clé API, résultats reproductibles |
| Mode LLM | Les contrôles `llm` et `mixte` confiés au modèle (API Claude ou modèle local) |
| Journal chaîné | Chaque événement contient l'empreinte du précédent : toute modification se voit |

---

## 4. Suivre une analyse pas à pas (dossier de l'école)

1. **Dépôt.** Trois fichiers : `registre_inscriptions.md`, `formulaire_preinscription.html`, `politique_confidentialite.html`. Le type est deviné d'après le nom (mots entiers), sinon d'après le contenu ; on peut aussi le choisir au dépôt.
2. **Ingestion.** 16 segments pour le registre, 16 pour le formulaire, 21 pour la politique. Le formulaire révèle ses champs : « Région d'origine * » est obligatoire, la case « J'accepte de recevoir la lettre d'information et les offres de nos partenaires » est **pré-cochée**.
3. **Extraction.** Les indicateurs s'allument : `mineurs` (élèves), `prospection`, `transfert` (Google Forms, WhatsApp, Mailchimp), `sensibles` (origine régionale, religion), `consentement_base`.
4. **Sélection.** 54 contrôles s'appliquent, 12 sont écartés avec leur raison (« Aucune décision automatisée », « Aucune interconnexion de fichiers »…).
5. **Contrôles.** Trois exemples réels :
   - **BAS-04** — écart : *Case pré-cochée « J'accepte de recevoir la lettre d'information… » : un consentement doit être un acte positif.* Extrait : `FOR-p1-§14`. Base : art. 9 al. 1 et art. 5.
   - **INF-04** — écart : *La réclamation est renvoyée vers une autorité étrangère…* Extrait : « Vous pouvez introduire une réclamation auprès de la CNIL. » (`POL-p1-§21`). Base : art. 21.
   - **SEN-01** — à vérifier : *Données sensibles collectées : origine régionale, religion. Consentement exprès requis ; licéité à confirmer (art. 48 et 66).*
6. **Garde-fous.** Chaque article cité existe, chaque passage est retrouvé à 100 %. Les écarts sur des points délicats (BAS-02, SEN-01) passent en « à vérifier ».
7. **Score.** 40,7 / 100, « non conforme » (plusieurs écarts critiques).
8. **Revue.** L'analyste traite la file en commençant par les écarts critiques ; le référent tranche les points « à vérifier » ; le score bouge à chaque décision.
9. **Rapport.** Brouillon tant que tout n'est pas décidé, puis validé par le référent ; il porte les empreintes des documents et la tête du journal.

Le dossier `boutique-kmer-artisanat`, lui, obtient 100 / 100 : il prouve que l'agent ne voit pas d'écart partout.

---

## 5. Scénario de démo (6 à 7 minutes)

Préparer avant : serveur lancé, base vide, `lot.zip` créé (`python -m conformite lot exemples/dossiers -o lot.zip`).

| Temps | Action | À dire |
|---|---|---|
| 0:00 | Page d'accueil vide | « Une organisation a des dizaines de traitements. Voici comment on les audite tous. » |
| 0:30 | **Nouveau dossier** → déposer les 3 fichiers de l'école → **Créer et analyser** | « Trois documents, trois formats. L'agent les découpe en segments ancrés. » |
| 1:00 | Page d'analyse : score 40,7, « non conforme » | « En moins d'une seconde hors ligne, une quinzaine d'appels en mode LLM. » |
| 1:30 | Ouvrir **BAS-04** | « Trois panneaux : la preuve dans le document, l'article de loi officiel, la correction. Rien n'est cité de mémoire. » |
| 2:15 | Ouvrir **INF-04** (CNIL) | « Erreur typique d'une politique copiée d'un modèle européen. » |
| 2:45 | Ouvrir **SEN-01**, montrer la mention « point délicat » | « Les articles 48 et 66 se contredisent en apparence. L'agent ne tranche pas : c'est le rôle du référent. » Basculer sur le référent juridique et valider. |
| 3:30 | Rejeter un constat avec le motif « faux positif » | « Un motif est obligatoire. Les rejets servent à mesurer la précision de l'agent. » Montrer que le score change. |
| 4:00 | **Journal** du dossier | « Chaque étape et chaque décision sont chaînées par empreinte. Modifier une ligne en base casse la chaîne. » |
| 4:30 | **Rapport** PDF | « Brouillon tant que tout n'est pas revu. Il porte les empreintes des documents. » |
| 5:00 | **Import par lot** → `lot.zip` → tableau de bord | « Le passage à l'échelle : cinq dossiers d'un coup, une matrice qui montre où sont les problèmes. La boutique est à 100 : l'agent ne crie pas au loup. Le rapport technique est classé hors champ : l'agent ne note pas ce qui n'est pas un traitement de données. La carte de fidélité n'a que sa politique : l'agent sépare ce qu'il a trouvé de ce qu'il n'a pas pu lire (« pièces à fournir »). » |
| 6:00 | Conclure | « L'agent propose, le code vérifie, l'humain décide. » |

---

## 6. Questions probables du jury

**Pourquoi ne pas simplement demander à ChatGPT ?**
Un modèle seul cite des articles qui n'existent pas, invente des passages et ne garde aucune trace. Chez nous, le texte des articles lui est fourni, chaque citation est vérifiée par du code contre la loi et contre le document, les points délicats vont à l'humain, et tout est journalisé. Un test le démontre avec un faux modèle qui se trompe exprès : les erreurs sont rattrapées.

**Comment évitez-vous les hallucinations ?**
Quatre verrous : le texte officiel est dans le prompt ; la sortie est forcée dans un schéma ; l'article cité doit exister et appartenir au contrôle ; le passage cité doit se retrouver dans le document à 90 % au moins. Un écart dont la citation n'est pas retrouvée n'est jamais présenté comme établi : il part à l'humain.

**Pourquoi des règles et un modèle ?**
Les règles sont gratuites, reproductibles et testables : elles tournent sans réseau. Le modèle comprend ce que les mots-clés ratent. Les contrôles de pure présence (le registre contient-il ses mentions obligatoires ?) restent en Python même en mode LLM.

**Et la confidentialité des documents analysés ?**
Avant tout appel à un modèle externe, les e-mails, téléphones, CNI et noms sont remplacés par des jetons ; la table de correspondance ne quitte pas le serveur. Pour une souveraineté complète, l'agent fonctionne avec un modèle local (Ollama). Nous savons aussi qu'un serveur ou une API à l'étranger est un transfert au sens de la loi.

**Comment ça passe à l'échelle ?**
Import par lot ZIP, analyses en parallèle, cache par empreinte (un dossier ré-analysé ne coûte aucun appel), revue groupée des constats identiques, tableau de bord qui priorise. Le temps humain se concentre sur les écarts, pas sur la lecture.

**Comment mesurez-vous la qualité ?**
Sur des dossiers dont les écarts sont connus : rappel des écarts critiques, précision, citations vérifiées, temps par dossier. `python -m conformite evaluer` les calcule ; la CI les relance à chaque push. Les dossiers actuels ont servi à mettre au point les règles, donc il faut un jeu de test indépendant pour une mesure honnête : c'est notre prochaine étape.

**Que se passe-t-il quand la loi ou ses décrets évoluent ?**
La loi et la grille sont des fichiers JSON versionnés. On met à jour la grille, on relance : la page du dossier affiche les nouveaux écarts et ceux qui ont disparu. Les contrôles qui attendent un texte d'application sont déjà marqués.

**Et les documents scannés ?**
OCR Tesseract en français, inclus dans l'image Docker. La loi elle-même nous est parvenue en scan : nous l'avons passée en OCR après avoir retiré le filigrane, puis relue.

**Qui est responsable si l'agent se trompe ?**
L'humain qui valide. L'agent est une aide à l'analyse ; le rapport final n'existe qu'après validation par un référent juridique, et chaque décision est tracée avec son auteur.

---

## 7. Répartition du travail

| Pôle | Fichiers principaux | Premières tâches |
|---|---|---|
| Pipeline et garde-fous | `conformite/controles/`, `extraction.py`, `garde_fous.py`, `llm/` | Mesurer le mode LLM sur les dossiers d'exemple ; enrichir `motifs.py` avec les formulations rencontrées |
| Interface et rapport | `conformite/web/`, `rapport.py` | Tester le parcours de revue avec un vrai utilisateur ; ajouter l'authentification |
| Grille, tests et évaluation | `data/referentiel/`, `exemples/`, `tests/` | Rédiger 10 à 15 nouveaux dossiers fictifs **sans regarder les règles**, avec leurs verdicts attendus ; faire relire la grille par un juriste |

---

## 8. Avant la présentation

- [ ] `python -m pytest` passe
- [ ] `python -m conformite evaluer` affiche les indicateurs
- [ ] Le serveur démarre sur une base vide ; `lot.zip` est prêt
- [ ] L'export PDF fonctionne (WeasyPrint installé ou Docker)
- [ ] Si le mode LLM est montré : clé API configurée, analyse testée la veille (le cache rend la démo instantanée)
- [ ] Chacun sait expliquer les six différences avec le RGPD et les deux points ouverts de la loi
