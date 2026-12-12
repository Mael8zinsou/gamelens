"""Collecte legere de GameLens, executee par GitHub Actions.

Version de demonstration de la chaine d'ingestion : memes sources, memes regles
de lecture que `ingestion/`, mais sans Kafka ni PostgreSQL. Chaque releve est
ajoute a un CSV mensuel versionne dans `data/`, ce qui rend la collecte gratuite,
publique et rejouable.

    python demo/collecter.py                  # joueurs Steam (+ Twitch si cles)
    python demo/collecter.py --prix           # ajoute les prix Steam

Twitch est facultatif : sans TWITCH_CLIENT_ID et TWITCH_CLIENT_SECRET, la
collecte d'audience est ignoree sans erreur.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / "data"
WATCHLIST = RACINE / "config" / "watchlist.json"
CACHE_TWITCH = DONNEES / "twitch_ids.json"

URL_JOUEURS = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
URL_PRIX = "https://store.steampowered.com/api/appdetails"
URL_JETON = "https://id.twitch.tv/oauth2/token"
URL_JEUX_TWITCH = "https://api.twitch.tv/helix/games"
URL_STREAMS = "https://api.twitch.tv/helix/streams"
TIMEOUT = 20
PAUSE_PRIX = 1.6
# Titres dont le nom Twitch differe du nom Steam.
ALIAS_TWITCH = {
    418240: "Shadow Tactics: Blades of the Shogun",
    2114740: "Blasphemous II",
}  # appdetails limite a environ 200 appels par 5 minutes

COLONNES = {
    "joueurs": ["collected_at", "steam_appid", "player_count"],
    "prix": [
        "collected_at",
        "steam_appid",
        "price_final",
        "price_initial",
        "discount_percent",
        "currency",
    ],
    "twitch": ["collected_at", "steam_appid", "viewer_count", "stream_count"],
}


def titres() -> list[dict]:
    return json.loads(WATCHLIST.read_text(encoding="utf-8"))["titres"]


def lire_joueurs(corps: dict) -> int | None:
    contenu = corps.get("response", {})
    if contenu.get("result") != 1 or "player_count" not in contenu:
        return None
    return int(contenu["player_count"])


def lire_prix(corps: dict, appid: int) -> dict | None:
    bloc = corps.get(str(appid), {})
    if not bloc.get("success"):
        return None
    apercu = (bloc.get("data") or {}).get("price_overview")
    if not apercu:
        return None
    return {
        "price_final": apercu["final"] / 100,
        "price_initial": apercu.get("initial", apercu["final"]) / 100,
        "discount_percent": apercu.get("discount_percent", 0),
        "currency": apercu.get("currency", "EUR"),
    }


def ajouter(flux: str, lignes: list[dict], instant: datetime) -> Path:
    """Ajoute les lignes au CSV du mois, en creant l'en-tete si besoin."""
    dossier = DONNEES / flux
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{instant:%Y-%m}.csv"
    nouveau = not chemin.exists()
    with chemin.open("a", newline="", encoding="utf-8") as f:
        ecrivain = csv.DictWriter(f, fieldnames=COLONNES[flux])
        if nouveau:
            ecrivain.writeheader()
        ecrivain.writerows(lignes)
    return chemin


def collecter_joueurs(session: requests.Session, liste: list[dict], instant: str) -> list[dict]:
    lignes = []
    for titre in liste:
        appid = titre["steam_appid"]
        try:
            reponse = session.get(URL_JOUEURS, params={"appid": appid}, timeout=TIMEOUT)
            reponse.raise_for_status()
            joueurs = lire_joueurs(reponse.json())
        except (requests.RequestException, ValueError) as exc:
            print(f"joueurs appid={appid} ignore : {type(exc).__name__}", file=sys.stderr)
            continue
        if joueurs is not None:
            lignes.append({"collected_at": instant, "steam_appid": appid, "player_count": joueurs})
    return lignes


def collecter_prix(session: requests.Session, liste: list[dict], instant: str) -> list[dict]:
    lignes = []
    for titre in liste:
        appid = titre["steam_appid"]
        try:
            reponse = session.get(
                URL_PRIX,
                params={"appids": appid, "cc": "fr", "l": "fr", "filters": "price_overview"},
                timeout=TIMEOUT,
            )
            reponse.raise_for_status()
            tarif = lire_prix(reponse.json(), appid)
        except (requests.RequestException, ValueError) as exc:
            print(f"prix appid={appid} ignore : {type(exc).__name__}", file=sys.stderr)
            tarif = None
        if tarif:
            lignes.append({"collected_at": instant, "steam_appid": appid, **tarif})
        time.sleep(PAUSE_PRIX)
    return lignes


def collecter_twitch(session: requests.Session, liste: list[dict], instant: str) -> list[dict]:
    identifiant = os.getenv("TWITCH_CLIENT_ID")
    secret = os.getenv("TWITCH_CLIENT_SECRET")
    if not identifiant or not secret:
        print("Twitch ignore : TWITCH_CLIENT_ID ou TWITCH_CLIENT_SECRET absent")
        return []

    jeton = session.post(
        URL_JETON,
        params={
            "client_id": identifiant,
            "client_secret": secret,
            "grant_type": "client_credentials",
        },
        timeout=TIMEOUT,
    )
    jeton.raise_for_status()
    entetes = {"Client-Id": identifiant, "Authorization": f"Bearer {jeton.json()['access_token']}"}

    # Resolution nom Steam -> identifiant Twitch, mise en cache dans data/.
    cache = json.loads(CACHE_TWITCH.read_text()) if CACHE_TWITCH.exists() else {}
    # Les titres non resolus (None) sont retentes : un alias peut avoir ete ajoute.
    manquants = [t for t in liste if not cache.get(str(t["steam_appid"]))]
    for i in range(0, len(manquants), 100):
        paquet = manquants[i : i + 100]
        reponse = session.get(
            URL_JEUX_TWITCH,
            params=[
                ("name", ALIAS_TWITCH.get(t["steam_appid"], t["unified_name"])) for t in paquet
            ],
            headers=entetes,
            timeout=TIMEOUT,
        )
        reponse.raise_for_status()
        par_nom = {j["name"].casefold(): j["id"] for j in reponse.json().get("data", [])}
        for t in paquet:
            nom = ALIAS_TWITCH.get(t["steam_appid"], t["unified_name"])
            cache[str(t["steam_appid"])] = par_nom.get(nom.casefold())
    CACHE_TWITCH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_TWITCH.write_text(json.dumps(cache, indent=1, sort_keys=True))

    lignes = []
    for titre in liste:
        appid = titre["steam_appid"]
        game_id = cache.get(str(appid))
        if not game_id:
            continue
        try:
            reponse = session.get(
                URL_STREAMS,
                params={"game_id": game_id, "first": 100, "type": "live"},
                headers=entetes,
                timeout=TIMEOUT,
            )
            reponse.raise_for_status()
            flux = reponse.json().get("data") or []
        except (requests.RequestException, ValueError) as exc:
            print(f"twitch appid={appid} ignore : {type(exc).__name__}", file=sys.stderr)
            continue
        lignes.append(
            {
                "collected_at": instant,
                "steam_appid": appid,
                "viewer_count": sum(int(d.get("viewer_count", 0)) for d in flux),
                "stream_count": len(flux),
            }
        )
    return lignes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collecte legere GameLens")
    parser.add_argument("--prix", action="store_true", help="collecter aussi les prix Steam")
    args = parser.parse_args(argv)

    maintenant = datetime.now(UTC).replace(microsecond=0)
    instant = maintenant.isoformat()
    liste = titres()
    session = requests.Session()
    session.headers["User-Agent"] = "GameLens-demo/1.0 (+https://github.com/Mael8zinsou/gamelens)"

    joueurs = collecter_joueurs(session, liste, instant)
    if joueurs:
        ajouter("joueurs", joueurs, maintenant)
    print(f"joueurs : {len(joueurs)}/{len(liste)} titres")

    try:
        audience = collecter_twitch(session, liste, instant)
    except requests.RequestException as exc:
        print(f"Twitch indisponible : {type(exc).__name__}", file=sys.stderr)
        audience = []
    if audience:
        ajouter("twitch", audience, maintenant)
    print(f"twitch : {len(audience)} titres")

    if args.prix:
        prix = collecter_prix(session, liste, instant)
        if prix:
            ajouter("prix", prix, maintenant)
        print(f"prix : {len(prix)}/{len(liste)} titres")

    # Moins de la moitie des titres lus : la collecte est consideree en echec,
    # pour que l'echec se voie dans l'onglet Actions au lieu de passer inapercu.
    return 0 if len(joueurs) >= len(liste) // 2 else 1


if __name__ == "__main__":
    sys.exit(main())
