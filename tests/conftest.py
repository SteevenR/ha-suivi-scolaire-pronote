"""Faux comptes PRONOTE : on teste le cas « un enfant au collège, un au lycée »
sans vrai compte ni vrais enfants."""
from __future__ import annotations

import json

import pronotepy
import pytest

pytest_plugins = "pytest_homeassistant_custom_component"

COLLEGE = "https://0770001a.index-education.net/pronote/parent.html"
LYCEE = "https://0770002b.index-education.net/pronote/parent.html"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class Eleve:
    def __init__(self, name: str, establishment: str) -> None:
        self.name = name
        self.establishment = establishment


class FauxParent(pronotepy.ParentClient):
    """Un compte parent tel que le voit un PRONOTE donné (un établissement)."""

    def __init__(self, url: str, enfants: list[tuple[str, str]], jeton: str = "jeton-1") -> None:  # noqa: D107
        self.pronote_url = url.replace("parent.html", "mobile.parent.html") + "?fd=1"
        self.children = [Eleve(n, e) for n, e in enfants]
        self._selected_child = self.children[0]
        self.client_identifier = "id-ha"
        self.logged_in = True
        self._jeton = jeton

    def set_child(self, child):
        self._selected_child = next(c for c in self.children if c.name == child)

    def export_credentials(self) -> dict:
        return {
            "pronote_url": self.pronote_url, "username": "parent",
            "password": self._jeton, "client_identifier": self.client_identifier,
            "uuid": "uuid-ha",
        }


def qr(url: str) -> str:
    return json.dumps({"url": url, "login": "ab12", "jeton": "cd34"})
