# GameLens

**Qui joue, qui regarde, à quel prix : une plateforme de données temps réel sur 150 jeux indépendants, de Steam et Twitch jusqu'à un entrepôt Snowflake.**

![CI](https://github.com/Mael8zinsou/gamelens/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/Python-3.12-blue)
![Kafka](https://img.shields.io/badge/Kafka-KRaft-black)
![Airflow](https://img.shields.io/badge/Airflow-3.1-017CEE)
![Snowflake](https://img.shields.io/badge/Snowflake-Snowpark-29B5E8)
![dbt](https://img.shields.io/badge/dbt-1.8-FF694B)

> **Démo en ligne : [mael8zinsou.github.io/gamelens](https://mael8zinsou.github.io/gamelens/)**, mise à jour toutes les heures.

## En 30 secondes

Un éditeur de jeux indépendant se pose chaque matin les mêmes questions : combien de joueurs sur nos jeux et sur ceux des concurrents, qui a lancé une promo cette nuit, de quoi parle-t-on sur Twitch ? Les réponses existent, mais éparpillées entre plusieurs API, et les outils qui les regroupent coûtent cher.

GameLens va chercher ces données en continu, les archive, les nettoie et les sert dans un entrepôt prêt pour l'analyse. Steam dit **qui joue**, Twitch dit **qui regarde**, et le croisement des deux ne se déduit d'aucune des deux sources seule.

![Architecture](docs/annexes/visuel_architecture.png)

## Ce que le projet démontre

| | |
|---|---|
| **Ingestion temps réel** | Deux producers (Steam, Twitch) vers Apache Kafka, un consumer idempotent vers PostgreSQL, toutes les 15 minutes |
| **Orchestration** | 5 DAG Airflow 3 : ingestion, promotion PostgreSQL, promotion Snowflake, supervision, battement de cœur |
| **Entrepôt** | Modèle en étoile sur Snowflake, alimenté par Snowpark (MERGE de tout l'historique) |
| **Qualité des données** | 29 contrats dbt et 8 contrôles applicatifs, tous deux testés en négatif sur des données fautives |
| **CI/CD** | GitHub Actions en 6 étages, dont une base Snowflake créée puis détruite à chaque run |
| **Supervision** | 5 indicateurs SQL, 6 règles d'alerte, Grafana provisionné comme code, alertes Telegram reçues en 2 secondes |
| **Exploitation** | 70 recettes validées, 9 incidents réels documentés et résolus |

![Supervision Grafana](docs/captures/grafana.png)

## Quelques décisions dont je suis fier

* **Deux topics Kafka plutôt qu'un.** Steam et Twitch n'ont ni la même cadence de panne ni la même destination : rejouer l'une ne doit pas rejouer l'autre.
* **L'intégrité vérifiée hors du moteur.** Snowflake déclare les clés primaires et étrangères mais ne les applique pas. Je l'ai prouvé par un script, puis j'ai reporté l'intégrité sur dbt et sur des contrôles Python rejoués à chaque push.
* **Une archive brute qui garde tout.** Chaque appel d'API est conservé tel quel, abouti ou non, sans jamais être modifié. C'est ce qui permet de rejouer l'historique après un bug.
* **Le coût mesuré, pas estimé.** Environ 8 crédits Snowflake par an pour la promotion quotidienne, relevés sur la facturation réelle. La vraie menace pour la démo était l'expiration du compte d'essai, pas le budget.
* **Une supervision qui se surveille.** Un DAG témoin, à 8 h et 20 h, signale si la supervision elle-même s'arrête.

## Ce que j'ai appris

* Airflow 3 n'est pas Airflow 2 : partir de la documentation de la version exacte plutôt que d'un tutoriel.
* Un incident bien documenté vaut mieux qu'un pipeline qui ne casse jamais en démo. Le plus instructif (un port PostgreSQL publié sans effet sous Windows) est raconté dans [le journal d'incidents](docs/journal_incidents.md).
* Une alerte restée ouverte 6 jours sans que personne ne soit prévenu m'a appris qu'une supervision sans canal de notification ne supervise rien.

## Lancer le projet

Prérequis : Docker Desktop et Python 3.12.

```bash
docker compose up -d                  # PostgreSQL, Kafka, Airflow, Grafana
cp .env.example .env
python -m pip install -r requirements.txt

python ingestion/create_topics.py
python ingestion/seed_game_mapping.py # les 150 titres suivis
python ingestion/steam_producer.py --once
python ingestion/kafka_to_postgres.py --timeout 30 --depuis-le-debut
```

Airflow sur http://localhost:8080, Grafana sur http://localhost:3000. La collecte Twitch et la partie Snowflake sont facultatives : le reste de la chaîne fonctionne sans elles. Le guide complet, avec les pièges d'environnement, est dans la [documentation technique](docs/documentation_technique.md).

## Pour aller plus loin

* [Le projet expliqué simplement](docs/vulgarisation/explique-simplement.md), sans prérequis technique
* [Documentation technique](docs/documentation_technique.md) : 13 décisions d'architecture datées
* [Journal d'incidents](docs/journal_incidents.md) et [cahier de recettes](docs/cahier_recettes.md)
* [Dossier de certification](docs/certification/README_certification.md) : ce projet est aussi la réalisation du Bloc 4 de mon Mastère Data & IA (RNCP39586)

## Auteur

**Maël Mike Zinsou**, Data Engineer. [LinkedIn](#) · [Portfolio](#)
