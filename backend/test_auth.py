from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError, OperationFailure

import auth
import main


class FakeUsersCollection:
    def __init__(self):
        self.users = {}

    def insert_one(self, document):
        if document["email"] in self.users:
            raise DuplicateKeyError("duplicate email")
        user = {**document, "_id": str(uuid4())}
        self.users[user["email"]] = user
        return SimpleNamespace(inserted_id=user["_id"])

    def find_one(self, query):
        return self.users.get(query["email"])

    def update_one(self, query, update):
        for user in self.users.values():
            if user["_id"] == query["_id"]:
                user.update(update["$set"])
                return


@pytest.fixture
def auth_client(monkeypatch):
    collection = FakeUsersCollection()
    monkeypatch.setattr(auth, "_get_users_collection", lambda: collection)
    monkeypatch.setenv("JWT_SECRET", "test-only-signing-secret-with-32-bytes-minimum")
    client = TestClient(main.app)
    yield client, collection
    main.app.dependency_overrides.pop(auth.get_current_user, None)


def test_register_login_and_current_user(auth_client):
    client, collection = auth_client
    registration = client.post(
        "/auth/register",
        json={"name": "  Alex Student ", "email": "Alex@Example.edu", "password": "correct horse"},
    )
    assert registration.status_code == 200
    registered = registration.json()
    assert registered["name"] == "Alex Student"
    assert registered["email"] == "alex@example.edu"
    assert registered["token_type"] == "bearer"
    assert "password_hash" not in registered
    assert collection.users["alex@example.edu"]["password_hash"] != "correct horse"

    duplicate = client.post(
        "/auth/register",
        json={"name": "Alex Student", "email": "alex@example.edu", "password": "correct horse"},
    )
    assert duplicate.status_code == 409

    login = client.post(
        "/auth/login",
        json={"email": "ALEX@example.edu", "password": "correct horse"},
    )
    assert login.status_code == 200
    assert login.json()["id"] == registered["id"]

    bad_password = client.post(
        "/auth/login",
        json={"email": "alex@example.edu", "password": "incorrect"},
    )
    assert bad_password.status_code == 401

    main.app.dependency_overrides.pop(auth.get_current_user, None)
    current = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {registered['access_token']}"},
    )
    assert current.status_code == 200
    assert current.json() == {
        "id": registered["id"],
        "name": "Alex Student",
        "email": "alex@example.edu",
    }
    expired_token = jwt.encode(
        {
            "sub": registered["id"],
            "name": "Alex Student",
            "email": "alex@example.edu",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        "test-only-signing-secret-with-32-bytes-minimum",
        algorithm="HS256",
    )
    expired = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired.status_code == 401


def test_api_requires_token_and_hides_other_users_sessions(auth_client):
    client, _ = auth_client
    first = client.post(
        "/auth/register",
        json={"name": "First Student", "email": "first@example.edu", "password": "first password"},
    ).json()
    second = client.post(
        "/auth/register",
        json={"name": "Second Student", "email": "second@example.edu", "password": "second password"},
    ).json()
    main.app.dependency_overrides.pop(auth.get_current_user, None)

    assert client.get("/status/private-session").status_code == 401

    main.SESSIONS["private-session"] = {
        "user_id": first["id"],
        "status": "ready",
        "done": 1,
        "total": 1,
        "last_accessed": 9999999999,
    }
    foreign_status = client.get(
        "/status/private-session",
        headers={"Authorization": f"Bearer {second['access_token']}"},
    )
    owner_status = client.get(
        "/status/private-session",
        headers={"Authorization": f"Bearer {first['access_token']}"},
    )

    assert foreign_status.status_code == 404
    assert owner_status.status_code == 200
    main.SESSIONS.pop("private-session", None)


def test_mongodb_authentication_failure_has_actionable_message(monkeypatch):
    class RejectedMongoClient:
        def __init__(self, *_args, **_kwargs):
            self.admin = self

        def command(self, _name):
            raise OperationFailure("Authentication failed.", code=18)

        def close(self):
            pass

    monkeypatch.setenv("MONGODB_URI", "mongodb://example.invalid")
    monkeypatch.setenv("JWT_SECRET", "test-only-signing-secret-with-32-bytes-minimum")
    monkeypatch.setattr(auth, "MongoClient", RejectedMongoClient)
    monkeypatch.setattr(auth, "_client", None)
    monkeypatch.setattr(auth, "_collection", None)
    monkeypatch.setattr(auth, "_client_config", None)

    with pytest.raises(HTTPException) as error:
        auth._get_users_collection()

    assert error.value.status_code == 503
    assert "rejected the credentials" in error.value.detail
