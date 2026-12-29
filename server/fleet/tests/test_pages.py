"""The addresses of the pages that `npm run build` creates in web/, and their security policy."""

import base64
import hashlib
import os
import subprocess
import sys
from urllib.parse import quote

import pytest
from django.conf import settings
from django.test import Client

from .company import InventedPerson

pytestmark = pytest.mark.django_db(transaction=True)
FIRST, SECOND = b"self.pages=[1]", b'self.push("<b>")\nself.end()'
PAGE = b'<html><script src="/static/web/_next/a.js" async=""></script><script>%s</script><script id="x">%s</script>%s</html>'
CARD = "/card/0b5c1a52-6a3f-4a52-8a0f-0d9f5f0c7f11"


@pytest.fixture(autouse=True)
def web(settings, tmp_path):
    names = ["", "buy/", "privacy/", "app-store/privacy/", "app/", "app/macs/", "app/team/", "card/"]
    for name in names:
        (tmp_path / name).mkdir(exist_ok=True, parents=True)
        (tmp_path / name / "index.html").write_bytes(PAGE % (FIRST, SECOND, name.encode() or b"website"))
    (tmp_path / "404.html").write_bytes(b"<html>Not here</html>")
    (tmp_path / "logo.png").write_bytes(b"png")
    (tmp_path / "app/macs/__next.!KGRhc2g.app.macs.__PAGE__.txt").write_bytes(b"payload")
    (tmp_path / "_next").mkdir()
    (tmp_path / "_next/secret.js").write_bytes(b"program")
    (tmp_path.parent / "outside.txt").write_bytes(b"outside")
    settings.WEB_DIRECTORY = tmp_path


@pytest.fixture
def person():
    return InventedPerson("lena@example.com", "Lena").client


def test_everybody_sees_the_website(person):
    stranger = Client()
    for path, content in (("/", b"website"), ("/privacy/", b"privacy/"), ("/app-store/privacy/", b"app-store/")):
        page = stranger.get(path)
        assert (page.status_code, content in page.content) == (200, True)
        assert (page["Content-Type"], page["Cache-Control"]) == ("text/html; charset=utf-8", "no-cache")
        # The website does not require cookies.
        assert not page.cookies
    assert stranger.get("/privacy", follow=True).status_code == 200
    assert (stranger.get("/logo.png").content, stranger.get("/logo.png")["Content-Type"]) == (b"png", "image/png")


@pytest.mark.parametrize(
    "path", ["/app/", "/app/macs/?company=2", CARD, "/app/macs/__next.!KGRhc2g.app.macs.__PAGE__.txt"]
)
def test_the_dashboard_needs_a_sign_in_and_nobody_stores_it(person, path):
    answer = Client().get(path)
    assert (answer.status_code, answer.url) == (302, f"/accounts/login/code/?next={quote(path)}")
    page = person.get(path)
    assert (page.status_code, page["Cache-Control"]) == (200, "no-store")
    # The first request of the page requires it.
    assert "csrftoken" in page.cookies


def test_all_cards_have_one_page(person):
    assert b"card/" in person.get(CARD).content
    assert person.get("/card/7", follow=True).status_code == 404


def test_the_policy_names_each_program_of_the_page(person):
    for path in ("/", "/app/"):
        policy = dict(part.strip().split(" ", 1) for part in person.get(path)["Content-Security-Policy"].split(";"))
        hashes = {
            f"'sha256-{base64.b64encode(hashlib.sha256(script).digest()).decode()}'" for script in (FIRST, SECOND)
        }
        assert set(policy["script-src"].split()) == {"'self'", *hashes}
        assert (policy["default-src"], policy["frame-ancestors"], policy["base-uri"]) == ("'self'", "'none'", "'none'")


@pytest.mark.parametrize(("token", "sandbox"), [("test_1", "sandbox-"), ("live_1", "")])
def test_only_the_page_for_payments_loads_paddle(settings, token, sandbox):
    paths = ("/", "/buy/", "/privacy/", "/nothing/")

    def with_paddle():
        return [path for path in paths if b"paddle.com" in Client().get(path).serialize_headers()]

    assert with_paddle() == []
    settings.IS_BILLING_ON, settings.PADDLE_TOKEN = True, token
    assert with_paddle() == ["/buy/"]
    page = Client().get("/buy/")
    policy = dict(part.strip().split(" ", 1) for part in page["Content-Security-Policy"].split(";"))
    assert policy["script-src"].endswith(" https://cdn.paddle.com")
    assert policy["style-src"].endswith(f" https://{sandbox}cdn.paddle.com")
    assert policy["frame-src"] == f"'self' https://{sandbox}buy.paddle.com"
    # The windows of PayPal and banks must be able to return to the page.
    assert page["Cross-Origin-Opener-Policy"] == "same-origin-allow-popups"
    assert Client().get("/")["Cross-Origin-Opener-Policy"] == "same-origin"


@pytest.mark.parametrize(
    "path",
    ["/nothing/", "/nothing.txt", "/_next/secret.js", "/../outside.txt", "/%2e%2e/outside.txt",
     "/logo.png/"],
)  # fmt: skip
def test_an_unknown_address_gets_the_page_for_it(person, path):
    page = person.get(path)
    assert (page.status_code, page.content) == (404, b"<html>Not here</html>")
    assert "Content-Security-Policy" in page


@pytest.mark.parametrize("path", ["/app/nothing/", "/app/%2e%2e/%2e%2e/outside.txt", "/card/nothing/"])
def test_a_wrong_address_in_the_dashboard_leads_back_to_the_dashboard(person, path):
    page = person.get(path)
    assert page.status_code == 404
    assert b'<a href="/app/">Go to Overview</a>' in page.content


@pytest.mark.parametrize("path", ["/api/nothing", "/mac/nothing"])
def test_a_program_with_a_wrong_address_never_gets_a_page(person, path):
    assert person.post(path).status_code == 404


def test_the_pages_for_the_sign_in_work_without_a_slash():
    assert Client().get("/accounts/login/code").url == "/accounts/login/code/"


def test_without_a_build_the_page_does_not_exist(settings, tmp_path):
    settings.WEB_DIRECTORY = tmp_path / "missing"
    assert Client().get("/").status_code == 404


def test_an_earlier_address_works_for_ever():
    """Links that Macs have stored must stay valid."""
    program = "from django.conf import settings; print(settings.ALLOWED_HOSTS)"
    names = {
        "DERIBA_SECRET_KEY": "x", "DERIBA_ENCRYPTION_KEYS": "x", "DERIBA_PUBLIC_URL": "https://new.example",
        "DERIBA_DATABASE_HOST": "x", "DERIBA_DATABASE_PASSWORD": "x", "DERIBA_EMAIL_FROM": "x", "DERIBA_ASSISTANT_URL": "x",
        "DERIBA_ASSISTANT_SECRET": "x", "DJANGO_SETTINGS_MODULE": "deriba.settings", "PATH": os.environ["PATH"],
    }  # fmt: skip

    def hosts(**more):
        result = subprocess.run(
            [sys.executable, "-c", program],
            cwd=settings.BASE_DIR,
            env=names | more,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    assert hosts() == "['new.example']"
    assert hosts(DERIBA_OTHER_HOSTS="old.example, older.example") == "['new.example', 'old.example', 'older.example']"
