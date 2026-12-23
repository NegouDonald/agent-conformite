"""La base juridique est complète et la grille est entièrement branchée sur le code."""

from conformite.controles.regles import REGISTRE
from conformite.controles.selection import CONDITIONS
from conformite.referentiel import REF_ARTICLE, charger_grille, charger_loi


def test_loi_complete():
    loi = charger_loi()
    assert [a.numero for a in loi.articles] == list(range(1, 76))
    assert "consentement préalable" in loi.texte("Art. 9 al. 1")
    assert loi.existe("Art. 29 al. 2")
    assert not loi.existe("Art. 29 al. 9")
    assert not loi.existe("Art. 120")


def test_grille_66_controles_uniques():
    g = charger_grille()
    ids = [c.id for c in g.controles]
    assert len(ids) == 66 and len(set(ids)) == 66


def test_chaque_controle_a_sa_regle():
    assert {c.id for c in charger_grille().controles} <= set(REGISTRE)


def test_chaque_condition_a_son_test():
    manquantes = [c.id for c in charger_grille().controles if c.condition and c.id not in CONDITIONS]
    assert manquantes == []


def test_tous_les_articles_cites_existent():
    loi = charger_loi()
    for c in charger_grille().controles:
        for ref in c.articles + c.articles_connexes + [s.split(":")[0] for s in c.sanctions]:
            for m in REF_ARTICLE.finditer(ref):
                assert loi.existe(m.group(0)), f"{c.id} cite {ref}"


def test_bonnes_pratiques_sans_article_obligatoire():
    for c in charger_grille().controles:
        if c.nature == "bonne_pratique":
            assert c.articles == [] and c.references_bonnes_pratiques, c.id
