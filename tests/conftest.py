import json
from pathlib import Path

import pytest

from document_review.intake import read_folder
from document_review.store import Store
from document_review.web import create_app

ROOT = Path(__file__).resolve().parents[1]


class LocalCredentials(dict):
    def __repr__(self):
        return "<generated local test credentials>"


@pytest.fixture
def local_state(tmp_path):
    store = Store(tmp_path / "store")
    credentials = LocalCredentials(store.initialize())
    return store, credentials


@pytest.fixture
def app(local_state):
    store, _ = local_state
    app = create_app(store)
    app.testing = True
    return app


@pytest.fixture
def parts():
    return read_folder(ROOT / "fixtures" / "success")


@pytest.fixture
def signed_in(app, local_state):
    _, credentials = local_state

    def sign_in(actor):
        client = app.test_client()
        assert client.get("/login").status_code == 200
        with client.session_transaction() as session:
            token = session["csrf"]
        response = client.post("/login", data={"actor": actor, "password": credentials[actor], "csrf": token})
        assert response.status_code == 303
        with client.session_transaction() as session:
            return client, session["csrf"]

    return sign_in


def read_parts(parts):
    return json.loads(parts["packet"]), json.loads(parts["manifest"])


def select_doc(packet, manifest):
    return next(doc for doc in manifest["documents"] if doc["id"] == packet["router_document_id"])
