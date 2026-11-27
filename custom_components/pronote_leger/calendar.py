"""Calendrier de l'emploi du temps Pronote."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.helpers.update_coordinator import CoordinatorEntity
import homeassistant.util.dt as dt_util

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([PronoteCalendrier(hass.data[DOMAIN][entry.entry_id], entry)])


def _dt(s: str) -> datetime:
    d = dt_util.parse_datetime(s)
    return d if d.tzinfo else d.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)


class PronoteCalendrier(CoordinatorEntity, CalendarEntity):
    _attr_has_entity_name = True
    _attr_name = "Emploi du temps"
    _attr_icon = "mdi:school"

    def __init__(self, coord, entry) -> None:
        super().__init__(coord)
        self._attr_unique_id = f"{entry.entry_id}_edt"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": entry.title,
            "manufacturer": "Index Éducation",
            "model": "Pronote",
        }

    def _evenements(self) -> list[CalendarEvent]:
        out = []
        for c in (self.coordinator.data or {}).get("cours") or []:
            titre = c["matiere"]
            if c["annule"]:
                titre = f"❌ {titre} ({c['statut'] or 'annulé'})"
            elif c["statut"]:
                titre = f"{titre} ({c['statut']})"
            if c.get("devoir_surveille"):
                titre += " 📝"
            desc = " · ".join(x for x in [c["prof"], c["statut"]] if x)
            out.append(CalendarEvent(
                start=_dt(c["debut"]), end=_dt(c["fin"]), summary=titre,
                location=c["salle"], description=desc or None,
                uid=f"{c['id']}_{c['debut']}",
            ))
        return out

    @property
    def event(self) -> CalendarEvent | None:
        now = dt_util.now()
        evs = [e for e in self._evenements() if e.end > now]
        return min(evs, key=lambda e: e.start) if evs else None

    @property
    def extra_state_attributes(self):
        d = self.coordinator.data or {}
        return {
            "dernier_releve": d.get("dernier_appel"),
            "derniere_erreur": d.get("derniere_erreur"),
            "eleve": d.get("nom"),
            "diagnostic": ((d.get("extras") or {}).get("diagnostic") or [])[:6],
        }

    async def async_get_events(self, hass, start_date, end_date):
        return [e for e in self._evenements() if e.end > start_date and e.start < end_date]
