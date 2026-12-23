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
