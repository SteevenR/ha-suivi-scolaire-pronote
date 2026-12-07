"""Accès Pronote (synchrone, à lancer dans l'exécuteur). Basé sur pronotepy."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import uuid as uuidlib

import pronotepy
from pronotepy import ent as ents

from .const import JOURS_APRES, JOURS_AVANT



def liste_ents() -> list[str]:
    """Tous les ENT gérés par pronotepy (collèges, lycées, académies…)."""
    noms = [n for n in dir(ents) if not n.startswith("_") and callable(getattr(ents, n))]
    return ["aucun"] + sorted(n for n in noms if n not in ("ENTFunction",))


class ErreurConnexion(Exception):
    """PRONOTE refuse la connexion : jeton expiré, mot de passe ou code faux, ENT…"""


class CodeRequis(ErreurConnexion):
    """Le compte a la double authentification : un code de sécurité est demandé."""


ERREURS_AUTH = (
    pronotepy.CryptoError, pronotepy.ENTLoginError, pronotepy.MFAError,
    pronotepy.QRCodeDecryptError,
)


class Resultat:
    """Ce qu'un relevé renvoie, y compris en cas d'échec après connexion."""

    def __init__(self) -> None:
        self.creds: dict | None = None
        self.nom: str | None = None
        self.enfants: list[str] = []
        self.cours: list[dict] | None = None
        self.extras: dict = {}
        self.erreur: Exception | None = None
        self.erreur_auth = False


def _classe(url: str):
    return pronotepy.ParentClient if "parent" in url else pronotepy.Client


def _verifie(fabrique):
    """Lance une connexion et traduit les refus de PRONOTE en ErreurConnexion.

    pronotepy ne lève pas toujours d'erreur quand PRONOTE refuse : le client
    reste « non connecté » (ou plante plus loin sur KeyError 'dataSec' pour un
    compte parent). On le détecte ici pour pouvoir demander une reconnexion.
    """
    try:
        client = fabrique()
    except pronotepy.MFAError as err:
        raise CodeRequis(str(err)) from err
    except ERREURS_AUTH as err:
        raise ErreurConnexion(f"{type(err).__name__}: {err}") from err
    except KeyError as err:
        if err.args and err.args[0] == "dataSec":
            raise ErreurConnexion("connexion refusée par PRONOTE") from err
        raise
    if getattr(client, "logged_in", True) is False:
        raise ErreurConnexion("connexion refusée par PRONOTE")
    return client


def connexion_qr(qr_texte: str, pin: str, account_pin: str | None) -> tuple:
    qr = json.loads(qr_texte)
    cls = _classe(qr["url"])
    uid = uuidlib.uuid4().hex
    client = _verifie(lambda: cls.qrcode_login(
        qr, pin, uid, account_pin=account_pin or None, device_name="Home Assistant"
    ))
    return client, uid


def _login(data: dict):
    if data["mode"] == "jeton":
        c = data["creds"]
        cls = _classe(c["pronote_url"])
        return _verifie(lambda: cls.token_login(
            c["pronote_url"], c["username"], c["password"], c["uuid"],
            account_pin=data.get("account_pin") or None,
            client_identifier=c.get("client_identifier"),
            device_name="Home Assistant",
        ))
    nom_ent = data.get("ent")
    ent = getattr(ents, nom_ent) if nom_ent and nom_ent != "aucun" else None
    cls = pronotepy.ParentClient if data.get("parent") else pronotepy.Client
    return _verifie(lambda: cls(
        data["url"], username=data["username"], password=data["password"], ent=ent,
        account_pin=data.get("account_pin") or None,
        client_identifier=data.get("client_identifier"),
        device_name="Home Assistant",
    ))


def nom_et_etablissement(client) -> tuple[str, str]:
    """Nom de l'élève suivi et son établissement (vide si inconnu)."""
    info = client._selected_child if isinstance(client, pronotepy.ParentClient) else client.info
    try:
        etab = info.establishment or ""
    except Exception:  # noqa: BLE001
        etab = ""
    return info.name, etab


def _lecons(client, debut: date, fin: date) -> tuple[list, list]:
    """Comme client.lessons(), mais une semaine sans emploi du temps publié
    (vacances, semaine pas encore publiée…) ne fait pas tout échouer."""
    from pronotepy import dataClasses

    user = client.parametres_utilisateur["dataSec"]["data"]["ressource"]
    data = {
        "ressource": user, "avecAbsencesEleve": False, "avecConseilDeClasse": True,
        "estEDTPermanence": False, "avecAbsencesRessource": True,
        "avecDisponibilites": True, "avecInfosPrefsGrille": True, "Ressource": user,
    }
    d0 = datetime.combine(debut, datetime.min.time())
    d1 = datetime.combine(fin, datetime.max.time())
    lecons, diag = [], []
    for semaine in range(client.get_week(d0), client.get_week(d1) + 1):
        data["NumeroSemaine"] = data["numeroSemaine"] = semaine
        try:
            rep = client.post("PageEmploiDuTemps", 16, data)
            d = rep["dataSec"]["data"]
        except Exception as err:  # noqa: BLE001
            diag.append(f"semaine {semaine}: {type(err).__name__} {str(err)[:120]}")
            continue
        liste = d.get("ListeCours")
        if liste is None:
            diag.append(f"semaine {semaine}: pas de ListeCours (clés {sorted(d)[:12]})")
            continue
        for brut in liste:
            try:
                lecons.append(dataClasses.Lesson(client, brut))
            except Exception as err:  # noqa: BLE001
                diag.append(f"cours illisible: {type(err).__name__} {str(err)[:80]}")
    return [l for l in lecons if d0 <= l.start <= d1], diag


def _cours(client) -> tuple[list[dict], list]:
    debut = date.today() - timedelta(days=JOURS_AVANT)
    fin = date.today() + timedelta(days=JOURS_APRES)
    lecons, diag = _lecons(client, debut, fin)
    out = []
    for l in lecons:
        out.append({
            "id": l.id,
            "debut": l.start.isoformat(),
            "fin": l.end.isoformat(),
            "matiere": (l.subject.name if l.subject else None) or "Cours",
            "prof": ", ".join(l.teacher_names or []) or l.teacher_name,
            "salle": ", ".join(l.classrooms or []) or l.classroom,
            "annule": bool(l.canceled),
            "statut": l.status,
            "devoir_surveille": bool(getattr(l, "test", False)),
            "sortie": bool(l.outing),
            "num": l.num,
        })
    if not out and diag:
        raise RuntimeError("Emploi du temps illisible : " + " ; ".join(diag[:4]))
    return sorted(out, key=lambda c: (c["debut"], c["num"])), diag


def releve(data: dict) -> Resultat:
    """Se connecte, mémorise le nouveau jeton, récupère les cours."""
    r = Resultat()
    try:
        try:
            client = _login(data)
        except ErreurConnexion:
            r.erreur_auth = True
            raise
        if data["mode"] == "jeton":
            r.creds = client.export_credentials()
        if isinstance(client, pronotepy.ParentClient):
            r.enfants = [e.name for e in client.children]
            if data.get("enfant"):
                if data["enfant"] not in r.enfants:
                    raise pronotepy.ChildNotFound(
                        f"enfant « {data['enfant']} » absent de ce compte "
                        f"(enfants vus : {', '.join(r.enfants) or 'aucun'})"
                    )
                client.set_child(data["enfant"])
            r.nom = client._selected_child.name
        else:
            r.nom = client.info.name
        r.cours, diag = _cours(client)
        r.extras = _extras(client)
        r.extras["diagnostic"] = diag
    except Exception as err:  # noqa: BLE001
        r.erreur = err
    return r


def _num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _sur(fn, defaut):
    """Une rubrique en échec (non publiée par le lycée…) ne bloque pas les autres."""
    try:
        return fn()
    except Exception as err:  # noqa: BLE001
        return {"_erreur": str(err)[:150]} if isinstance(defaut, dict) else defaut


def _extras(client) -> dict:
    aujourd = date.today()
    out: dict = {}

    def devoirs():
        res = []
        for h in client.homework(aujourd, aujourd + timedelta(days=21)):
            res.append({
                "id": h.id, "matiere": h.subject.name if h.subject else "?",
                "pour": h.date.isoformat(), "fait": bool(h.done),
                "description": (h.description or "").strip()[:600],
            })
        return sorted(res, key=lambda d: d["pour"])

    out["devoirs"] = _sur(devoirs, [])
    periode = _sur(lambda: client.current_period, None)
    out["periode"] = periode.name if periode else None

    def notes():
        res = []
        for g in periode.grades:
            res.append({
                "id": g.id, "matiere": g.subject.name if g.subject else "?",
                "note": g.grade, "sur": g.out_of, "date": g.date.isoformat() if g.date else None,
                "coef": g.coefficient, "moyenne_classe": g.average,
                "commentaire": g.comment or None,
            })
        return sorted(res, key=lambda n: (n["date"] or "", n["matiere"], n["commentaire"] or ""))

    def moyennes():
        return [{
            "matiere": a.subject.name if a.subject else "?", "eleve": a.student,
            "classe": a.class_average, "sur": a.out_of,
        } for a in periode.averages]

    def absences():
        return [{
            "id": a.id, "debut": a.from_date.isoformat() if a.from_date else None,
            "fin": a.to_date.isoformat() if a.to_date else None, "justifie": bool(a.justified),
            "heures": a.hours, "motifs": a.reasons or [],
        } for a in periode.absences]

    def retards():
        return [{
            "id": d.id, "date": d.date.isoformat() if d.date else None, "minutes": d.minutes,
            "justifie": bool(d.justified), "motifs": d.reasons or [],
        } for d in periode.delays]

    if periode:
        out["notes"] = _sur(notes, [])
        out["moyennes"] = _sur(moyennes, [])
        out["moyenne_generale"] = _sur(lambda: _num(periode.overall_average), None)
        out["absences"] = _sur(absences, [])
        out["retards"] = _sur(retards, [])

    def menus():
        res = []
        for m in client.menus(aujourd, aujourd + timedelta(days=7)):
            if not m.is_lunch:
                continue
            plats = {}
            for cle, nom in (("first_meal", "entree"), ("main_meal", "plat"), ("side_meal", "accompagnement"),
                             ("cheese", "fromage"), ("dessert", "dessert"), ("other_meal", "autre")):
                v = getattr(m, cle, None)
                if v:
                    plats[nom] = [f.name for f in v]
            res.append({"date": m.date.isoformat(), **plats})
        return res

    out["menus"] = _sur(menus, [])
    return out
