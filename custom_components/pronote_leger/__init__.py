"""Suivi scolaire pour Pronote : emploi du temps, cours annulés et profs absents.

Peu d'appels à Pronote (3 relevés par jour), cache local en cas de panne,
et un événement « pronote_leger_changement » quand un cours à venir est
annulé, modifié ou ajouté.
"""
from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
import homeassistant.util.dt as dt_util

from . import api
from .const import DOMAIN, EVENT_CHANGEMENT, EVENT_NOUVEAU, HEURES_RELEVE

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["calendar", "sensor"]
# Refus de connexion d'affilée avant de demander un nouveau QR code : un seul
# refus peut venir d'une panne passagère de PRONOTE.
REFUS_AVANT_RECONNEXION = 2


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coord = PronoteCoordinator(hass, entry)
    await coord.async_config_entry_first_refresh()
    _donner_identifiant(hass, entry, coord)
    for h in HEURES_RELEVE:
        entry.async_on_unload(
            async_track_time_change(hass, coord.releve_planifie, hour=h, minute=10, second=0)
        )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coord

    async def _actualiser(_call: ServiceCall) -> None:
        for c in hass.data[DOMAIN].values():
            await c.forcer()

    if not hass.services.has_service(DOMAIN, "actualiser"):
        hass.services.async_register(DOMAIN, "actualiser", _actualiser)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _donner_identifiant(hass: HomeAssistant, entry: ConfigEntry, coord) -> None:
    """Les entrées créées avant la v1.1 n'ont pas d'identifiant (doublons possibles)."""
    from .config_flow import _identifiant

    nom = (coord.data or {}).get("nom") or entry.data.get("enfant")
    if entry.unique_id or not nom:
        return
    uid = _identifiant(dict(entry.data), nom)
    if any(e.unique_id == uid for e in hass.config_entries.async_entries(DOMAIN)):
        return
    hass.config_entries.async_update_entry(entry, unique_id=uid)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return ok


class PronoteCoordinator(DataUpdateCoordinator):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=None)
        self.entry = entry
        self.store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}")
        self._cache: dict | None = None
        self._forcer = False

    async def releve_planifie(self, _now) -> None:
        await self.forcer()

    async def forcer(self) -> None:
        self._forcer = True
        await self.async_refresh()

    async def _async_update_data(self) -> dict:
        if self._cache is None:
            self._cache = await self.store.async_load() or {}
        dernier = self._cache.get("dernier_appel")
        if (
            not self._forcer
            and self._cache.get("cours") is not None
            and dernier
            and dt_util.utcnow() - dt_util.parse_datetime(dernier) < timedelta(hours=4)
        ):
            return self._cache  # redémarrage de HA : pas de nouvel appel
        self._forcer = False

        r = await self.hass.async_add_executor_job(api.releve, dict(self.entry.data))
        if r.creds:  # le jeton change à chaque connexion : on l'enregistre tout de suite
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, "creds": r.creds}
            )
        if r.erreur or r.cours is None:
            err = r.erreur or "aucune donnée"
            self._cache["derniere_erreur"] = str(err)[:300]
            refus = self._cache.get("refus_connexion", 0) + 1 if r.erreur_auth else 0
            self._cache["refus_connexion"] = refus
            await self.store.async_save(self._cache)
            if self._cache.get("cours") is None:
                if r.erreur_auth:
                    raise ConfigEntryAuthFailed(f"Pronote refuse la connexion : {err}")
                raise UpdateFailed(f"Pronote : {err}")
            if refus >= REFUS_AVANT_RECONNEXION:
                _LOGGER.warning("Pronote refuse la connexion (%s) : reconnexion demandée", err)
                self.entry.async_start_reauth(self.hass)
            else:
                _LOGGER.warning("Pronote indisponible (%s) : données en cache", err)
            return self._cache

        # Clé par contenu : l'identifiant Pronote change à chaque connexion.
        anciens = {self._cle_cours(c): c for c in self._cache.get("cours") or []}
        if anciens:
            self._signaler(anciens, r.cours, r.nom)
        self._signaler_extras(self._cache.get("extras") or {}, r.extras, r.nom)
        self._cache.update({
            "cours": r.cours,
            "extras": r.extras,
            "nom": r.nom,
            "dernier_appel": dt_util.utcnow().isoformat(),
        })
        self._cache.pop("derniere_erreur", None)
        self._cache.pop("refus_connexion", None)
        await self.store.async_save(self._cache)
        return self._cache

    @staticmethod
    def _cle_cours(c: dict) -> str:
        return f'{str(c.get("debut") or "")[:16]}|{c.get("matiere") or ""}'

    def _signaler(self, anciens: dict, nouveaux: list, nom) -> None:
        maintenant = dt_util.now()
        limite = maintenant + timedelta(days=8)
        # Un cours au-delà de la fin du relevé précédent n'est pas « ajouté » :
        # c'est juste un nouveau jour qui entre dans la fenêtre de l'emploi du temps.
        horizon = max(str(a.get("debut") or "")[:10] for a in anciens.values())
        for c in nouveaux:
            debut = dt_util.as_local(dt_util.parse_datetime(c["debut"])) if dt_util.parse_datetime(c["debut"]).tzinfo else dt_util.parse_datetime(c["debut"]).replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
            if not maintenant < debut < limite:
                continue
            a = anciens.get(self._cle_cours(c))
            if a is None:
                if str(c["debut"])[:10] >= horizon:
                    continue
                type_ = "ajout"
            elif c["annule"] and not a["annule"]:
                type_ = "annulation"
            elif (c["statut"] or "") != (a["statut"] or ""):
                type_ = "statut"
            else:
                continue
            self.hass.bus.async_fire(EVENT_CHANGEMENT, {
                "eleve": nom, "type": type_, "matiere": c["matiere"],
                "debut": debut.isoformat(), "fin": c["fin"], "statut": c["statut"],
                "annule": c["annule"], "prof": c["prof"], "salle": c["salle"],
            })

    @staticmethod
    def _cle(type_: str, x: dict) -> str:
        """Clé stable d'un élément : Pronote change ses identifiants à chaque connexion."""
        champs = {
            "note": ("matiere", "date", "sur", "coef", "commentaire"),
            "devoir": ("matiere", "pour", "description"),
            "absence": ("debut", "fin"),
            "retard": ("date", "minutes"),
        }[type_]
        return "|".join(str(x.get(c) or "")[:120] for c in champs)

    def _signaler_extras(self, avant: dict, apres: dict, nom) -> None:
        """Nouvelles notes, absences, retards, devoirs (rien au tout premier relevé).

        Les éléments déjà vus sont mémorisés par leur contenu, pas par l'identifiant
        Pronote (qui change à chaque connexion) : un relevé forcé ou une liste
        momentanément vide ne renvoie donc pas de fausses nouveautés.
        """
        vus = self._cache.setdefault("vus", {})
        for cle, type_ in (("notes", "note"), ("absences", "absence"), ("retards", "retard"), ("devoirs", "devoir")):
            liste = apres.get(cle)
            if not isinstance(liste, list):
                continue
            if type_ not in vus:
                if not isinstance(avant.get(cle), list):  # tout premier relevé : on mémorise sans notifier
                    vus[type_] = [self._cle(type_, x) for x in liste]
                    continue
                vus[type_] = [self._cle(type_, x) for x in avant[cle]]
            connus = set(vus[type_])
            for x in liste:
                k = self._cle(type_, x)
                if k in connus:
                    continue
                connus.add(k)
                vus[type_].append(k)
                self.hass.bus.async_fire(EVENT_NOUVEAU, {"eleve": nom, "type": type_, **x})
            vus[type_] = vus[type_][-500:]
