"""Tests de la demonstration publique : lecture des API et construction du site."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "demo"))

import collecter  # noqa: E402
import construire_site  # noqa: E402


def test_lire_joueurs():
    assert collecter.lire_joueurs({"response": {"result": 1, "player_count": 42}}) == 42
    assert collecter.lire_joueurs({"response": {"result": 42}}) is None
    assert collecter.lire_joueurs({}) is None


def test_lire_prix_centimes_et_absence():
    corps = {
        "10": {
            "success": True,
            "data": {
                "price_overview": {
                    "final": 499,
                    "initial": 999,
                    "discount_percent": 50,
                    "currency": "EUR",
                }
            },
        }
    }
    assert collecter.lire_prix(corps, 10) == {
        "price_final": 4.99,
        "price_initial": 9.99,
        "discount_percent": 50,
        "currency": "EUR",
    }
    # Jeu gratuit : Steam rend data = [] sans price_overview.
    assert collecter.lire_prix({"10": {"success": True, "data": []}}, 10) is None
    assert collecter.lire_prix({"10": {"success": False}}, 10) is None


def test_ajouter_cree_entete_une_seule_fois(tmp_path, monkeypatch):
    monkeypatch.setattr(collecter, "DONNEES", tmp_path)
    instant = pd.Timestamp("2026-12-12T10:00:00Z").to_pydatetime()
    ligne = {"collected_at": "2026-12-12T10:00:00+00:00", "steam_appid": 1, "player_count": 5}
    collecter.ajouter("joueurs", [ligne], instant)
    chemin = collecter.ajouter("joueurs", [ligne], instant)
    assert chemin.name == "2026-12.csv"
    assert chemin.read_text().count("collected_at") == 1
    assert len(pd.read_csv(chemin)) == 2


def _jeu_de_donnees(racine: Path, jours: int) -> None:
    (racine / "joueurs").mkdir(parents=True)
    (racine / "prix").mkdir()
    lignes = []
    for j in range(jours):
        for h in (0, 12):
            instant = pd.Timestamp("2026-11-01T00:00:00Z") + pd.Timedelta(days=j, hours=h)
            lignes.append(
                {
                    "collected_at": instant.isoformat(),
                    "steam_appid": 2379780,
                    "player_count": 1000 + 100 * j,
                }
            )
            lignes.append(
                {"collected_at": instant.isoformat(), "steam_appid": 504230, "player_count": 500}
            )
    pd.DataFrame(lignes).to_csv(racine / "joueurs" / "2026-11.csv", index=False)
    pd.DataFrame(
        [
            {
                "collected_at": "2026-11-20T05:47:00+00:00",
                "steam_appid": 504230,
                "price_final": 4.99,
                "price_initial": 19.99,
                "discount_percent": 75,
                "currency": "EUR",
            },
            {
                "collected_at": "2026-11-20T05:47:00+00:00",
                "steam_appid": 2379780,
                "price_final": 14.99,
                "price_initial": 14.99,
                "discount_percent": 0,
                "currency": "EUR",
            },
        ]
    ).to_csv(racine / "prix" / "2026-11.csv", index=False)


def test_construire_classement_variation_promos(tmp_path, monkeypatch):
    monkeypatch.setattr(construire_site, "DONNEES", tmp_path)
    _jeu_de_donnees(tmp_path, jours=20)
    d = construire_site.construire()
    assert d["nb_jours"] == 20
    assert [c["appid"] for c in d["classement"][:2]] == [2379780, 504230]
    assert d["classement"][0]["variation"] > 0
    assert next(c for c in d["classement"] if c["appid"] == 504230)["variation"] == 0.0
    assert [p["remise"] for p in d["promos"]] == [75]
    assert d["regardes"] == []


def test_resume_pour_le_portfolio(tmp_path, monkeypatch):
    monkeypatch.setattr(construire_site, "DONNEES", tmp_path)
    _jeu_de_donnees(tmp_path, jours=20)
    r = construire_site.resume(construire_site.construire())
    # Releves a 0 h et 12 h : les 24 dernieres heures en gardent deux par jeu.
    assert r["releves_24h"] == 4
    assert [t[1] for t in r["top8"]] == [2900, 500]
    assert r["joueurs_total"] == 3400
    assert set(r) == {"maj", "nb_titres", "joueurs_total", "releves_24h", "top8"}


def test_pas_de_variation_sans_assez_d_historique(tmp_path, monkeypatch):
    monkeypatch.setattr(construire_site, "DONNEES", tmp_path)
    _jeu_de_donnees(tmp_path, jours=5)
    d = construire_site.construire()
    assert all(c["variation"] is None for c in d["classement"])


def test_historique_complete_sans_doublon(tmp_path, monkeypatch):
    monkeypatch.setattr(construire_site, "DONNEES", tmp_path)
    _jeu_de_donnees(tmp_path, jours=2)
    (tmp_path / "historique").mkdir()
    pd.DataFrame(
        [
            {
                "steam_appid": 504230,
                "day": "2026-09-01",
                "avg_player_count": 900,
                "avg_viewer_count": 50,
            },
            {
                "steam_appid": 504230,
                "day": "2026-11-01",
                "avg_player_count": 1,
                "avg_viewer_count": None,
            },
        ]
    ).to_csv(tmp_path / "historique" / "popularite_journaliere.csv", index=False)
    d = construire_site.construire()
    serie = d["series"]["504230"]
    # Calendrier complet : le trou de septembre a novembre reste visible (null).
    assert serie["jours"][0] == "2026-09-01" and serie["jours"][-1] == "2026-11-02"
    assert len(serie["jours"]) == 63
    assert serie["joueurs"][0] == 900 and serie["joueurs"][1] is None
    # Le jour present des deux cotes garde la valeur de la collecte en cours.
    assert serie["joueurs"][serie["jours"].index("2026-11-01")] == 500
    assert d["nb_jours"] == 3
