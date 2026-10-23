async def test_signup_sets_httponly_cookie_and_me(client):
    r = await client.post("/auth/signup", json={"email": "new@example.com", "password": "password-long-enough"})
    assert r.status_code == 201
    cookie = r.headers.get("set-cookie", "")
    assert "sp_session=" in cookie
    assert "httponly" in cookie.lower()
    me = await client.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "new@example.com"


async def test_signup_rejects_short_password(client):
    r = await client.post("/auth/signup", json={"email": "x@example.com", "password": "short"})
    assert r.status_code == 422


async def test_duplicate_signup_conflict(client):
    body = {"email": "dup@example.com", "password": "password-long-enough"}
    assert (await client.post("/auth/signup", json=body)).status_code == 201
    assert (await client.post("/auth/signup", json=body)).status_code == 409


async def test_login_wrong_password_generic_error(client):
    await client.post("/auth/signup", json={"email": "u@example.com", "password": "password-long-enough"})
    r = await client.post("/auth/login", json={"email": "u@example.com", "password": "wrong-password-1"})
    assert r.status_code == 401
    assert "invalid" in r.json()["detail"].lower()


async def test_logout_invalidates_session(client):
    await client.post("/auth/signup", json={"email": "l@example.com", "password": "password-long-enough"})
    assert (await client.get("/auth/me")).status_code == 200
    await client.post("/auth/logout")
    assert (await client.get("/auth/me")).status_code == 401


async def test_unauthenticated_access(client):
    assert (await client.get("/monitors")).status_code == 401
    assert (await client.post("/monitors", json={})).status_code == 401
