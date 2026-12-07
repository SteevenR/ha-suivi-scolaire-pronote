"""Deux élèves (collège + lycée) en même temps, et demande de reconnexion."""
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState, SOURCE_REAUTH
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.pronote_leger import api
from custom_components.pronote_leger.const import DOMAIN

from .conftest import COLLEGE, LYCEE, FauxParent


def _resultat(nom, erreur=None, auth=False):
    r = api.Resultat()
    if erreur:
        r.erreur, r.erreur_auth = erreur, auth
        return r
    r.nom, r.cours, r.extras = nom, [], {}
    return r


def _entree(hass, url, enfant, unique_id="auto"):
    c = FauxParent(url, [(enfant, "x")])
    e = MockConfigEntry(domain=DOMAIN, title=enfant,
                        unique_id=None if unique_id is None else f"{url}|{enfant}",
                        data={"mode": "jeton", "creds": c.export_credentials(), "enfant": enfant})
    e.add_to_hass(hass)
    return e


def _reauth_en_cours(hass):
    return [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == SOURCE_REAUTH]


async def test_college_et_lycee_ensemble(hass):
    e1 = _entree(hass, COLLEGE, "LEO Martin")
    e2 = _entree(hass, LYCEE, "EMMA Martin")

    def releve(data):
        return _resultat(data["enfant"])

    with patch.object(api, "releve", side_effect=releve):
        assert await hass.config_entries.async_setup(e1.entry_id)
        await hass.async_block_till_done()
    assert e1.state is ConfigEntryState.LOADED and e2.state is ConfigEntryState.LOADED
    calendriers = hass.states.async_entity_ids("calendar")
    assert len(calendriers) == 2
    assert len(hass.states.async_entity_ids("sensor")) == 16


async def test_refus_repete_demande_un_nouveau_qr(hass):
    e = _entree(hass, LYCEE, "EMMA Martin")
    with patch.object(api, "releve", return_value=_resultat("EMMA Martin")):
        assert await hass.config_entries.async_setup(e.entry_id)
        await hass.async_block_till_done()
    coord = hass.data[DOMAIN][e.entry_id]
    refus = _resultat(None, api.ErreurConnexion("CryptoError"), auth=True)
    with patch.object(api, "releve", return_value=refus):
        await coord.forcer()
        await hass.async_block_till_done()
        assert not _reauth_en_cours(hass)  # un seul refus : panne passagère possible
        assert coord.data["cours"] == []  # les données en cache restent
        await coord.forcer()
        await hass.async_block_till_done()
    assert len(_reauth_en_cours(hass)) == 1


async def test_panne_reseau_ne_demande_pas_de_qr(hass):
    e = _entree(hass, LYCEE, "EMMA Martin")
    with patch.object(api, "releve", return_value=_resultat("EMMA Martin")):
        assert await hass.config_entries.async_setup(e.entry_id)
        await hass.async_block_till_done()
    coord = hass.data[DOMAIN][e.entry_id]
    with patch.object(api, "releve", return_value=_resultat(None, ConnectionError("réseau"))):
        for _ in range(3):
            await coord.forcer()
            await hass.async_block_till_done()
    assert not _reauth_en_cours(hass)


async def test_refus_au_demarrage_sans_cache(hass):
    e = _entree(hass, LYCEE, "EMMA Martin")
    refus = _resultat(None, api.ErreurConnexion("jeton"), auth=True)
    with patch.object(api, "releve", return_value=refus):
        await hass.config_entries.async_setup(e.entry_id)
        await hass.async_block_till_done()
    assert e.state is ConfigEntryState.SETUP_ERROR
    assert len(_reauth_en_cours(hass)) == 1


async def test_ancienne_entree_recoit_un_identifiant(hass):
    e = _entree(hass, LYCEE, "EMMA Martin", unique_id=None)
    with patch.object(api, "releve", return_value=_resultat("EMMA Martin")):
        assert await hass.config_entries.async_setup(e.entry_id)
        await hass.async_block_till_done()
    assert e.unique_id == "0770002b.index-education.net/pronote|emma martin"
