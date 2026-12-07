"""Connexion : tous les ENT, double authentification, refus de PRONOTE détectés."""
from unittest.mock import MagicMock, patch

import pronotepy
from pronotepy import ent as ents
import pytest

from custom_components.pronote_leger import api


def test_tous_les_ent_de_pronotepy_sont_proposes():
    noms = api.liste_ents()
    assert noms[0] == "aucun"
    assert "ile_de_france" in noms  # compatibilité avec les entrées existantes
    assert len(noms) > 30
    for n in noms[1:]:
        assert callable(getattr(ents, n))


def test_login_identifiants_avec_ent_et_code():
    faux = MagicMock()
    with patch.object(api.pronotepy, "ParentClient", faux):
        api._login({
            "mode": "identifiants", "url": "https://x/pronote/parent.html",
            "username": "u", "password": "p", "ent": "ac_reims", "parent": True,
            "account_pin": "1234", "client_identifier": "id-ha",
        })
    kw = faux.call_args.kwargs
    assert kw["ent"] is ents.ac_reims
    assert kw["account_pin"] == "1234"
    assert kw["client_identifier"] == "id-ha"


def test_login_sans_ent():
    faux = MagicMock()
    with patch.object(api.pronotepy, "Client", faux):
        api._login({"mode": "identifiants", "url": "https://x/pronote/eleve.html",
                    "username": "u", "password": "p", "ent": "aucun"})
    assert faux.call_args.kwargs["ent"] is None


@pytest.mark.parametrize("erreur, attendue", [
    (pronotepy.CryptoError("bad"), api.ErreurConnexion),
    (pronotepy.ENTLoginError("ent"), api.ErreurConnexion),
    (pronotepy.QRCodeDecryptError("pin"), api.ErreurConnexion),
    (pronotepy.MFAError("PIN is required"), api.CodeRequis),
    (KeyError("dataSec"), api.ErreurConnexion),
])
def test_refus_traduits(erreur, attendue):
    def fabrique():
        raise erreur
    with pytest.raises(attendue):
        api._verifie(fabrique)


def test_client_non_connecte_detecte():
    with pytest.raises(api.ErreurConnexion):
        api._verifie(lambda: MagicMock(logged_in=False))


def test_autre_erreur_non_traduite():
    def fabrique():
        raise ConnectionError("réseau")
    with pytest.raises(ConnectionError):
        api._verifie(fabrique)


def test_releve_signale_le_refus():
    with patch.object(api, "_login", side_effect=api.ErreurConnexion("jeton")):
        r = api.releve({"mode": "jeton"})
    assert r.erreur_auth and isinstance(r.erreur, api.ErreurConnexion)


def test_releve_enfant_absent_explique():
    from tests.conftest import COLLEGE, FauxParent
    client = FauxParent(COLLEGE, [("LEO Martin", "Collège A")])
    with patch.object(api, "_login", return_value=client):
        r = api.releve({"mode": "identifiants", "enfant": "EMMA Martin"})
    assert not r.erreur_auth
    assert "LEO Martin" in str(r.erreur)
