.PHONY: installer serveur tests evaluer exemples lot

installer:
	pip install -r requirements.txt

serveur:
	python -m conformite serveur --recharger

tests:
	python -m pytest

evaluer:
	python -m conformite evaluer

exemples:
	python scripts/generer_exemples.py

lot:
	python -m conformite lot exemples/dossiers -o lot.zip
