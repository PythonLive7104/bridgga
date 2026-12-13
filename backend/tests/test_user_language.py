"""A user can choose the app's language, and only a configured one."""

from typing import Any

import pytest

pytestmark = pytest.mark.django_db


def test_a_user_can_save_french(auth_client: Any, owner: Any) -> None:
    response = auth_client(owner).patch("/api/v1/me", {"locale": "fr"}, format="json")
    assert response.status_code == 200
    owner.refresh_from_db()
    assert owner.locale == "fr"


def test_an_unknown_language_is_refused(auth_client: Any, owner: Any) -> None:
    response = auth_client(owner).patch("/api/v1/me", {"locale": "klingon"}, format="json")
    assert response.status_code == 400
    assert "locale" in response.json()["errors"]
