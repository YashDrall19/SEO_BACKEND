import pytest


@pytest.mark.django_db
def test_cross_user_project_isolation_returns_404(auth_client, user_factory, project_factory):
    alice = user_factory(email="alice@example.com")
    bob = user_factory(email="bob@example.com")

    alice_project = project_factory(alice, name="Alice Secret Site")
    bob_client = auth_client(bob)

    assert bob_client.get(f"/api/v1/projects/{alice_project.id}/").status_code == 404
    assert bob_client.patch(f"/api/v1/projects/{alice_project.id}/", {"name": "Hacked"}, format="json").status_code == 404
    assert bob_client.post(f"/api/v1/projects/{alice_project.id}/switch/").status_code == 404

    # Viewer member can read but cannot mutate
    alice_client = auth_client(alice)
    inv = alice_client.post(
        f"/api/v1/projects/{alice_project.id}/members/",
        {"email": bob.email, "role": "viewer"},
        format="json",
    )
    assert inv.status_code == 201
    assert bob_client.get(f"/api/v1/projects/{alice_project.id}/").status_code == 200
    assert bob_client.patch(f"/api/v1/projects/{alice_project.id}/", {"name": "Tampered"}, format="json").status_code == 403
