import io
import re
import zipfile

import bcrypt
import pytest
from starlette.testclient import TestClient

from pagedrop.app import create_app
from pagedrop.config import ConfigError, from_env

PASSWORD = "correct horse battery"


@pytest.fixture
def env(tmp_path):
    auth = tmp_path / "auth"
    auth.mkdir()
    hashed = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(4)).decode().replace("$2b$", "$2y$")
    (auth / "htpasswd").write_text(f"admin:{hashed}\n")
    return {"PAGEDROP_DATA": str(tmp_path / "data"), "PAGEDROP_HTPASSWD": str(auth / "htpasswd")}


@pytest.fixture
def config(env):
    return from_env(env)


@pytest.fixture
def client(config):
    return TestClient(create_app(config), base_url="http://hosting.test")


def login(client) -> str:
    r = client.post("/login", data={"user": "admin", "password": PASSWORD, "next": "/"}, follow_redirects=False)
    assert r.status_code == 303
    page = client.get("/").text
    return re.search(r'name="csrf" value="([0-9a-f]+)"', page).group(1)


def zip_bytes(files: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def upload(client, csrf, name, visibility, filename, content, replace=False):
    data = {"name": name, "visibility": visibility}
    if replace:
        data["replace"] = "1"
    return client.post("/api/sites", data=data, files={"file": (filename, content)}, headers={"X-CSRF": csrf})


def test_missing_htpasswd_is_refused(tmp_path):
    with pytest.raises(ConfigError):
        from_env({"PAGEDROP_DATA": str(tmp_path), "PAGEDROP_HTPASSWD": str(tmp_path / "none")})


def test_home_shows_login_then_admin(client):
    assert 'action="/login"' in client.get("/").text
    r = client.post("/login", data={"user": "admin", "password": "wrong password!", "next": "/"})
    assert r.status_code == 401
    login(client)
    assert "Publier" in client.get("/").text


def test_throttle_locks_after_five_failures(client):
    for _ in range(5):
        client.post("/login", data={"user": "admin", "password": "nope", "next": "/"})
    r = client.post("/login", data={"user": "admin", "password": PASSWORD, "next": "/"})
    assert r.status_code == 429


def test_api_needs_login_and_csrf(client):
    assert client.get("/api/sites").status_code == 401
    login(client)
    r = upload(client, "bad", "x", "public", "x.html", b"<h1>x</h1>")
    assert r.status_code == 403


def test_public_html_page(client):
    csrf = login(client)
    r = upload(client, csrf, "taiwan-voyage", "public", "Taiwan.html", "<h1>Taïwan</h1>".encode())
    assert r.status_code == 201, r.text
    assert r.json()["site"]["url"] == "/public/taiwan-voyage/"
    anonymous = TestClient(client.app, base_url="http://hosting.test")
    assert anonymous.get("/public/taiwan-voyage", follow_redirects=False).status_code == 308
    page = anonymous.get("/public/taiwan-voyage/")
    assert page.status_code == 200 and "Taïwan" in page.text
    assert "charset=utf-8" in page.headers["content-type"]


def test_private_page_needs_login(client):
    csrf = login(client)
    upload(client, csrf, "secret", "private", "s.html", b"<h1>secret</h1>")
    anonymous = TestClient(client.app, base_url="http://hosting.test")
    r = anonymous.get("/private/secret/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/private/secret/"
    assert "secret" in client.get("/private/secret/").text
    assert anonymous.get("/public/secret/").status_code == 404


def test_zip_site_with_one_top_folder(client):
    csrf = login(client)
    content = zip_bytes({"trip/index.html": "<link href=style.css>", "trip/style.css": "body{}",
                         "trip/img/a.png": b"\x89PNG", "__MACOSX/._x": "junk"})
    assert upload(client, csrf, "trip", "public", "trip.zip", content).status_code == 201
    assert client.get("/public/trip/style.css").text == "body{}"
    assert client.get("/public/trip/img/a.png").status_code == 200
    assert client.get("/public/trip/__MACOSX/._x").status_code == 404


def test_zip_without_index_is_refused(client):
    csrf = login(client)
    r = upload(client, csrf, "nope", "public", "n.zip", zip_bytes({"a.css": "x", "b.css": "y"}))
    assert r.status_code == 400 and "index.html" in r.json()["error"]


def test_zip_path_traversal_is_refused(client, config):
    csrf = login(client)
    r = upload(client, csrf, "evil", "public", "e.zip", zip_bytes({"../../evil.html": "x", "index.html": "x"}))
    assert r.status_code == 400
    assert not (config.data / "evil.html").exists()


def test_serving_never_leaves_the_site(client, config):
    csrf = login(client)
    upload(client, csrf, "a", "public", "a.html", b"a")
    for path in ("/public/a/../../state/secret", "/public/a/%2e%2e/%2e%2e/state/secret", "/public/a/.hidden"):
        assert client.get(path).status_code == 404


def test_existing_name_needs_replace(client):
    csrf = login(client)
    upload(client, csrf, "page", "public", "p.html", b"one")
    assert upload(client, csrf, "page", "private", "p.html", b"two").status_code == 400
    assert upload(client, csrf, "page", "private", "p.html", b"two", replace=True).status_code == 201
    assert client.get("/private/page/").text == "two"
    assert client.get("/public/page/").status_code == 404


def test_edit_rename_move_replace_delete(client):
    csrf = login(client)
    upload(client, csrf, "draft", "private", "d.html", b"v1")
    r = client.patch("/api/sites/draft", json={"name": "final", "visibility": "public"}, headers={"X-CSRF": csrf})
    assert r.status_code == 200 and r.json()["site"]["url"] == "/public/final/"
    assert client.get("/public/final/").text == "v1"
    r = client.post("/api/sites/final/content", files={"file": ("v2.html", b"v2")}, headers={"X-CSRF": csrf})
    assert r.status_code == 200
    assert client.get("/public/final/").text == "v2"
    assert [s["name"] for s in client.get("/api/sites").json()["sites"]] == ["final"]
    assert client.delete("/api/sites/final", headers={"X-CSRF": csrf}).status_code == 200
    assert client.get("/public/final/").status_code == 404


def test_invalid_name_is_refused(client):
    csrf = login(client)
    for name in ("Bad Name", "../x", "-x", "x" * 65, ""):
        assert upload(client, csrf, name, "public", "x.html", b"x").status_code == 400


def test_upload_size_limit(env):
    config = from_env({**env, "PAGEDROP_MAX_UPLOAD_MB": "1"})
    client = TestClient(create_app(config), base_url="http://hosting.test")
    csrf = login(client)
    r = upload(client, csrf, "big", "public", "big.html", b"x" * (1024 * 1024 + 10))
    assert r.status_code == 400


def test_other_origin_is_refused(client):
    csrf = login(client)
    r = client.post("/api/sites", data={"name": "x", "visibility": "public"}, files={"file": ("x.html", b"x")},
                    headers={"X-CSRF": csrf, "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_logout_revokes_the_session(client):
    csrf = login(client)
    client.post("/logout", data={"csrf": csrf})
    assert client.get("/api/sites").status_code == 401


def test_password_change_closes_sessions(client, env):
    login(client)
    hashed = bcrypt.hashpw(b"another password", bcrypt.gensalt(4)).decode()
    with open(env["PAGEDROP_HTPASSWD"], "w") as handle:
        handle.write(f"admin:{hashed}\n")
    assert client.get("/api/sites").status_code == 401


def test_secure_cookie_behind_tunnel(client):
    r = client.post("/login", data={"user": "admin", "password": PASSWORD, "next": "/"},
                    headers={"X-Forwarded-Proto": "https"}, follow_redirects=False)
    assert "secure" in r.headers["set-cookie"].lower()


def test_safe_next(client):
    r = client.post("/login", data={"user": "admin", "password": PASSWORD, "next": "//evil.example"},
                    follow_redirects=False)
    assert r.headers["location"] == "/"


def test_public_routes_never_reach_the_api_or_private_pages(client):
    csrf = login(client)
    upload(client, csrf, "a", "public", "a.html", b"a")
    upload(client, csrf, "p", "private", "p.html", b"secret")
    anonymous = TestClient(client.app, base_url="http://hosting.test")
    for path in ("/public/..%2fapi/sites", "/public/a/..%2f..%2fapi%2fsites", "/public/a/..%2f..%2fprivate/p/",
                 "/public/a/%2e%2e/%2e%2e/private/p/index.html", "/public/p/",
                 "/public/a/..%5c..%5cprivate%5cp%5cindex.html", "/public/a/%00"):
        r = anonymous.get(path, follow_redirects=False)
        assert r.status_code == 404, path
        assert "secret" not in r.text


def test_host_prefixed_cookie_over_https(client):
    https = {"X-Forwarded-Proto": "https"}
    r = client.post("/login", data={"user": "admin", "password": PASSWORD, "next": "/"}, headers=https,
                    follow_redirects=False)
    assert r.headers["set-cookie"].startswith("__Host-pagedrop_session=")
    # the plain name is ignored over https, so a cookie planted by a sibling subdomain does not count
    client.cookies.clear()
    client.cookies.set("pagedrop_session", "planted")
    assert client.get("/api/sites", headers=https).status_code == 401


def test_next_with_control_characters_is_refused(client):
    r = client.post("/login", data={"user": "admin", "password": PASSWORD, "next": "/\t/evil.example"},
                    follow_redirects=False)
    assert r.headers["location"] == "/"


def test_public_sandbox_is_optional(env, client):
    csrf = login(client)
    upload(client, csrf, "a", "public", "a.html", b"a")
    upload(client, csrf, "p", "private", "p.html", b"p")
    assert "content-security-policy" not in client.get("/public/a/").headers
    config = from_env({**env, "PAGEDROP_SANDBOX_PUBLIC": "true"})
    sandboxed = TestClient(create_app(config), base_url="http://hosting.test")
    assert sandboxed.get("/public/a/").headers["content-security-policy"].startswith("sandbox allow-scripts")
    csrf = login(sandboxed)
    assert "content-security-policy" not in sandboxed.get("/private/p/").headers


def test_default_visibility_is_private(client):
    csrf = login(client)
    r = client.post("/api/sites", data={"name": "x"}, files={"file": ("x.html", b"x")}, headers={"X-CSRF": csrf})
    assert r.json()["site"]["visibility"] == "private"


def test_page_password(client, config):
    csrf = login(client)
    assert upload(client, csrf, "secret", "public", "s.html", b"<h1>treasure</h1>").json()["site"]["password"] == ""
    r = client.patch("/api/sites/secret", json={"password": "  open sesame "}, headers={"X-CSRF": csrf})
    assert r.json()["site"]["password"] == "open sesame"
    assert "treasure" in client.get("/public/secret/").text  # the logged-in admin is never asked

    visitor = TestClient(client.app, base_url="http://hosting.test")
    r = visitor.get("/public/secret/")
    assert r.status_code == 401 and "treasure" not in r.text and 'name="password"' in r.text
    assert visitor.get("/public/secret/index.html").status_code == 401
    assert visitor.post("/public/secret/", data={"password": "nope"}).status_code == 401
    r = visitor.post("/public/secret/", data={"password": "open sesame"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/public/secret/"
    r = visitor.get("/public/secret/")
    assert "treasure" in r.text and "private" in r.headers["cache-control"]

    # a new password locks the page again; renaming keeps it; removing it opens the page
    client.patch("/api/sites/secret", json={"password": "other"}, headers={"X-CSRF": csrf})
    assert visitor.get("/public/secret/").status_code == 401
    client.patch("/api/sites/secret", json={"name": "renamed"}, headers={"X-CSRF": csrf})
    assert visitor.get("/public/renamed/").status_code == 401
    client.patch("/api/sites/renamed", json={"password": ""}, headers={"X-CSRF": csrf})
    assert "treasure" in visitor.get("/public/renamed/").text
    assert "renamed" not in (config.state / "passwords.json").read_text()


def test_page_password_on_upload_and_replace(client):
    csrf = login(client)
    data = {"name": "pw", "visibility": "public", "password": "abc"}
    client.post("/api/sites", data=data, files={"file": ("p.html", b"one")}, headers={"X-CSRF": csrf})
    r = upload(client, csrf, "pw", "public", "p.html", b"two", replace=True)
    assert r.json()["site"]["password"] == "abc"  # replacing the content keeps the password
    visitor = TestClient(client.app, base_url="http://hosting.test")
    assert visitor.get("/public/pw/").status_code == 401
    client.delete("/api/sites/pw", headers={"X-CSRF": csrf})
    assert upload(client, csrf, "pw", "public", "p.html", b"three").json()["site"]["password"] == ""
    assert visitor.get("/public/pw/").text == "three"


def test_page_password_hides_nothing_about_private_pages(client):
    csrf = login(client)
    upload(client, csrf, "hush", "private", "h.html", b"x")
    client.patch("/api/sites/hush", json={"password": "abc"}, headers={"X-CSRF": csrf})
    visitor = TestClient(client.app, base_url="http://hosting.test")
    assert visitor.get("/public/hush/").status_code == 404
    assert visitor.post("/public/hush/", data={"password": "abc"}).status_code == 404


def test_page_password_throttle(client):
    csrf = login(client)
    data = {"name": "t", "visibility": "public", "password": "right"}
    client.post("/api/sites", data=data, files={"file": ("p.html", b"x")}, headers={"X-CSRF": csrf})
    visitor = TestClient(client.app, base_url="http://hosting.test")
    for _ in range(5):
        visitor.post("/public/t/", data={"password": "wrong"})
    assert visitor.post("/public/t/", data={"password": "right"}).status_code == 429
