# Compte rendu des tests de charge — API de suivi des livraisons « Colis Express » (fictif)

Version 2.3 de l'API, environnement de préproduction, campagne du 9 décembre 2026.

## Résumé

Sur 9 points d'accès testés, 7 tiennent la charge cible de 200 requêtes par seconde. Deux points d'accès se dégradent au-delà de 120 requêtes par seconde : le calcul d'itinéraire et l'export des tournées.

## Résultats par point d'accès

| Point d'accès | Méthode | Charge tenue | Latence médiane | Erreurs |
|---|---|---|---|---|
| /v2/tournees | GET | 200 req/s | 48 ms | 0 % |
| /v2/tournees/{id}/etapes | GET | 200 req/s | 61 ms | 0 % |
| /v2/itineraires | POST | 120 req/s | 410 ms | 3,2 % (503) |
| /v2/exports/tournees | GET | 90 req/s | 1,9 s | 7,5 % (500) |
| /v2/statut | GET | 200 req/s | 12 ms | 0 % |

## Analyse

Le calcul d'itinéraire sature le pool de connexions vers le moteur de cartographie : le traitement des données de tuiles n'est pas mis en cache entre deux requêtes voisines. L'export des tournées construit le fichier en mémoire, ce qui provoque des pauses du ramasse-miettes au-delà de 80 requêtes par seconde.

## Recommandations

1. Mettre en cache les tuiles déjà calculées pendant 10 minutes.
2. Produire l'export en flux plutôt qu'en mémoire.
3. Porter le pool de connexions de 20 à 50.
4. Rejouer la campagne après correction, avec une montée en charge par paliers de 20 requêtes par seconde.

## Conditions de test

Outil de charge k6, trois injecteurs, durée de 15 minutes par palier. La réunion de restitution a eu lieu sur Zoom le 10 décembre 2026 avec l'équipe d'exploitation.
