"""Accounts, sessions and isolation between signed-in users."""
from fastapi.testclient import TestClient

from finmate.api import create_app
from finmate.auth import DEMO_PASSWORD, Auth, AuthError


def client(**auth_args):
    return TestClient(create_app(llm=None, auth=Auth(**auth_args), dev_tokens=False))


def bearer(response):
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_demo_account_sees_sample_data_and_dev_tokens_are_off():
    c = client()
    r = c.post("/api/auth/login", json={"username": "Rahul", "password": DEMO_PASSWORD})
    assert r.status_code == 200
    assert c.get("/api/transactions", headers=bearer(r)).json()
    assert c.get("/api/transactions", headers={"Authorization": "Bearer demo-rahul"}).status_code == 401


def test_signup_then_login_gets_an_empty_private_account():
    c = client()
    made = c.post("/api/auth/signup", json={"name": "Asha", "username": "asha", "password": "test-pass-1"})
    assert made.status_code == 201
    assert c.get("/api/transactions", headers=bearer(made)).json() == []
    again = c.post("/api/auth/login", json={"username": "asha", "password": "test-pass-1"})
    assert again.json()["user_id"] == made.json()["user_id"]
    assert c.post("/api/auth/login", json={"username": "asha", "password": "nope-nope"}).status_code == 401
    for path in ("/api/dashboard", "/api/goals", "/api/analytics/cashflow"):
        assert c.get(path, headers=bearer(made)).status_code == 200, path


def test_bad_signups_are_refused():
    c = client()
    for body in ({"name": "A", "username": "rahul", "password": "long-enough"},
                 {"name": "A", "username": "a b", "password": "long-enough"},
                 {"name": "A", "username": "abc", "password": "short"}):
        assert c.post("/api/auth/signup", json=body).status_code == 422


def test_tampered_and_foreign_tokens_are_refused():
    c = client()
    token = Auth().session("rahul", "Rahul")["token"]          # signed with another secret
    assert c.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert Auth().read("abc.def") is None


def test_google_sign_in_reuses_the_same_account():
    def verifier(credential, client_id):
        if credential != "good":
            raise AuthError("Google sign-in could not be verified")
        return {"sub": "123", "name": "Meera"}

    c = client(google_client_id="cid", google_verifier=verifier)
    first = c.post("/api/auth/google", json={"credential": "good"})
    second = c.post("/api/auth/google", json={"credential": "good"})
    assert first.json()["name"] == "Meera" and first.json()["user_id"] == second.json()["user_id"]
    assert c.post("/api/auth/google", json={"credential": "bad"}).status_code == 401
    assert client().post("/api/auth/google", json={"credential": "good"}).status_code == 401
