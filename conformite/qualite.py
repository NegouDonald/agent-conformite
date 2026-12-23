"""Mesure de la qualité de l'agent sur des dossiers dont les écarts sont connus.

Indicateurs (voir la section « Évaluation » de la conception) :
- rappel des écarts critiques : écarts critiques trouvés / écarts critiques attendus ;
- rappel global et précision, sur les contrôles annotés ;
- exactitude des verdicts : verdict proposé == verdict attendu ;
- citations vérifiées : constats avec passage dont la citation a passé le garde-fou ;
- temps par dossier.

Un « écart signalé » est un verdict « ecart » ou « a_verifier_humain » :
dans les deux cas, l'agent attire l'attention de l'humain.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .db import nouvelle_session
from .llm import FournisseurLLM
from .modeles import Analyse
from .referentiel import charger_grille
from . import services

SIGNALES = ("ecart", "a_verifier_humain")


@dataclass
class ResultatDossier:
    nom: str
    score: float | None
    duree: float
    erreurs: list[str] = field(default_factory=list)  # « CTL : attendu X, obtenu Y »
    verdicts: dict[str, tuple[str, str]] = field(default_factory=dict)  # contrôle -> (attendu, obtenu)
    citations: tuple[int, int] = (0, 0)  # (vérifiées, total avec passage)


@dataclass
class Bilan:
    dossiers: list[ResultatDossier]
    rappel_critiques: float
    rappel: float
    precision: float
    exactitude: float
    citations_verifiees: float
    temps_moyen: float

    def tableau(self) -> str:
        lignes = [
            "| Indicateur | Valeur | Cible |",
            "|---|---|---|",
            f"| Rappel des écarts critiques | {self.rappel_critiques:.0%} | ≥ 95 % |",
            f"| Rappel global des écarts | {self.rappel:.0%} | suivi |",
            f"| Précision (écarts signalés confirmés) | {self.precision:.0%} | ≥ 80 % |",
            f"| Exactitude des verdicts | {self.exactitude:.0%} | suivi |",
            f"| Citations vérifiées | {self.citations_verifiees:.0%} | 100 % |",
            f"| Temps moyen par dossier | {self.temps_moyen:.2f} s | < 180 s |",
        ]
        return "\n".join(lignes)


def _ratio(a: int, b: int) -> float:
    return a / b if b else 1.0


def evaluer_dossiers(repertoire: Path, attendus: dict, fournisseur: FournisseurLLM | None = None) -> Bilan:
    grille = charger_grille()
    resultats: list[ResultatDossier] = []
    s = nouvelle_session()
    try:
        for nom, attendu in attendus.items():
            if nom.startswith("_"):
                continue
            chemin = repertoire / nom
            dossier = services.creer_dossier(s, f"[évaluation] {nom}")
            for f in sorted(chemin.iterdir()):
                if f.is_file():
                    services.ajouter_document(s, dossier, f.name, f.read_bytes())
            analyse = services.lancer_analyse(s, dossier, synchrone=True, fournisseur=fournisseur)
            s.expire_all()
            analyse = s.get(Analyse, analyse.id)
            obtenus = {c.controle_id: c for c in analyse.constats}
            r = ResultatDossier(nom, analyse.score, analyse.duree_secondes or 0.0)
            for ctl, v_attendu in attendu.items():
                v_obtenu = obtenus[ctl].verdict if ctl in obtenus else "absent"
                r.verdicts[ctl] = (v_attendu, v_obtenu)
                if v_attendu != v_obtenu:
                    r.erreurs.append(f"{ctl} : attendu {v_attendu}, obtenu {v_obtenu}")
            avec_passage = [c for c in analyse.constats if c.passage]
            r.citations = (sum(1 for c in avec_passage if c.citation_verifiee), len(avec_passage))
            resultats.append(r)
    finally:
        s.close()

    vp = fn = fp = crit_vus = crit_total = justes = total = 0
    for r in resultats:
        for ctl, (a, o) in r.verdicts.items():
            total += 1
            justes += a == o
            attendu_ecart, obtenu_ecart = a in SIGNALES, o in SIGNALES
            vp += attendu_ecart and obtenu_ecart
            fn += attendu_ecart and not obtenu_ecart
            fp += obtenu_ecart and not attendu_ecart
            if attendu_ecart and grille.controle(ctl).gravite == "critique":
                crit_total += 1
                crit_vus += obtenu_ecart
    cit_ok = sum(r.citations[0] for r in resultats)
    cit_tot = sum(r.citations[1] for r in resultats)
    return Bilan(
        dossiers=resultats,
        rappel_critiques=_ratio(crit_vus, crit_total),
        rappel=_ratio(vp, vp + fn),
        precision=_ratio(vp, vp + fp),
        exactitude=_ratio(justes, total),
        citations_verifiees=_ratio(cit_ok, cit_tot),
        temps_moyen=sum(r.duree for r in resultats) / max(1, len(resultats)),
    )


def charger_attendus(chemin: Path) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))
