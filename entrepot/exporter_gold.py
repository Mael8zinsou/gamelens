"""Export de sauvegarde de l'entrepot Snowflake, avant expiration du compte d'essai.

Le compte Snowflake de demonstration est un essai a duree limitee, et la collecte
est arretee depuis septembre 2026 : l'historique d'aout et septembre n'existe plus
qu'ici et dans le volume PostgreSQL local. Ce script le met a l'abri en fichiers.

Ce qu'il exporte :
  * toutes les tables et vues de tous les schemas de la base Snowflake
    (hors INFORMATION_SCHEMA), pas seulement les quatre tables connues, pour ne
    rien oublier de ce qui aurait ete cree a la main ;
  * avec --avec-postgres, les schemas bronze, speed, mart et supervision de la
    base PostgreSQL locale, si elle repond.

Chaque objet part en Parquet (types conserves, relu par pandas ou DuckDB) et en
CSV (lisible partout), dans exports/<horodatage>/. Un manifeste.json donne le
nombre de lignes de chaque fichier, a comparer avec la source.

Usage, depuis la racine du depot :
    docker compose --profile outillage run --rm snowflake-cli `
      python entrepot/exporter_gold.py --avec-postgres
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
SCHEMAS_POSTGRES = ("bronze", "speed", "mart", "supervision")


def ecrire(df, dossier: Path, nom: str, manifeste: dict, source: str) -> None:
    df.to_parquet(dossier / f"{nom}.parquet", index=False)
    df.to_csv(dossier / f"{nom}.csv", index=False)
    manifeste[f"{source}/{nom}"] = {"lignes": len(df), "colonnes": list(map(str, df.columns))}
    print(f"  {source:<10} {nom:<45} {len(df):>10} lignes")


def exporter_snowflake(dossier: Path, manifeste: dict) -> None:
    import pandas as pd
    from connexion_snowflake import connexion

    cible = dossier / "snowflake"
    cible.mkdir(parents=True, exist_ok=True)
    cnx = connexion()
    try:
        cur = cnx.cursor()
        base = cnx.database
        cur.execute(
            f"""SELECT table_schema, table_name, table_type
                FROM {base}.information_schema.tables
                WHERE table_schema <> 'INFORMATION_SCHEMA'
                ORDER BY table_schema, table_name"""
        )
        objets = cur.fetchall()
        if not objets:
            print("Aucune table trouvee dans Snowflake.", file=sys.stderr)
        for schema, table, type_objet in objets:
            cur.execute(f'SELECT * FROM {base}."{schema}"."{table}"')
            colonnes = [c[0].lower() for c in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=colonnes)
            suffixe = "_vue" if type_objet == "VIEW" else ""
            ecrire(df, cible, f"{schema.lower()}.{table.lower()}{suffixe}", manifeste, "snowflake")
    finally:
        cnx.close()


def exporter_postgres(dossier: Path, manifeste: dict) -> None:
    import pandas as pd
    import psycopg2

    try:
        cnx = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            port=int(os.getenv("POSTGRES_PORT", "5433")),
            dbname=os.getenv("POSTGRES_DB", "gamelens"),
            user=os.getenv("POSTGRES_USER", "gamelens_app"),
            password=os.getenv("POSTGRES_PASSWORD", ""),
            connect_timeout=10,
        )
    except psycopg2.OperationalError as exc:
        print(f"PostgreSQL injoignable, export local ignore : {exc}", file=sys.stderr)
        return

    cible = dossier / "postgres"
    cible.mkdir(parents=True, exist_ok=True)
    try:
        cur = cnx.cursor()
        cur.execute(
            """SELECT table_schema, table_name FROM information_schema.tables
               WHERE table_schema = ANY(%s) AND table_type = 'BASE TABLE'
               ORDER BY 1, 2""",
            (list(SCHEMAS_POSTGRES),),
        )
        for schema, table in cur.fetchall():
            cur.execute(f'SELECT * FROM "{schema}"."{table}"')
            colonnes = [c[0] for c in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=colonnes)
            ecrire(df, cible, f"{schema}.{table}", manifeste, "postgres")
    finally:
        cnx.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--avec-postgres", action="store_true", help="exporter aussi la base PostgreSQL locale"
    )
    parser.add_argument("--sans-snowflake", action="store_true", help="ne pas interroger Snowflake")
    args = parser.parse_args()

    horodatage = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dossier = RACINE / "exports" / horodatage
    dossier.mkdir(parents=True, exist_ok=True)
    manifeste: dict = {"export_utc": horodatage}

    print(f"Export vers {dossier}")
    if not args.sans_snowflake:
        exporter_snowflake(dossier, manifeste)
    if args.avec_postgres:
        exporter_postgres(dossier, manifeste)

    (dossier / "manifeste.json").write_text(json.dumps(manifeste, indent=2, ensure_ascii=False))
    print(
        f"Termine : {len(manifeste) - 1} objets exportes, manifeste dans {dossier / 'manifeste.json'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
