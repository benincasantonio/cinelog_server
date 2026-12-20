"""
E2E test fixtures for the cinelog_server application.
Runs the FastAPI app through Uvicorn over local HTTPS against PostgreSQL and Redis.
"""

import os

# Set e2e environment variables BEFORE load_dotenv and any app imports.
# app.config.rate_limiter reads REDIS_URL at import time, so the override
# must be in place before any app module is imported.
os.environ.setdefault("REDIS_URL", "redis://localhost:6380/0")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "test-rate-limit-hmac-secret")
os.environ.setdefault("REGISTRATION_VERIFICATION_HMAC_SECRET", "test-registration-verification-hmac-secret")
os.environ.setdefault("CURSOR_PAGINATION_HMAC_SECRET", "test-cursor-pagination-hmac-secret")
os.environ.setdefault("MOVIE_REF_HMAC_SECRET", "test-movie-ref-hmac-secret")
os.environ["DATABASE_URL"] = "postgresql+asyncpg://cinelog:cinelog@localhost:5433/cinelog_e2e_db"

import asyncio  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
from collections.abc import AsyncIterator  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402
from unittest.mock import patch  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
import redis.asyncio as aioredis  # noqa: E402
import uvicorn  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine  # noqa: E402

from app.infrastructure.postgres import close_postgres_engine, init_postgres_engine  # noqa: E402
from app.schemas.movie_provider_schemas import MovieSourceReferenceDTO  # noqa: E402
from app.utils.auth_utils import normalize_email_identifier  # noqa: E402
from app.utils.movie_ref_utils import encode_movie_ref  # noqa: E402
from tests.fakes.movie_provider import FakeMovieProvider  # noqa: E402

# Load .env file for remaining local settings (e.g. JWT_SECRET_KEY).
# The values set above take precedence because load_dotenv does not overwrite
# existing environment variables by default.
load_dotenv()

POSTGRES_TABLES = (
    "watchlist_items",
    "user_follows",
    "notifications",
    "logs",
    "movie_ratings",
    "movie_providers",
    "movies",
    "users",
)


class RegistrationAwareAsyncClient:
    def __init__(self, client: httpx.AsyncClient, registration_codes: dict[str, str]):
        self._client = client
        self._registration_codes = registration_codes

    def __getattr__(self, name: str):
        return getattr(self._client, name)

    async def post(self, url: str, *args, **kwargs):
        request_json = kwargs.get("json")
        if url == "/v1/auth/register" and isinstance(request_json, dict) and "verificationCode" not in request_json:
            email = request_json.get("email")
            if isinstance(email, str) and "@" in email:
                await self._client.post("/v1/auth/register/send-code", json={"email": email})
                code = self._registration_codes.pop(normalize_email_identifier(email), None)
                if code is not None:
                    kwargs["json"] = {**request_json, "verificationCode": code}

        return await self._client.post(url, *args, **kwargs)


def _clear_dependency_caches() -> None:
    from app.dependencies.repository_dependency import (
        get_follow_repository,
        get_log_repository,
        get_movie_rating_repository,
        get_movie_repository,
        get_notification_repository,
        get_stats_repository,
        get_user_repository,
        get_watchlist_repository,
    )
    from app.dependencies.service_dependency import (
        get_auth_service,
        get_follow_service,
        get_log_service,
        get_movie_rating_service,
        get_movie_service,
        get_notification_service,
        get_stats_service,
        get_user_service,
        get_watchlist_service,
    )

    for provider in (
        get_auth_service,
        get_follow_service,
        get_log_service,
        get_movie_rating_service,
        get_movie_service,
        get_notification_service,
        get_stats_service,
        get_user_service,
        get_watchlist_service,
        get_follow_repository,
        get_log_repository,
        get_movie_rating_repository,
        get_movie_repository,
        get_notification_repository,
        get_stats_repository,
        get_user_repository,
        get_watchlist_repository,
    ):
        provider.cache_clear()


@pytest_asyncio.fixture(autouse=True)
async def flush_redis():
    """Flush Redis before each test to reset rate limit and cache state."""
    client = aioredis.from_url(os.environ["REDIS_URL"])
    await client.flushdb()
    await client.aclose()
    yield


@pytest_asyncio.fixture
async def postgres_engine():
    engine = init_postgres_engine()
    if engine is None:
        raise RuntimeError("PostgreSQL engine failed to initialize for e2e tests.")

    for _ in range(30):
        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            break
        except Exception:
            await asyncio.sleep(0.25)
    else:
        raise RuntimeError("PostgreSQL for E2E tests is not reachable on port 5433")

    yield engine
    await close_postgres_engine()


@pytest_asyncio.fixture
async def async_client(postgres_engine, e2e_tls_files):
    """Async HTTP client backed by Uvicorn and the app lifespan."""
    from app import app

    _clear_dependency_caches()

    registration_codes: dict[str, str] = {}

    def capture_registration_code(self, to_email: str, code: str) -> None:
        registration_codes[normalize_email_identifier(to_email)] = code

    def capture_existing_account_notice(self, to_email: str) -> None:
        return None

    with (
        patch(
            "app.services.email_service.EmailService.send_registration_verification_email",
            capture_registration_code,
        ),
        patch(
            "app.services.email_service.EmailService.send_registration_existing_account_email",
            capture_existing_account_notice,
        ),
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server_socket,
    ):
        server_socket.bind(("127.0.0.1", 0))
        server_socket.listen(128)
        port = server_socket.getsockname()[1]
        cert_file, key_file = e2e_tls_files
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                ssl_certfile=str(cert_file),
                ssl_keyfile=str(key_file),
                lifespan="on",
                log_level="warning",
                access_log=False,
            )
        )
        server_task = asyncio.create_task(server.serve(sockets=[server_socket]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if server_task.done():
                        await server_task
                        raise RuntimeError("Uvicorn failed to start the E2E app")
                    await asyncio.sleep(0.01)

            async with httpx.AsyncClient(
                base_url=f"https://127.0.0.1:{port}",
                verify=False,  # noqa: S501 - temporary self-signed localhost certificate
                trust_env=False,
            ) as client:
                yield RegistrationAwareAsyncClient(client, registration_codes)
        finally:
            server.should_exit = True
            await asyncio.wait_for(server_task, timeout=10)
            _clear_dependency_caches()


@pytest.fixture(scope="session")
def e2e_tls_files(tmp_path_factory):
    """Create a throwaway certificate for local HTTPS E2E requests."""
    openssl = shutil.which("openssl")
    if openssl is None:
        raise RuntimeError("OpenSSL is required for E2E HTTPS tests")

    tls_dir = tmp_path_factory.mktemp("e2e-tls")
    cert_file = tls_dir / "cert.pem"
    key_file = tls_dir / "key.pem"
    subprocess.run(  # noqa: S603 - resolved OpenSSL path and temporary output paths
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(key_file),
            "-out",
            str(cert_file),
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
        ],
        check=True,
        capture_output=True,
    )
    return cert_file, key_file


@pytest_asyncio.fixture(autouse=True)
async def clean_db(postgres_engine):
    """Clean the database before each test."""
    async with postgres_engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE TABLE {', '.join(POSTGRES_TABLES)} RESTART IDENTITY CASCADE"))

    yield


@pytest.fixture(autouse=True)
def fake_movie_provider(monkeypatch):
    from app.dependencies import provider_dependency

    fake = FakeMovieProvider()
    _clear_dependency_caches()
    monkeypatch.setattr(provider_dependency, "get_movie_provider", lambda: fake)
    yield fake
    _clear_dependency_caches()


async def register(client, user_data: dict):
    """Helper: Register a user."""
    reg_resp = await client.post("/v1/auth/register", json=user_data)
    assert reg_resp.status_code == 201
    return reg_resp.json()


async def register_and_login(client, user_data: dict):
    """
    Helper: Register a user, then login to get auth cookies + CSRF token.
    Returns the login response JSON (includes csrfToken).
    """
    reg_resp = await client.post("/v1/auth/register", json=user_data)
    assert reg_resp.status_code == 201

    login_resp = await client.post(
        "/v1/auth/login",
        json={"email": user_data["email"], "password": user_data["password"]},
    )
    assert login_resp.status_code == 200
    return login_resp.json()


@asynccontextmanager
async def logged_in_client(
    async_client: RegistrationAwareAsyncClient, user_data: dict
) -> AsyncIterator[tuple[RegistrationAwareAsyncClient, str]]:
    """Helper: Register and log in a user on a separate client with its own cookie jar.

    Yields the client and its CSRF token, so several users can act concurrently.
    """
    async with httpx.AsyncClient(
        base_url=async_client.base_url,
        verify=False,  # noqa: S501 - temporary self-signed localhost certificate
        trust_env=False,
    ) as client:
        user_client = RegistrationAwareAsyncClient(client, async_client._registration_codes)
        login = await register_and_login(user_client, user_data)
        yield user_client, login["csrfToken"]


def movie_ref_for(tmdb_id: int) -> str:
    """The movieRef the search endpoint issues for a TMDB film that is not yet in the catalog."""
    return encode_movie_ref(MovieSourceReferenceDTO(source="tmdb", external_id=str(tmdb_id)))


async def resolve_movie(client, csrf_token: str, tmdb_id: int) -> str:
    """Helper: resolve a TMDB search result through the public API and return its movie UUID."""
    response = await client.post(
        "/v1/movies/resolve", headers={"X-CSRF-Token": csrf_token}, json={"movieRef": movie_ref_for(tmdb_id)}
    )
    assert response.status_code == 200, response.text
    return response.json()["movieId"]


async def count_movie_rows(engine: AsyncEngine, tmdb_id: int) -> int:
    """Count every movies row for a TMDB id, soft-deleted included, without relying on its unique index."""
    async with engine.connect() as connection:
        result = await connection.execute(
            text("SELECT count(*) FROM movie_providers WHERE provider = 'tmdb' AND external_id = :external_id"),
            {"external_id": str(tmdb_id)},
        )
        return result.scalar_one()
