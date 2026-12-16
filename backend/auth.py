"""MongoDB-backed student authentication and JWT authorization."""
from __future__ import annotations

import os
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

router = APIRouter(prefix="/auth", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)
_password_hasher = PasswordHasher()
_client: MongoClient | None = None
_client_config: tuple[str, str] | None = None
_collection: Any = None
_mongo_lock = threading.Lock()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_RE.fullmatch(normalized):
            raise ValueError("Enter a valid email address.")
        return normalized

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Name is required.")
        return normalized


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _EMAIL_RE.fullmatch(normalized):
            raise ValueError("Enter a valid email address.")
        return normalized


def _jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "").strip()
    if len(secret.encode("utf-8")) < 32:
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured. Set a JWT_SECRET of at least 32 characters.",
        )
    return secret


def _get_users_collection() -> Any:
    global _client, _client_config, _collection

    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise HTTPException(
            status_code=503,
            detail="Authentication is not configured. Set MONGODB_URI in the backend environment.",
        )
    _jwt_secret()
    database_name = os.getenv("MONGODB_DATABASE", "chatsift").strip() or "chatsift"
    config = (uri, database_name)

    with _mongo_lock:
        if _collection is not None and _client_config == config:
            return _collection
        if _client is not None:
            _client.close()
        try:
            _client = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
            _client.admin.command("ping")
            _collection = _client[database_name]["users"]
            _collection.create_index("email", unique=True)
            _client_config = config
        except PyMongoError as exc:
            if _client is not None:
                _client.close()
            _client = None
            _collection = None
            _client_config = None
            if getattr(exc, "code", None) == 18:
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "MongoDB rejected the credentials in MONGODB_URI. Verify the database username "
                        "and password; URL-encode any special characters in the password."
                    ),
                ) from exc
            if getattr(exc, "code", None) == 13:
                raise HTTPException(
                    status_code=503,
                    detail="The MongoDB user lacks permission. Grant readWrite access to the Chatsift database.",
                ) from exc
            raise HTTPException(
                status_code=503,
                detail="Could not connect to MongoDB. Check MONGODB_URI and database availability.",
            ) from exc
    return _collection


def _token_response(document: dict[str, Any]) -> dict[str, Any]:
    try:
        expires_minutes = int(os.getenv("AUTH_TOKEN_TTL_MINUTES", "60"))
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="AUTH_TOKEN_TTL_MINUTES must be a positive integer.") from exc
    if expires_minutes < 1:
        raise HTTPException(status_code=503, detail="AUTH_TOKEN_TTL_MINUTES must be a positive integer.")
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(document["_id"]),
        "email": document["email"],
        "name": document["name"],
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return {
        "id": str(document["_id"]),
        "name": document["name"],
        "email": document["email"],
        "access_token": jwt.encode(claims, _jwt_secret(), algorithm="HS256"),
        "token_type": "bearer",
        "expires_in": expires_minutes * 60,
    }


@router.post("/register")
def register(req: RegisterRequest) -> dict[str, Any]:
    collection = _get_users_collection()
    document = {
        "name": req.name,
        "email": req.email,
        "password_hash": _password_hasher.hash(req.password),
        "created_at": datetime.now(timezone.utc),
    }
    try:
        result = collection.insert_one(document)
        document["_id"] = result.inserted_id
    except DuplicateKeyError as exc:
        raise HTTPException(status_code=409, detail="An account with this email already exists.") from exc
    except PyMongoError as exc:
        raise HTTPException(status_code=503, detail="Could not save your account. Please try again.") from exc
    return _token_response(document)


@router.post("/login")
def login(req: LoginRequest) -> dict[str, Any]:
    collection = _get_users_collection()
    try:
        document = collection.find_one({"email": req.email})
    except PyMongoError as exc:
        raise HTTPException(status_code=503, detail="Could not check your account. Please try again.") from exc

    if document is None:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    try:
        _password_hasher.verify(document["password_hash"], req.password)
    except (VerifyMismatchError, VerificationError, InvalidHashError, KeyError):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    if _password_hasher.check_needs_rehash(document["password_hash"]):
        try:
            collection.update_one(
                {"_id": document["_id"]},
                {"$set": {"password_hash": _password_hasher.hash(req.password)}},
            )
        except PyMongoError as exc:
            raise HTTPException(status_code=503, detail="Could not update your account. Please try again.") from exc
    return _token_response(document)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict[str, str]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = jwt.decode(credentials.credentials, _jwt_secret(), algorithms=["HS256"])
        user = {
            "id": claims["sub"],
            "name": claims["name"],
            "email": claims["email"],
        }
    except (jwt.InvalidTokenError, KeyError, TypeError):
        raise HTTPException(
            status_code=401,
            detail="Your sign-in has expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.get("/me")
def current_user(user: dict[str, str] = Depends(get_current_user)) -> dict[str, str]:
    return user

