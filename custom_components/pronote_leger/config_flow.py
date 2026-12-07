"""Configuration : par QR code Pronote (recommandé) ou identifiants.

Une entrée = un élève dans un établissement. Un parent dont les enfants sont
dans des établissements différents (collège + lycée…) ajoute l'intégration une
fois par établissement : chaque PRONOTE a son propre QR code, donc l'ENT n'a
pas besoin de « voir » tous les enfants.
"""
from __future__ import annotations

import json
from urllib.parse import urlparse

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.selector import (
    SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode,
    TextSelector, TextSelectorConfig, TextSelectorType,
)

from . import api
from .const import DOMAIN


def _adresse(data: dict) -> str:
    """Serveur PRONOTE de l'entrée (sans la page parent/élève ni les paramètres)."""
    url = data["creds"]["pronote_url"] if data.get("mode") == "jeton" else data["url"]
    u = urlparse(url)
    dossier = u.path.rsplit("/", 1)[0]
    return f"{u.netloc.lower()}{dossier.lower()}"


def _identifiant(data: dict, nom: str) -> str:
    return f"{_adresse(data)}|{nom.strip().lower()}"


def _ents() -> list[SelectOptionDict]:
    out = [SelectOptionDict(value="aucun", label="Aucun (connexion directe à PRONOTE)")]
    for n in api.liste_ents()[1:]:
        out.append(SelectOptionDict(value=n, label=n.replace("_", " ")))
    return out


def _erreur(err: Exception, errors: dict) -> str:
    if isinstance(err, api.CodeRequis):
        errors["base"] = "code_requis"
    elif isinstance(err, api.ErreurConnexion):
        errors["base"] = "connexion"
    else:
        errors["base"] = "injoignable"
    return str(err)[:200]


def _etab(info) -> str:
    try:
        return info.establishment or ""
    except Exception:  # noqa: BLE001
        return ""


class PronoteFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict = {}
        self._enfants: list[tuple[str, str]] = []
        self._err = ""

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["qrcode", "identifiants"])

    # ---------- connexion par QR code ----------

    async def _connexion_qr(self, user_input: dict, errors: dict):
        try:
            qr = json.loads(user_input["qr"])
            assert {"url", "login", "jeton"} <= set(qr)
        except Exception:  # noqa: BLE001
            errors["qr"] = "qr_invalide"
            return None
        try:
            client, _uid = await self.hass.async_add_executor_job(
                api.connexion_qr, user_input["qr"], user_input["pin"],
                user_input.get("account_pin"),
            )
        except Exception as err:  # noqa: BLE001
            self._err = _erreur(err, errors)
            return None
        return client, {
            "mode": "jeton",
            "creds": client.export_credentials(),
            "account_pin": user_input.get("account_pin") or None,
        }

    @staticmethod
    def _schema_qr():
        return vol.Schema({
            vol.Required("qr"): TextSelector(TextSelectorConfig(multiline=True)),
            vol.Required("pin"): str,
            vol.Optional("account_pin"): str,
        })

    async def async_step_qrcode(self, user_input=None):
        errors: dict = {}
        if user_input is not None:
            res = await self._connexion_qr(user_input, errors)
            if res:
                client, self._data = res
                return await self._apres_connexion(client)
        return self.async_show_form(
            step_id="qrcode", data_schema=self._schema_qr(), errors=errors,
            description_placeholders={"erreur": self._err},
        )

    # ---------- connexion par identifiants ----------

    async def async_step_identifiants(self, user_input=None):
        errors: dict = {}
        if user_input is not None:
            data = {
                "mode": "identifiants",
                "url": user_input["url"].strip(),
                "username": user_input["username"],
                "password": user_input["password"],
                "ent": user_input["ent"],
                "parent": "parent" in user_input["url"],
                "account_pin": user_input.get("account_pin") or None,
            }
            try:
                client = await self.hass.async_add_executor_job(api._login, data)
            except Exception as err:  # noqa: BLE001
                self._err = _erreur(err, errors)
            else:
                # PRONOTE reconnaît l'appareil grâce à cet identifiant (double authentification).
                data["client_identifier"] = getattr(client, "client_identifier", None)
                self._data = data
                return await self._apres_connexion(client)
        return self.async_show_form(
            step_id="identifiants",
            data_schema=vol.Schema({
                vol.Required("url"): str,
                vol.Required("username"): str,
                vol.Required("password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Required("ent", default="aucun"): SelectSelector(
                    SelectSelectorConfig(options=_ents(), mode=SelectSelectorMode.DROPDOWN)
                ),
                vol.Optional("account_pin"): str,
            }),
            errors=errors,
            description_placeholders={"erreur": self._err},
        )

    # ---------- choix de l'élève ----------

    def _deja_suivis(self) -> set[str]:
        return {e.unique_id for e in self._async_current_entries(include_ignore=False) if e.unique_id}

    async def _apres_connexion(self, client):
        import pronotepy

        if isinstance(client, pronotepy.ParentClient):
            deja = self._deja_suivis()
            tous = [(e.name, _etab(e)) for e in client.children]
            self._enfants = [(n, et) for n, et in tous if _identifiant(self._data, n) not in deja]
            if not self._enfants:
                return self.async_abort(reason="tous_suivis")
            if len(tous) > 1:
                return await self.async_step_enfant()
            nom, etab = self._enfants[0]
            self._data["enfant"] = nom
        else:
            nom, etab = api.nom_et_etablissement(client)
        return await self._creer(nom, etab)

    async def async_step_enfant(self, user_input=None):
        if user_input is not None:
            nom = user_input["enfant"]
            self._data["enfant"] = nom
            etab = dict(self._enfants).get(nom, "")
            return await self._creer(nom, etab)
        return self.async_show_form(
            step_id="enfant",
            data_schema=vol.Schema({vol.Required("enfant"): SelectSelector(
                SelectSelectorConfig(options=[
                    SelectOptionDict(value=n, label=f"{n} ({et})" if et else n)
                    for n, et in self._enfants
                ]))}),
        )

    async def _creer(self, nom: str, etab: str):
        await self.async_set_unique_id(_identifiant(self._data, nom))
        self._abort_if_unique_id_configured()
        titre = f"Pronote – {nom}" + (f" ({etab})" if etab else "")
        return self.async_create_entry(title=titre, data=self._data)

    # ---------- reconnexion (jeton expiré, PRONOTE a révoqué l'appareil…) ----------

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        ancien = dict(entry.data)
        errors: dict = {}
        if user_input is not None:
            client, nouveau = None, None
            if ancien["mode"] == "jeton":
                res = await self._connexion_qr(user_input, errors)
                if res:
                    client, nouveau = res
            else:
                nouveau = {**ancien, "password": user_input["password"],
                           "account_pin": user_input.get("account_pin") or ancien.get("account_pin")}
                try:
                    client = await self.hass.async_add_executor_job(api._login, nouveau)
                except Exception as err:  # noqa: BLE001
                    self._err = _erreur(err, errors)
                else:
                    nouveau["client_identifier"] = getattr(client, "client_identifier", None)
            if client is not None:
                import pronotepy

                enfant = ancien.get("enfant")
                if enfant:
                    if not isinstance(client, pronotepy.ParentClient):
                        errors["base"] = "mauvais_compte"
                    elif enfant not in [e.name for e in client.children]:
                        errors["base"] = "enfant_absent"
                    else:
                        nouveau["enfant"] = enfant
                if not errors:
                    return self.async_update_reload_and_abort(entry, data=nouveau)
        if ancien["mode"] == "jeton":
            schema = self._schema_qr()
        else:
            schema = vol.Schema({
                vol.Required("password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Optional("account_pin"): str,
            })
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=schema, errors=errors,
            description_placeholders={"erreur": self._err, "titre": entry.title},
        )
