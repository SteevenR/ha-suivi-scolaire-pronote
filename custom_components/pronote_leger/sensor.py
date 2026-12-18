"""Capteurs Pronote : devoirs, notes, moyennes, absences, retards, contrôles, menu."""
from __future__ import annotations

from datetime import date, timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
import homeassistant.util.dt as dt_util

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coord = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([cls(coord, entry) for cls in (
        DevoirsAFaire, DevoirsProchainJour, DerniereNote, MoyenneGenerale,
        Absences, Retards, Controles, Menu,
    )])


class _Base(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    cle = ""

    def __init__(self, coord, entry) -> None:
        super().__init__(coord)
        self._attr_unique_id = f"{entry.entry_id}_{self.cle}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}}

    @property
    def x(self) -> dict:
        return (self.coordinator.data or {}).get("extras") or {}

    _source = ""


def _jour_cours_suivant(cours: list) -> date | None:
    """Prochain jour de cours après aujourd'hui (hors cours annulés)."""
    demain = dt_util.now().date() + timedelta(days=1)
    jours = sorted({c["debut"][:10] for c in cours if not c["annule"] and c["debut"][:10] >= demain.isoformat()})
    return date.fromisoformat(jours[0]) if jours else None


class DevoirsAFaire(_Base):
    cle, _source = "devoirs_a_faire", "devoirs"
    _attr_name = "Devoirs à faire"
    _attr_icon = "mdi:book-open-page-variant"
    _attr_native_unit_of_measurement = "devoirs"

    @property
    def native_value(self):
        return len([d for d in self.x.get("devoirs") or [] if not d["fait"]])

    @property
    def extra_state_attributes(self):
        return {"devoirs": [d for d in self.x.get("devoirs") or [] if not d["fait"]][:20]}


class DevoirsProchainJour(_Base):
    cle, _source = "devoirs_prochain_jour", "devoirs"
    _attr_name = "Devoirs pour le prochain jour de cours"
    _attr_icon = "mdi:calendar-check"
    _attr_native_unit_of_measurement = "devoirs"

    def _liste(self):
        j = _jour_cours_suivant((self.coordinator.data or {}).get("cours") or [])
        if not j:
            return None, []
        return j, [d for d in self.x.get("devoirs") or [] if d["pour"] == j.isoformat()]

    @property
    def native_value(self):
        return len([d for d in self._liste()[1] if not d["fait"]])

    @property
    def extra_state_attributes(self):
        j, l = self._liste()
        return {"jour": j.isoformat() if j else None, "devoirs": l}


class DerniereNote(_Base):
    cle, _source = "derniere_note", "notes"
    _attr_name = "Dernière note"
    _attr_icon = "mdi:numeric-10-box-outline"

    @property
    def native_value(self):
        n = (self.x.get("notes") or [None])[-1]
        return f"{n['note']}/{n['sur']}" if n else None

    @property
    def extra_state_attributes(self):
        notes = self.x.get("notes") or []
        n = notes[-1] if notes else {}
        return {**{k: n.get(k) for k in ("matiere", "date", "coef", "moyenne_classe", "commentaire")},
                "periode": self.x.get("periode"), "dernieres_notes": list(reversed(notes[-15:]))}


class MoyenneGenerale(_Base):
    cle, _source = "moyenne_generale", "moyennes"
    _attr_name = "Moyenne générale"
    _attr_icon = "mdi:school-outline"
    _attr_native_unit_of_measurement = "/20"
    _attr_state_class = "measurement"

    @property
    def native_value(self):
        return self.x.get("moyenne_generale")

    @property
    def extra_state_attributes(self):
        # Toutes les notes de la période, rangées sous la moyenne de leur matière.
        par_matiere: dict[str, list] = {}
        for n in self.x.get("notes") or []:
            par_matiere.setdefault(n.get("matiere") or "?", []).append({
                k: n.get(k) for k in ("date", "note", "sur", "coef", "moyenne_classe", "commentaire")
            })
        moyennes = []
        for m in self.x.get("moyennes") or []:
            notes = par_matiere.pop(m.get("matiere") or "?", [])
            moyennes.append({**m, "nb_notes": len(notes), "notes": notes})
        # Notes d'une matière sans moyenne publiée (rare) : gardées à part.
        for matiere, notes in par_matiere.items():
            moyennes.append({"matiere": matiere, "eleve": None, "classe": None, "sur": None,
                             "nb_notes": len(notes), "notes": notes})
        return {"periode": self.x.get("periode"), "moyennes": moyennes}


class Absences(_Base):
    cle, _source = "absences", "absences"
    _attr_name = "Absences (période)"
    _attr_icon = "mdi:account-cancel"
    _attr_native_unit_of_measurement = "absences"

    @property
    def native_value(self):
        return len(self.x.get("absences") or [])

    @property
    def extra_state_attributes(self):
        a = self.x.get("absences") or []
        return {"non_justifiees": len([x for x in a if not x["justifie"]]), "absences": a[-20:],
                "periode": self.x.get("periode")}


class Retards(_Base):
    cle, _source = "retards", "retards"
    _attr_name = "Retards (période)"
    _attr_icon = "mdi:clock-alert-outline"
    _attr_native_unit_of_measurement = "retards"

    @property
    def native_value(self):
        return len(self.x.get("retards") or [])

    @property
    def extra_state_attributes(self):
        r = self.x.get("retards") or []
        return {"non_justifies": len([x for x in r if not x["justifie"]]), "retards": r[-20:],
                "periode": self.x.get("periode")}


class Controles(_Base):
    cle, _source = "controles", "devoirs"
    _attr_name = "Contrôles des 7 prochains jours"
    _attr_icon = "mdi:file-document-edit-outline"
    _attr_native_unit_of_measurement = "contrôles"

    def _liste(self):
        maintenant = dt_util.now().isoformat()[:16]
        fin = (dt_util.now() + timedelta(days=7)).isoformat()[:10]
        return [{"matiere": c["matiere"], "debut": c["debut"], "salle": c["salle"]}
                for c in (self.coordinator.data or {}).get("cours") or []
                if c.get("devoir_surveille") and not c["annule"] and maintenant <= c["debut"][:16] and c["debut"][:10] <= fin]

    @property
    def native_value(self):
        return len(self._liste())

    @property
    def extra_state_attributes(self):
        return {"controles": self._liste()}


class Menu(_Base):
    cle, _source = "menu", "menus"
    _attr_name = "Menu de la cantine"
    _attr_icon = "mdi:silverware-fork-knife"

    def _menu(self):
        auj = dt_util.now().date().isoformat()
        menus = [m for m in self.x.get("menus") or [] if m["date"] >= auj]
        return menus[0] if menus else None

    @property
    def native_value(self):
        m = self._menu()
        if not m:
            return None
        return (", ".join(m.get("plat") or []) or "Menu publié")[:250]

    @property
    def extra_state_attributes(self):
        return {"menu": self._menu(), "menus": self.x.get("menus") or []}
