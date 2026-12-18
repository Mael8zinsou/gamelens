"""Construit la page publique de GameLens a partir des CSV de `data/`.

    python demo/construire_site.py            # ecrit site/index.html, site/en/index.html et site/resume.json

La page est statique : les donnees agregees y sont embarquees en JSON, les
graphiques sont dessines dans le navigateur. Aucune base, aucun serveur.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / "data"
SORTIE = RACINE / "site"
MODELE = Path(__file__).resolve().parent / "modele.html"
WATCHLIST = RACINE / "config" / "watchlist.json"


def lire_flux(flux: str) -> pd.DataFrame:
    fichiers = sorted((DONNEES / flux).glob("*.csv"))
    if not fichiers:
        return pd.DataFrame()
    df = pd.concat([pd.read_csv(f) for f in fichiers], ignore_index=True)
    df["collected_at"] = pd.to_datetime(df["collected_at"], utc=True, format="ISO8601")
    return df


def lire_historique(nom: str) -> pd.DataFrame:
    chemin = DONNEES / "historique" / f"{nom}.csv"
    return pd.read_csv(chemin) if chemin.exists() else pd.DataFrame()


def journalier(joueurs: pd.DataFrame, twitch: pd.DataFrame) -> pd.DataFrame:
    """Moyennes journalieres par jeu, historique importe complete par la collecte."""
    morceaux = []
    if not joueurs.empty:
        j = joueurs.assign(day=joueurs["collected_at"].dt.strftime("%Y-%m-%d"))
        morceaux.append(
            j.groupby(["steam_appid", "day"])["player_count"].mean().rename("avg_player_count")
        )
    vivant = pd.concat(morceaux, axis=1) if morceaux else pd.DataFrame()
    if not twitch.empty:
        t = twitch.assign(day=twitch["collected_at"].dt.strftime("%Y-%m-%d"))
        spectateurs = (
            t.groupby(["steam_appid", "day"])["viewer_count"].mean().rename("avg_viewer_count")
        )
        vivant = spectateurs.to_frame() if vivant.empty else vivant.join(spectateurs, how="outer")
    vivant = vivant.reset_index() if not vivant.empty else vivant

    historique = lire_historique("popularite_journaliere")
    if not historique.empty and not vivant.empty:
        # La collecte en cours prime sur l'historique pour un meme jour.
        cles = set(zip(vivant["steam_appid"], vivant["day"], strict=True))
        garde = [
            (a, d) not in cles
            for a, d in zip(historique["steam_appid"], historique["day"], strict=True)
        ]
        historique = historique[garde]
    tout = pd.concat([historique, vivant], ignore_index=True)
    if tout.empty:
        return tout
    for col in ("avg_player_count", "avg_viewer_count"):
        if col not in tout:
            tout[col] = pd.NA
    return tout.sort_values(["steam_appid", "day"]).reset_index(drop=True)


def fenetres(jour: pd.DataFrame) -> tuple[set[str], set[str]]:
    """Les 7 derniers jours calendaires et les 7 precedents, a partir du dernier jour."""
    fin = pd.Timestamp(jour["day"].max())
    jours = [(fin - pd.Timedelta(days=i)).strftime("%Y-%m-%d") for i in range(14)]
    return set(jours[:7]), set(jours[7:])


def variation_7j(jour: pd.DataFrame) -> dict[int, float]:
    """Moyenne des 7 derniers jours calendaires contre les 7 precedents, en pourcentage.

    Des fenetres calendaires, et non les 14 derniers jours de donnees : l'historique
    importe a des trous de plusieurs semaines, qu'il ne faut pas comparer comme
    s'ils etaient contigus.
    """
    if jour.empty:
        return {}
    recents, precedents = fenetres(jour)
    resultat = {}
    for appid, g in jour.groupby("steam_appid"):
        a = g[g["day"].isin(recents)]["avg_player_count"].dropna()
        b = g[g["day"].isin(precedents)]["avg_player_count"].dropna()
        if len(a) >= 3 and len(b) >= 3 and b.mean() >= 50:
            resultat[int(appid)] = round((a.mean() / b.mean() - 1) * 100, 1)
    return resultat


def construire() -> dict:
    noms = {
        t["steam_appid"]: t for t in json.loads(WATCHLIST.read_text(encoding="utf-8"))["titres"]
    }
    joueurs, prix, twitch = lire_flux("joueurs"), lire_flux("prix"), lire_flux("twitch")
    jour = journalier(joueurs, twitch)
    variations = variation_7j(jour)

    # Dernier releve de joueurs, a defaut la derniere moyenne journaliere.
    if not joueurs.empty:
        dernier_instant = joueurs["collected_at"].max()
        actuel = joueurs[joueurs["collected_at"] == dernier_instant].set_index("steam_appid")[
            "player_count"
        ]
        maj = dernier_instant.isoformat()
    elif not jour.empty:
        dernier_jour = jour["day"].max()
        actuel = jour[jour["day"] == dernier_jour].set_index("steam_appid")["avg_player_count"]
        maj = dernier_jour
    else:
        actuel, maj = pd.Series(dtype=float), None

    classement = [
        {
            "appid": int(a),
            "nom": noms.get(int(a), {}).get("unified_name", str(a)),
            "joueurs": int(v),
            "variation": variations.get(int(a)),
        }
        for a, v in actuel.sort_values(ascending=False).items()
        if pd.notna(v)
    ]

    promos = []
    if not prix.empty:
        derniers = prix.sort_values("collected_at").groupby("steam_appid").tail(1)
        for _, r in derniers[derniers["discount_percent"] > 0].iterrows():
            promos.append(
                {
                    "nom": noms.get(int(r["steam_appid"]), {}).get(
                        "unified_name", str(r["steam_appid"])
                    ),
                    "prix": float(r["price_final"]),
                    "initial": float(r["price_initial"]),
                    "remise": int(r["discount_percent"]),
                }
            )
        promos.sort(key=lambda p: -p["remise"])

    # Les plus regardes par rapport a leurs joueurs, sur les 7 derniers jours.
    regardes = []
    if not jour.empty and jour["avg_viewer_count"].notna().any():
        recents = sorted(jour["day"].unique())[-7:]
        r = (
            jour[jour["day"].isin(recents)]
            .groupby("steam_appid")[["avg_player_count", "avg_viewer_count"]]
            .mean()
        )
        r = r[(r["avg_player_count"] >= 100) & r["avg_viewer_count"].notna()]
        r["ratio"] = r["avg_viewer_count"] / r["avg_player_count"]
        for a, ligne in r.sort_values("ratio", ascending=False).head(10).iterrows():
            regardes.append(
                {
                    "nom": noms.get(int(a), {}).get("unified_name", str(a)),
                    "ratio": round(float(ligne["ratio"]), 2),
                    "spectateurs": int(ligne["avg_viewer_count"]),
                    "joueurs": int(ligne["avg_player_count"]),
                }
            )

    # Series sur le calendrier complet, jours sans releve a null : un trou de
    # collecte reste visible au lieu d'etre comprime par l'axe.
    series = {}
    if not jour.empty:
        calendrier = pd.date_range(jour["day"].min(), jour["day"].max(), freq="D").strftime(
            "%Y-%m-%d"
        )
        for appid, g in jour.groupby("steam_appid"):
            g = g.set_index("day").reindex(calendrier)
            series[str(int(appid))] = {
                "jours": list(calendrier),
                "joueurs": [None if pd.isna(v) else round(float(v)) for v in g["avg_player_count"]],
                "spectateurs": [
                    None if pd.isna(v) else round(float(v)) for v in g["avg_viewer_count"]
                ],
            }

    return {
        "maj": maj,
        "construit_le": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "nb_titres": len(noms),
        "nb_jours": int(jour["day"].nunique()) if not jour.empty else 0,
        "nb_releves": int(len(joueurs) + len(prix) + len(twitch)),
        "joueurs_total": int(sum(c["joueurs"] for c in classement)),
        "classement": classement,
        "promos": promos,
        "regardes": regardes,
        "series": series,
        "noms": {str(a): t["unified_name"] for a, t in noms.items()},
    }


def resume(donnees: dict) -> dict:
    """Petit resume lu en direct par le portfolio (mael8zinsou.github.io)."""
    joueurs = lire_flux("joueurs")
    releves_24h = 0
    if not joueurs.empty:
        fin = joueurs["collected_at"].max()
        releves_24h = int((joueurs["collected_at"] > fin - pd.Timedelta(hours=24)).sum())
    return {
        "maj": donnees["maj"],
        "nb_titres": donnees["nb_titres"],
        "joueurs_total": donnees["joueurs_total"],
        "releves_24h": releves_24h,
        "top8": [[c["nom"], c["joueurs"]] for c in donnees["classement"][:8]],
    }


def main() -> int:
    donnees = construire()
    SORTIE.mkdir(exist_ok=True)
    (SORTIE / "resume.json").write_text(
        json.dumps(resume(donnees), ensure_ascii=False), encoding="utf-8"
    )
    modele = MODELE.read_text(encoding="utf-8")
    donnees_json = json.dumps(donnees, ensure_ascii=False).replace("</", "<\\/")
    # Une page par langue, meme modele : site/index.html (FR) et site/en/index.html.
    for langue, dossier in (("fr", SORTIE), ("en", SORTIE / "en")):
        dossier.mkdir(exist_ok=True)
        page = modele.replace("__LANG__", langue).replace("__DONNEES__", donnees_json)
        (dossier / "index.html").write_text(page, encoding="utf-8")
    print(
        f"site/index.html : {len(donnees['classement'])} jeux classes, "
        f"{donnees['nb_jours']} jours, {len(donnees['promos'])} promos"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
