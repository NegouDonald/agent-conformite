from conformite.pseudonymisation import Pseudonymiseur


def test_remplace_et_restaure():
    p = Pseudonymiseur(utiliser_spacy=False)
    texte = "Contactez M. Jean Mbarga au +237 699 12 34 56 ou jean.mbarga@exemple.cm (CNI n° 123456789)."
    pseudo = p.appliquer(texte)
    for valeur in ("Jean Mbarga", "699 12 34 56", "jean.mbarga@exemple.cm", "123456789"):
        assert valeur not in pseudo
    assert "[PERSONNE_1]" in pseudo and "[EMAIL_1]" in pseudo and "[TEL_1]" in pseudo and "[CNI_1]" in pseudo
    assert p.restaurer(pseudo) == texte


def test_meme_valeur_meme_jeton():
    p = Pseudonymiseur(utiliser_spacy=False)
    a = p.appliquer("Écrire à dpo@exemple.cm.")
    b = p.appliquer("Copie à dpo@exemple.cm.")
    assert "[EMAIL_1]" in a and "[EMAIL_1]" in b and len(p.table) == 1
