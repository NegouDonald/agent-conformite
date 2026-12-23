"""Les garde-fous corrigent ou signalent les erreurs typiques d'un modèle de langage."""

from conformite.controles.contexte import Contexte
from conformite.garde_fous import verifier
from conformite.referentiel import charger_grille, charger_loi
from conformite.schemas import ConstatPropose, ExtraitDocument
from conformite.texte import SegmentVue


def _ctx():
    return Contexte(segments=[
        SegmentVue("POL-p1-§1", "politique", "Nous conservons vos données aussi longtemps que nécessaire."),
        SegmentVue("POL-p1-§2", "politique", "Vous pouvez saisir la CNIL."),
    ])


def _constat(controle, **kw):
    base = dict(controle_id=controle, verdict="ecart", constat="test", confiance=0.9)
    base.update(kw)
    return ConstatPropose(**base)


def test_article_invente_retire():
    g, loi = charger_grille(), charger_loi()
    c = _constat("CON-01", articles_cites=["Art. 13 al. 1", "Art. 999"])
    v = verifier(c, g.controle("CON-01"), _ctx(), loi)
    assert v.constat.articles_cites == ["Art. 13 al. 1"]
    assert not next(r for r in v.garde_fous if r.nom == "article_existant").ok


def test_article_hors_controle_retire_et_base_retablie():
    g, loi = charger_grille(), charger_loi()
    c = _constat("CON-01", articles_cites=["Art. 65"])
    v = verifier(c, g.controle("CON-01"), _ctx(), loi)
    assert v.constat.articles_cites == g.controle("CON-01").articles


def test_passage_invente_envoye_a_l_humain():
    g, loi = charger_grille(), charger_loi()
    c = _constat("CON-01", extrait_document=ExtraitDocument(document="politique", passage="Nous gardons tout pour toujours", localisation="POL-p1-§1"))
    v = verifier(c, g.controle("CON-01"), _ctx(), loi)
    assert not v.citation_verifiee
    assert v.constat.verdict == "a_verifier_humain"


def test_ancre_corrigee_si_passage_ailleurs():
    g, loi = charger_grille(), charger_loi()
    c = _constat("INF-04", extrait_document=ExtraitDocument(document="politique", passage="Vous pouvez saisir la CNIL.", localisation="POL-p1-§1"))
    v = verifier(c, g.controle("INF-04"), _ctx(), loi)
    assert v.citation_verifiee and v.constat.extrait_document.localisation == "POL-p1-§2"


def test_bonne_pratique_sans_article():
    g, loi = charger_grille(), charger_loi()
    c = _constat("MIN-01", articles_cites=["Art. 18"])
    v = verifier(c, g.controle("MIN-01"), _ctx(), loi)
    assert v.constat.articles_cites == []
    assert v.constat.references_bonnes_pratiques == g.controle("MIN-01").references_bonnes_pratiques


def test_point_delicat_reserve_a_l_humain():
    g, loi = charger_grille(), charger_loi()
    v = verifier(_constat("PRF-01", articles_cites=["Art. 65"]), g.controle("PRF-01"), _ctx(), loi)
    assert v.constat.verdict == "a_verifier_humain"


# --- Erreurs observées avec le vrai modèle (claude-sonnet-5-5, dossier carte-fidelite-mboa) ------

def _ctx_politique_seule():
    return Contexte(segments=[
        SegmentVue("POL-p1-§1", "politique", "Pourquoi utilisons-nous vos données ?", genre="titre"),
        SegmentVue("POL-p1-§2", "politique", "Améliorer nos services."),
        SegmentVue("POL-p1-§3", "politique", "Nous mettons en œuvre toutes les mesures nécessaires pour protéger vos données."),
    ])


def test_ancre_recopiee_en_tete_du_passage():
    """Le modèle recopiait « [POL-p1-§2] » dans le passage : la citation, juste, était rejetée (79 %)."""
    g, loi = charger_grille(), charger_loi()
    c = _constat("FIN-01", extrait_document=ExtraitDocument(document="politique", passage="[POL-p1-§2] Améliorer nos services.", localisation=None))
    v = verifier(c, g.controle("FIN-01"), _ctx_politique_seule(), loi)
    assert v.citation_verifiee and v.constat.verdict == "ecart"
    assert v.constat.extrait_document.passage == "Améliorer nos services."
    assert v.constat.extrait_document.localisation == "POL-p1-§2"


def test_absence_non_etablie_faute_de_piece():
    """Sans registre, « aucune procédure de violation » n'est pas un écart : information manquante."""
    g, loi = charger_grille(), charger_loi()
    v = verifier(_constat("SEC-05"), g.controle("SEC-05"), _ctx_politique_seule(), loi)
    assert v.constat.verdict == "information_manquante"
    assert "registre" in v.constat.constat
    assert not next(r for r in v.garde_fous if r.nom == "piece_manquante").ok


def test_piece_manquante_ne_touche_pas_aux_ecarts_etablis():
    g, loi = charger_grille(), charger_loi()
    ctx = _ctx_politique_seule()
    # Écart fondé sur un passage : il reste un écart
    passage = ExtraitDocument(document="politique", passage="Nous mettons en œuvre toutes les mesures nécessaires pour protéger vos données.", localisation="POL-p1-§3")
    assert verifier(_constat("SEC-01", extrait_document=passage), g.controle("SEC-01"), ctx, loi).constat.verdict == "ecart"
    # REG-01 : l'absence du registre est l'écart lui-même
    assert verifier(_constat("REG-01"), g.controle("REG-01"), ctx, loi).constat.verdict == "ecart"
    # Information que seule la politique peut donner (droits) : l'absence reste un écart
    assert verifier(_constat("DRT-04"), g.controle("DRT-04"), ctx, loi).constat.verdict == "ecart"
    # Dossier complet : rien n'est ramené
    complet = Contexte(segments=ctx.segments + [SegmentVue("REG-p1-§1", "registre", "Finalité : carte de fidélité.")])
    assert verifier(_constat("SEC-05"), g.controle("SEC-05"), complet, loi).constat.verdict == "ecart"
