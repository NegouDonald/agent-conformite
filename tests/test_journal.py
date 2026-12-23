from sqlalchemy import update

from conformite import services
from conformite.journal import journaliser, verifier_chaine
from conformite.modeles import JournalEntree


def test_chaine_integre_puis_alteree(session):
    d = services.creer_dossier(session, "Journal")
    journaliser(session, d.id, "essai", {"valeur": 1})
    journaliser(session, d.id, "essai", {"valeur": 2})
    assert verifier_chaine(session, d.id)["valide"]

    # Quelqu'un modifie une entrée en base, après coup…
    deuxieme = session.query(JournalEntree).filter_by(dossier_id=d.id, type="essai").order_by(JournalEntree.id).first()
    session.execute(update(JournalEntree).where(JournalEntree.id == deuxieme.id).values(contenu={"valeur": 99}))
    session.commit()
    session.expire_all()
    resultat = verifier_chaine(session, d.id)
    assert not resultat["valide"] and resultat["premiere_alteree"] == deuxieme.id


def test_chaines_separees_par_dossier(session):
    a = services.creer_dossier(session, "A")
    b = services.creer_dossier(session, "B")
    journaliser(session, a.id, "essai", {})
    assert verifier_chaine(session, a.id)["nb_entrees"] == 2  # création + essai
    assert verifier_chaine(session, b.id)["nb_entrees"] == 1
