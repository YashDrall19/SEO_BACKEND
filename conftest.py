import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import AccountMode, User, UserProfile, UserRole, UserSession
from projects.services import create_project


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user_factory(db):
    def _create(
        *,
        email: str = "owner@example.com",
        password: str = "Str0ng!RankPilotPass123",
        role: str = UserRole.BRAND_OWNER,
        mode: str = AccountMode.BRAND,
        credits: int = 10,
        verified: bool = True,
    ) -> User:
        user = User.objects.create_user(
            email=email,
            password=password,
            role=role,
            is_active=verified,
            is_email_verified=verified,
            credits=credits,
        )
        UserProfile.objects.create(user=user, full_name="Test User", mode=mode, niche="b2b saas")
        return user

    return _create


@pytest.fixture
def auth_client(api_client):
    def _make(user: User) -> APIClient:
        client = APIClient()
        refresh = RefreshToken.for_user(user)
        session = UserSession.objects.create(user=user, jti=refresh["jti"])
        refresh["sid"] = str(session.pk)
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
        return client

    return _make


@pytest.fixture
def project_factory(db):
    def _create(user: User, name: str = "Acme SEO", domain_url: str = "https://example.com", niche: str = "saas"):
        return create_project(user=user, name=name, domain_url=domain_url, niche=niche)

    return _create
