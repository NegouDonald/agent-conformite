"""Vocabulaire de détection : les expressions que les règles et heuristiques recherchent.

Tous les motifs sont des expressions régulières appliquées au texte NORMALISÉ
(minuscules, sans accents, apostrophe droite). Écrivez-les donc sans accents.
Pour enrichir la détection, ajoutez un motif dans la bonne liste : aucun autre
code n'est à modifier.
"""

# --- Finalité -----------------------------------------------------------------
TITRE_FINALITE = [r"finalit", r"pourquoi (collectons|traitons|utilisons)", r"utilisation de vos donnees", r"objectifs? du traitement"]
FINALITE_PHRASE = [r"nous utilisons vos donnees pour", r"vos donnees (sont|seront) utilisees pour", r"afin de"]
FINALITES_VAGUES = [
    r"ameliorer (nos|les) services",
    r"usage interne",
    r"toutes fins utiles",
    r"a des fins commerciales",
    r"toute autre finalite",
    r"\betc\b",
    r"fins diverses",
    r"tout autre usage",
]
REUTILISATION = [
    r"\b(ceder|vendre|revendre|louer|monetiser)\b.{0,50}(donnees|fichier|coordonnees)",
    r"(partag|transmett|communiqu).{0,40}partenaires? commerciaux",
    r"(entrainer|entrainement|ameliorer).{0,40}(intelligence artificielle|modeles?|algorithmes?)",
    r"a d'autres fins",
]

# --- Base légale --------------------------------------------------------------
TITRE_BASE = [r"base (legale|juridique)", r"fondement (legal|juridique)", r"licite"]
BASE_CONSENTEMENT = [r"consentement"]
BASE_INTERET_LEGITIME = [r"interet legitime", r"interets legitimes"]
BASE_CONTRAT = [r"execution (d'un|du|de notre|de votre) contrat", r"mesures precontractuelles", r"necessaires? (a|pour) l'execution"]
BASE_OBLIGATION = [r"obligations? legales?"]
BASE_INTERET_PUBLIC = [r"mission d'interet public", r"exercice de l'autorite publique"]
BASE_SANTE = [r"preservation de la sante", r"sauvegarde de la vie", r"interets? vita"]
REFERENCE_TEXTE = r"(loi|decret|arrete|ordonnance|code|article|art\.)\s*(n[°o.]*)?\s*\d"
CONSENTEMENT_IMPLICITE = [
    r"en (continuant|poursuivant|naviguant|utilisant)",
    r"en (soumettant|envoyant|validant) ce formulaire,? vous (acceptez|consentez)",
    r"vous (etes repute|etes reputee|reconnaissez avoir) (accepte|consenti)",
    r"l'inscription vaut (acceptation|consentement)",
]
RETRAIT_CONSENTEMENT = [r"retirer (votre|son|le|leur) consentement", r"retrait (de votre|du|de son) consentement", r"revenir sur (votre|son) consentement"]

# --- Mineurs ------------------------------------------------------------------
# Attention : sans accents, « élève » et « élevé » s'écrivent pareil. On exige donc un déterminant.
MINEURS = [
    r"\bmineurs?\b",
    r"\b(l'|les |des |chaque |cet |votre |nom de l'|prenom de l')eleves?\b",
    r"\bparents? d'eleves?",
    r"moins de (18|dix-huit) ans",
    r"\b(collegiens?|lyceens?|ecoliers?)\b",
    r"\bvotre enfant\b|\benfants? (inscrits?|scolarises?|mineurs?)",
    # Âge minimal inférieur à 18 ans : « ouverte à toute personne âgée de 16 ans révolus ».
    # On exige « âgé(e) de » ou « révolus » pour ne pas confondre avec une durée (« conservées 5 ans »).
    r"\bagee?s? (de |d'au moins |de plus de |d'au minimum )?([1-9]|1[0-7]) ans\b",
    r"\b(des|a partir de|avoir|ayant) ([1-9]|1[0-7]) ans revolus\b",
    r"\bage minim(um|al)\b.{0,20}\b([1-9]|1[0-7]) ans\b",
]
CONSENTEMENT_PARENTAL = [
    r"(consentement|autorisation|accord|signature)s? (des?|du) (parents?|pere|mere|tuteur|tutrice|representant legal)",
    r"(parents?|pere|mere|tuteur|representant legal).{0,60}(consent|autoris|sign)",
]

# --- Prospection --------------------------------------------------------------
PROSPECTION = [
    r"prospection",
    r"newsletter",
    r"lettre d'information",
    r"offres? (commerciales?|promotionnelles?|speciales?|de nos partenaires)",
    r"\bpromotions?\b",
    r"\bmarketing\b",
    r"sms (promotionnels?|publicitaires?)",
    r"publicites?",
]
# « communiquées à nos partenaires commerciaux (banques, opérateurs téléphoniques) afin qu'ils vous
# adressent leurs propres offres » : la finalité peut venir loin après le mot « partenaires ».
TIERS_PROSPECTION = [
    r"(partenaires?|tiers).{0,150}(offres|prospection|commerciales?|marketing|publicit)",
    r"\b(ceder|cedees?|vendre|vendues?|louer|louees?|transmettre|communiquer)\b.{0,50}(a nos |aux |a des )?(partenaires|tiers)",
]
DESINSCRIPTION = [r"desinscri", r"desabonn", r"\bstop\b", r"(vous )?opposer.{0,60}(prospection|newsletter|offres)", r"lien de desinscription"]

# --- Données sensibles (art. 5) -----------------------------------------------
SENSIBLES = {
    "origine régionale": r"region d'origine|departement d'origine|arrondissement d'origine|village d'origine|localite d'origine",
    "origine ethnique": r"\bethnie\b|origine ethnique|\btribu\b|groupe ethnique",
    "origine raciale": r"origine raciale|\brace\b",
    "origine linguistique": r"langue maternelle|groupe linguistique",
    "religion": r"\breligion\b|confession religieuse|appartenance religieuse|\bculte\b",
    "opinions politiques": r"opinions? politiques?|parti politique|appartenance politique",
    "appartenance syndicale": r"syndica",
    "convictions philosophiques": r"convictions? philosophiques?",
    "santé": r"etat de sante|antecedents? medicaux|dossier medical|groupe sanguin|maladies?|handicap|allergies?|vaccin",
    "biométrie": r"biometr|empreintes? digitales?|reconnaissance faciale|empreinte vocale",
    "génétique": r"genetique|\badn\b",
    "vie sexuelle": r"vie sexuelle|orientation sexuelle",
    "poursuites et sanctions pénales": r"casier judiciaire|condamnations?|poursuites judiciaires|antecedents judiciaires",
    "transactions bancaires": r"transactions? bancaires?|compte bancaire|\brib\b|releves? bancaires?|carte bancaire|numero de compte|historique (des )?transactions",
}
BANCAIRE = [SENSIBLES["transactions bancaires"]]
CHAMPS_DISCRIMINANTS = [r"classe sociale", r"\bethnie\b|origine ethnique|tribu", r"region d'origine|village d'origine", r"syndica", r"opinions? politiques?|parti politique", r"religion|confession"]
CHAMPS_SUSPECTS = {
    "numéro de pièce d'identité": r"\bcni\b|carte nationale|piece d'identite|passeport",
    "situation matrimoniale": r"situation matrimoniale|etat civil|marie|celibataire",
    "nombre d'enfants": r"nombre d'enfants",
    "revenus": r"revenus?|salaire",
    "profession des parents": r"profession (du pere|de la mere|des parents)",
    "photo": r"\bphoto",
}

# --- Durée de conservation ----------------------------------------------------
TITRE_DUREE = [r"duree de conservation", r"conservation des donnees", r"combien de temps", r"conserv(ons|ees|ees?) (pendant|durant)"]
DUREE_CHIFFREE = r"\b(\d+|un|une|deux|trois|quatre|cinq|six|dix)\s*\(?\d*\)?\s*(ans?|annees?|mois|jours|semaines)\b"
DUREE_VAGUE = [
    r"aussi longtemps que (necessaire|besoin|utile)",
    r"indefiniment",
    r"sans limite",
    r"duree (illimitee|indeterminee)",
    r"le temps necessaire",
    r"tant que (necessaire|besoin)",
]
ARCHIVAGE = [r"archiv", r"conservation prolongee", r"au-dela de (cette|la) duree"]
FINS_ARCHIVAGE_OK = [r"fins? (historiques?|statistiques?|de recherche)", r"but (historique|statistique|de recherche)"]
SORT_ECHEANCE = [r"supprim", r"anonymis", r"detrui", r"effac"]

# --- Formalités ---------------------------------------------------------------
# Un numéro d'autorisation contient au moins un chiffre (« Demande en cours » n'en est pas un).
AUTORISATION_NUMERO = [
    r"autorisation[^.:\n]{0,40}(\bn[°o.]+|numero)\s*:?\s*[a-z/._-]*\d[\w/._-]*",
    r"numero d'autorisation[^:\n]{0,40}:?\s*[a-z/._-]*\d[\w/._-]*",
]
AUTORISATION_EN_COURS = [r"(demande|autorisation).{0,40}en cours", r"en attente d'autorisation"]
GARANTIES_APPROPRIEES = [r"garanties appropriees"]
CERTIFICATION = [r"certification", r"certifie", r"\biso\s?27001\b"]
ANALYSE_RISQUE = [r"analyse (des|de) risques?", r"evaluation (des|du) risques?", r"cartographie des risques", r"evaluation d'impact", r"analyse d'impact", r"\baipd\b", r"\bdpia\b"]
ANALYSE_IMPACT = [r"evaluation d'impact", r"analyse d'impact", r"\baipd\b", r"\bdpia\b"]
SURVEILLANCE = [r"videosurveillance", r"video-surveillance", r"camera", r"geolocalis", r"surveillance"]

# --- Information des personnes ------------------------------------------------
TITRE_RESPONSABLE = [r"responsable (du|de) (traitement|fichier)", r"qui sommes-nous", r"identite du responsable", r"editeur"]
CONTACT = r"[\w.+-]+@[\w-]+\.[\w.-]+|\bb\.?p\.?\s*\d+|boite postale|adresse\s*:|telephone\s*:|tel\s*:|\+?237"
TITRE_CATEGORIES = [r"donnees (collectees|que nous collectons|traitees)", r"categories de donnees", r"quelles donnees", r"informations collectees", r"nous collectons"]
TITRE_DESTINATAIRES = [r"destinataires?", r"qui a acces", r"communiqu", r"partag"]
DESTINATAIRES_VAGUES = [r"nos partenaires(?! [a-z]+ (suivants|nommes))", r"des tiers", r"partenaires de confiance", r"certains tiers"]
REFUS_FICHIER = [r"refuser de figurer", r"ne pas figurer", r"refuser d'etre (inscrit|enregistre)", r"refuser (votre|l')inscription"]
INFO_AU_FORMULAIRE = [r"donnees personnelles", r"politique de confidentialite", r"protection des donnees", r"vos donnees", r"traitement (de vos|des) donnees", r"loi (n[°o.]*)?\s*2024/017"]

DROITS = {
    "accès": r"droit d'acces|acceder a vos donnees|obtenir (une )?copie|droit (d'|a l')acces",
    "rectification": r"rectifi",
    "effacement": r"effacement|suppression de vos donnees|supprimer vos donnees|droit a l'oubli",
    "opposition": r"opposition|vous opposer|s'opposer",
    "limitation": r"limitation",
    "portabilité": r"portabilit",
    "information en cas de prospection commerciale": r"prospection",
    "ne pas faire l'objet d'une décision individuelle automatisée, y compris le profilage": r"decision (individuelle )?automatisee|profilage",
    "information sur la décision automatisée, sa logique et ses conséquences": r"logique (sous-jacente|de la decision|du traitement)",
    "refuser la communication de ses données à un tiers": r"refuser (la )?communication|refuser que vos donnees soient (communiquees|transmises)|opposer a la communication",
    "directives post-mortem": r"post-mortem|apres (votre|son) deces|directives",
    "réclamation auprès de l'Autorité de protection des données": r"reclamation.{0,100}autorite de protection|autorite de protection des donnees.{0,100}(reclamation|plainte)|saisir l'autorite de protection",
}
AUTORITE_ETRANGERE = [r"\bcnil\b", r"commission nationale de l'informatique", r"information commissioner", r"\bcndp\b"]

# --- Exercice des droits ------------------------------------------------------
CANAL_DROITS = r"[\w.+-]+@[\w-]+\.[\w.-]+|\bb\.?p\.?\s*\d+|boite postale|formulaire en ligne|adresse postale"
JUSTIFICATIFS_EXCESSIFS = [r"copie (certifiee|legalisee)", r"acte de naissance", r"certificat de (residence|domicile)", r"photocopie (legalisee|certifiee)"]
FRAIS = [r"\bfrais\b", r"payant", r"\bfcfa\b", r"\bxaf\b", r"moyennant"]
EFFACEMENT = [r"effacement", r"supprimer vos donnees", r"suppression de vos donnees", r"droit a l'oubli"]
LIMITATION = [r"limitation"]
POST_MORTEM = [r"post-mortem", r"\bdeces\b", r"directives"]
MISE_A_JOUR = [r"mettre a jour", r"mise a jour", r"rectifi", r"corriger"]

# --- Profilage et décisions automatisées --------------------------------------
PROFILAGE = [
    r"profilage",
    r"scoring",
    r"\bscore\b",
    r"notation (de credit|automatique)",
    r"segmentation",
    r"publicite ciblee",
    r"recommandations? personnalisees?",
    r"analyse (de|du) (votre )?comportement",
    r"profil (de risque|client|comportemental)",
]
DECISION_AUTO = [
    r"decision[^.]{0,30}(prise|rendue|accordee|calculee) automatiquement",
    r"(prise|rendue|calculee|accordee|refusee) automatiquement par",
    r"automatiquement par (notre|un|le) (algorithme|systeme|logiciel)",
    r"decision automatisee",
    r"automatiquement (accorde|refuse|rejete|approuve|valide|attribue)",
    r"sans intervention humaine",
    r"algorithme.{0,60}(decide|accorde|refuse|attribue|determine)",
]
INTERVENTION_HUMAINE = [r"intervention humaine", r"reexamen", r"contester (la|cette) decision", r"recours aupres"]
CONSENTEMENT_EXPLICITE = [r"consentement (prealable,? )?(explicite|expres)"]
LOGIQUE_DECISION = [r"logique", r"criteres?", r"consequences?"]

# --- Destinataires, sous-traitants --------------------------------------------
SOUS_TRAITANT = [r"sous-traitan", r"prestataires?", r"hebergeur", r"heberge(es|s)? (par|chez)"]
CONTRAT_SOUS_TRAITANCE = [r"contrat.{0,80}(sous-traitan|prestataire|hebergeur)", r"(sous-traitan|prestataire|hebergeur).{0,80}contrat"]
GARANTIES_SOUS_TRAITANT = [r"garanties", r"certifi", r"\biso\b", r"audit"]
CONJOINT = [r"responsables? conjoints?", r"conjointement", r"co-responsab"]
CONVENTION = [r"convention"]
PUBLICATION = [r"publi(er|ons|ees?|cation) (des|de vos|les) (listes|noms|photos|resultats)", r"affich(er|age|ees?) (des|les) (listes|noms|resultats)", r"listes? (nominatives?|des admis)", r"photos?.{0,40}(site|reseaux sociaux|facebook)"]

# --- Transferts hors du Cameroun ----------------------------------------------
SERVICES_ETRANGERS = {
    "Mailchimp": r"mailchimp",
    "Google": r"google (workspace|drive|forms|analytics|cloud|sheets)|gmail|google forms",
    "Microsoft": r"microsoft 365|office 365|onedrive|outlook\.com|\bazure\b",
    "Amazon Web Services": r"\baws\b|amazon web services",
    "Meta (WhatsApp, Facebook)": r"whatsapp|facebook|instagram|meta (ads|pixel)",
    "Brevo / Sendinblue": r"\bbrevo\b|sendinblue",
    "Dropbox": r"dropbox",
    "Zoom": r"\bzoom\b",
    "HubSpot": r"hubspot",
    "Salesforce": r"salesforce",
    "OVHcloud": r"\bovh",
    "Contabo": r"contabo",
    "Hostinger": r"hostinger",
    "Cloudflare": r"cloudflare",
    "Firebase": r"firebase",
    "Stripe": r"stripe",
    "PayPal": r"paypal",
    "Twilio": r"twilio",
}
TRANSFERT_DECLARE = [r"transfert", r"hors du cameroun", r"a l'etranger", r"pays tiers", r"etat etranger", r"heberge(es|s)? (en|aux|dans l'union) (france|europe|etats-unis|irlande|allemagne|union)"]
AUTORISATION_TRANSFERT = [r"transfert.{0,120}autoris", r"autoris.{0,120}transfert"]
GARANTIES_TRANSFERT = [r"clauses contractuelles", r"niveau de protection (suffisant|adequat|equivalent)", r"regles contraignantes", r"instrument juridique", r"accord (de transfert|bilateral)"]

# --- Sécurité -----------------------------------------------------------------
SECURITE = {
    "chiffrement": r"chiffr|cryptage|\bcrypte|https|\btls\b|\bssl\b",
    "contrôle d'accès": r"controle d'acces|acces (est )?(restreint|limite|reserve)|habilitation|mot de passe|authentification",
    "journalisation": r"journalis|tracabilite|\blogs?\b|historique des acces",
    "sauvegarde": r"sauvegard|backup|redondan|copies? de securite",
    "protection du réseau": r"pare-feu|firewall|antivirus",
    "sensibilisation": r"sensibilis|formation du personnel|engagement de confidentialite|clause de confidentialite",
}
SECURITE_VAGUE = [r"prenons? (la|votre) securite.{0,40}au serieux", r"toutes les mesures (necessaires|appropriees|utiles)", r"mesures de securite (adequates|appropriees)\.?$"]
HABILITATION = [r"habilit", r"acces (est )?(restreint|limite|reserve)", r"profils? d'acces", r"personnel (habilite|autorise)", r"engagement de confidentialite", r"clause de confidentialite"]
JOURNALISATION = [SECURITE["journalisation"]]
SAUVEGARDE = [SECURITE["sauvegarde"]]
PAPIER_SEUL = [r"(uniquement|exclusivement) (sur )?(support )?papier", r"fichier papier uniquement"]
VIOLATION = [r"violation de (donnees|securite)", r"fuite de donnees", r"incident de securite", r"\bviolation\b"]
NOTIF_AUTORITE = [r"(inform|notifi|preven|signal|alert)\w*.{0,120}autorite", r"autorite.{0,60}(informee|notifiee|prevenue)"]
NOTIF_PERSONNES = [r"(inform|notifi|preven|alert)\w*.{0,120}(personnes? concernees?|utilisateurs|clients|parents|membres|vous)", r"(personnes? concernees?|clients|utilisateurs|parents) (seront|sont|sera|est) (informee?s?|prevenue?s?|notifiee?s?)"]
NOTIF_CONDITIONNELLE = [r"en cas de risque (eleve|important)", r"si (la violation|l'incident) presente un risque"]
REFERENTIEL_AUTORITE = [r"referentiel", r"rapport annuel"]

# --- Interconnexion ------------------------------------------------------------
INTERCONNEXION = [r"interconnexion", r"croisement (de|des) fichiers", r"croiser (les|nos) fichiers", r"rapprochement (de|des) fichiers", r"interoperabilite"]
MINIMISATION = [r"minimis", r"strictement necessaires?", r"limitees? au (strict )?necessaire"]

# --- Champ d'application -------------------------------------------------------
EXCLUSION = [r"usage (strictement )?(personnel|domestique)", r"non soumis a la loi", r"exclu du champ", r"fins (exclusivement )?(journalistiques|litteraires|artistiques)"]
SECTEURS = {
    "santé": r"hopital|clinique|patients?|centre de sante|centre medical",
    "justice": r"tribunal|juridiction|casier judiciaire",
    "état civil": r"etat civil|centre d'etat civil",
    "sécurité et défense": r"defense nationale|securite nationale|forces de defense|gendarmerie|renseignement",
}

# --- Registre (art. 29 al. 2) --------------------------------------------------
REGISTRE_MENTIONS = {
    "nom et coordonnées du responsable du traitement": r"responsable (du|de) traitement",
    "finalités du traitement": r"finalit",
    "catégories de personnes concernées": r"personnes concernees|categories de personnes",
    "catégories de données": r"categories de donnees|donnees (collectees|traitees)",
    "catégories de destinataires": r"destinataire",
    "documents attestant de garanties appropriées ou numéro de l'autorisation de l'Autorité": r"autorisation|garanties appropriees",
}
REGISTRE_RECOMMANDEES = {
    "base légale": r"base (legale|juridique)|fondement",
    "durée de conservation": r"duree de conservation|conservation",
    "transferts hors du Cameroun": r"transfert",
    "mesures de sécurité": r"securite|mesures techniques",
}

# --- Pertinence : les documents décrivent-ils un traitement de données personnelles ? -----------
# Thèmes propres à la protection des données. Une politique ou une fiche de registre en contient
# six ou plus ; un rapport technique, un contrat commercial ou une notice produit, aucun ou un seul.
PERTINENCE = {
    "données personnelles": r"donnees (personnelles|a caractere personnel|nominatives)|informations personnelles|vie privee|protection des donnees|politique de confidentialite|\brgpd\b|2024/017",
    "traitement": r"responsable (du|de) (traitement|fichier)|traitement (de|des) (vos |leurs )?donnees|sous-traitant",
    "finalités": r"finalit|nous utilisons vos donnees|vos donnees (sont|seront) utilisees",
    "base légale": r"base (legale|juridique)|fondement (legal|juridique)|consentement|interet legitime",
    "conservation": r"duree de conservation|conservation des donnees|conserv\w* (pendant|durant)|combien de temps",
    "droits des personnes": r"droit d'acces|droits? (d'|a l')acces|rectifi|droit a l'oubli|effacement|portabilit|vous opposer",
    "personnes concernées": r"personnes concernees|categories de personnes",
    "données collectées": r"donnees (collectees|que nous collectons|traitees)|categories de donnees|nous collectons|informations collectees|collecte (de|des) (vos )?donnees",
}
PERTINENCE_THEMES_MIN = 2  # en dessous, et sans formulaire qui collecte des données personnelles : hors champ
# Champ de formulaire qui collecte une donnée personnelle (cherché dans son libellé et son nom)
CHAMP_DONNEE_PERSONNELLE = r"\bnom\b|prenom|e-?mail|courriel|telephone|\btel\b|adresse|date de naissance|\bcni\b|piece d'identite|matricule"

# --- Type d'un document d'après son contenu (quand le nom du fichier ne dit rien) --------------
# Titre de section propre à une politique de confidentialité ou à des mentions légales.
TITRE_POLITIQUE = r"politique de (confidentialite|protection des donnees|vie privee)|confidentialite|mentions legales|donnees (personnelles|a caractere personnel)|protection des donnees|vie privee|privacy|\brgpd\b"
POLITIQUE_THEMES_SURS = 3  # titre + 3 thèmes : politique, même si la page contient aussi quelques champs
