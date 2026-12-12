# Historique importé

Relevés de la plateforme complète (PostgreSQL, couche Silver speed), exportés le
12/12/2026 par `entrepot/exporter_gold.py` et agrégés à la journée.

* `popularite_journaliere.csv` : moyenne et maximum des joueurs Steam et des
  spectateurs Twitch, par jeu et par jour. Twitch n'est collecté que depuis le
  08/09/2026.
* `prix_journaliers.csv` : dernier prix relevé par jeu et par jour.

Période couverte : du 19/08 au 11/09/2026, avec des jours manquants. Les premiers
jours ne portent que sur une partie du panel (15 titres avant son extension à 150).
La collecte horaire de la démo reprend le 12/12/2026.
