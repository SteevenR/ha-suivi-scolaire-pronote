"""Configuration : par QR code Pronote (recommandé) ou identifiants."""
from __future__ import annotations

import json

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.selector import (
    SelectSelector, SelectSelectorConfig, TextSelector, TextSelectorConfig, TextSelectorType,
)

from . import api
from .const import DOMAIN


class PronoteFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict = {}
        self._enfants: list[str] = []

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["qrcode", "identifiants"])

    async def async_step_qrcode(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                qr = json.loads(user_input["qr"])
                assert {"url", "login", "jeton"} <= set(qr)
            except Exception:  # noqa: BLE001
                errors["qr"] = "qr_invalide"
            else:
                try:
                    client, uid = await self.hass.async_add_executor_job(
                        api.connexion_qr, user_input["qr"], user_input["pin"],
                        user_input.get("account_pin"),
                    )
                except Exception as err:  # noqa: BLE001
                    errors["base"] = "connexion"
                    self._err = str(err)[:200]
                else:
                    self._data = {
                        "mode": "jeton",
                        "creds": client.export_credentials(),
                        "account_pin": user_input.get("account_pin") or None,
                    }
                    return await self._apres_connexion(client)
        return self.async_show_form(
            step_id="qrcode",
            data_schema=vol.Schema({
                vol.Required("qr"): TextSelector(TextSelectorConfig(multiline=True)),
                vol.Required("pin"): str,
                vol.Optional("account_pin"): str,
            }),
            errors=errors,
            description_placeholders={"erreur": getattr(self, "_err", "")},
        )

    async def async_step_identifiants(self, user_input=None):
        errors = {}
        if user_input is not None:
            data = {
                "mode": "identifiants",
                "url": user_input["url"],
                "username": user_input["username"],
                "password": user_input["password"],
                "ent": user_input["ent"],
                "parent": "parent" in user_input["url"],
            }
            try:
                client = await self.hass.async_add_executor_job(api._login, data)
            except Exception as err:  # noqa: BLE001
                errors["base"] = "connexion"
                self._err = str(err)[:200]
            else:
                self._data = data
                return await self._apres_connexion(client)
        return self.async_show_form(
            step_id="identifiants",
            data_schema=vol.Schema({
                vol.Required("url"): str,
                vol.Required("username"): str,
                vol.Required("password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Required("ent", default="aucun"): SelectSelector(
                    SelectSelectorConfig(options=list(api.ENTS))
                ),
            }),
            errors=errors,
            description_placeholders={"erreur": getattr(self, "_err", "")},
        )

    async def _apres_connexion(self, client):
        import pronotepy

        if isinstance(client, pronotepy.ParentClient):
            self._enfants = [e.name for e in client.children]
            if len(self._enfants) > 1:
                return await self.async_step_enfant()
            self._data["enfant"] = self._enfants[0]
            nom = self._enfants[0]
        else:
            nom = client.info.name
        return self.async_create_entry(title=f"Pronote – {nom}", data=self._data)

    async def async_step_enfant(self, user_input=None):
        if user_input is not None:
            self._data["enfant"] = user_input["enfant"]
            return self.async_create_entry(title=f"Pronote – {user_input['enfant']}", data=self._data)
        return self.async_show_form(
            step_id="enfant",
            data_schema=vol.Schema({vol.Required("enfant"): SelectSelector(
                SelectSelectorConfig(options=self._enfants))}),
        )
