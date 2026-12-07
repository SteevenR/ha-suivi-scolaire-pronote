"""Parent avec un enfant au collège et un au lycée, deux enfants dans le même
collège, reconnexion après un refus de PRONOTE."""
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pronote_leger import api
from custom_components.pronote_leger.const import DOMAIN

from .conftest import COLLEGE, LYCEE, FauxParent, qr

PATCH_SETUP = "custom_components.pronote_leger.async_setup_entry"


async def _par_qr(hass, client, url):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "qrcode"})
    with patch.object(api, "connexion_qr", return_value=(client, "uuid")):
        return await hass.config_entries.flow.async_configure(
            r["flow_id"], {"qr": qr(url), "pin": "1234"})


async def test_college_et_lycee(hass):
    """Chaque PRONOTE ne connaît que son élève : une entrée par établissement."""
    with patch(PATCH_SETUP, return_value=True):
        r1 = await _par_qr(hass, FauxParent(COLLEGE, [("LEO Martin", "Collège Jean Zay")]), COLLEGE)
        r2 = await _par_qr(hass, FauxParent(LYCEE, [("EMMA Martin", "Lycée Victor Hugo")]), LYCEE)
    assert r1["type"] is FlowResultType.CREATE_ENTRY
    assert r1["title"] == "Pronote – LEO Martin (Collège Jean Zay)"
    assert r2["type"] is FlowResultType.CREATE_ENTRY
    assert r2["title"] == "Pronote – EMMA Martin (Lycée Victor Hugo)"
    entrees = hass.config_entries.async_entries(DOMAIN)
    assert len({e.unique_id for e in entrees}) == 2
    assert {e.data["enfant"] for e in entrees} == {"LEO Martin", "EMMA Martin"}


async def test_meme_eleve_deux_fois_refuse(hass):
    with patch(PATCH_SETUP, return_value=True):
        await _par_qr(hass, FauxParent(LYCEE, [("EMMA Martin", "Lycée")]), LYCEE)
        r = await _par_qr(hass, FauxParent(LYCEE, [("EMMA Martin", "Lycée")], "jeton-2"), LYCEE)
    assert r["type"] is FlowResultType.ABORT
    assert r["reason"] == "tous_suivis"


async def test_deux_enfants_meme_college(hass):
    enfants = [("LEO Martin", "Collège"), ("ZOE Martin", "Collège")]
    with patch(PATCH_SETUP, return_value=True):
        r = await _par_qr(hass, FauxParent(COLLEGE, enfants), COLLEGE)
        assert r["type"] is FlowResultType.FORM and r["step_id"] == "enfant"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"enfant": "ZOE Martin"})
        assert r["type"] is FlowResultType.CREATE_ENTRY
        # Deuxième ajout avec un nouveau QR code : ZOE n'est plus proposée.
        r = await _par_qr(hass, FauxParent(COLLEGE, enfants, "jeton-2"), COLLEGE)
        assert r["step_id"] == "enfant"
        options = r["data_schema"].schema["enfant"].config["options"]
        assert [o["value"] for o in options] == ["LEO Martin"]
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"enfant": "LEO Martin"})
        assert r["type"] is FlowResultType.CREATE_ENTRY


async def test_identifiants_avec_ent_du_lycee(hass):
    client = FauxParent(LYCEE, [("EMMA Martin", "Lycée")])
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "identifiants"})
    with patch.object(api, "_login", return_value=client) as login, patch(PATCH_SETUP, return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {
            "url": LYCEE, "username": "u", "password": "p", "ent": "ent_hdf", "account_pin": "0000"})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert login.call_args.args[0]["ent"] == "ent_hdf"
    assert r["data"]["account_pin"] == "0000"
    assert r["data"]["client_identifier"] == "id-ha"


async def test_double_authentification_demandee(hass):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"next_step_id": "qrcode"})
    with patch.object(api, "connexion_qr", side_effect=api.CodeRequis("PIN is required")):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"qr": qr(LYCEE), "pin": "1234"})
    assert r["errors"] == {"base": "code_requis"}


def _entree(hass, url=LYCEE, enfant="EMMA Martin"):
    client = FauxParent(url, [(enfant, "Lycée")])
    e = MockConfigEntry(domain=DOMAIN, title=f"Pronote – {enfant}", unique_id="x",
                        data={"mode": "jeton", "creds": client.export_credentials(), "enfant": enfant})
    e.add_to_hass(hass)
    return e


async def test_reconnexion_par_nouveau_qr(hass):
    entree = _entree(hass)
    r = await entree.start_reauth_flow(hass)
    assert r["step_id"] == "reauth_confirm"
    nouveau = FauxParent(LYCEE, [("EMMA Martin", "Lycée")], jeton="jeton-neuf")
    with patch.object(api, "connexion_qr", return_value=(nouveau, "u")), patch(PATCH_SETUP, return_value=True):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"qr": qr(LYCEE), "pin": "1234"})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "reauth_successful"
    assert entree.data["creds"]["password"] == "jeton-neuf"
    assert entree.data["enfant"] == "EMMA Martin"


async def test_reconnexion_mauvais_compte(hass):
    entree = _entree(hass)
    r = await entree.start_reauth_flow(hass)
    autre = FauxParent(COLLEGE, [("LEO Martin", "Collège")])
    with patch.object(api, "connexion_qr", return_value=(autre, "u")):
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"qr": qr(COLLEGE), "pin": "1234"})
    assert r["errors"] == {"base": "enfant_absent"}
