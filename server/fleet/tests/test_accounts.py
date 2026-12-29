"""The sign-in pages, which are the same for new and existing users."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from allauth.account.adapter import get_adapter
from allauth.account.models import EmailAddress
from allauth.core import context
from allauth.socialaccount.adapter import get_adapter as get_adapter_of_google
from allauth.socialaccount.models import SocialAccount, SocialLogin
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.microsoft.views import MicrosoftGraphOAuth2Adapter
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from fleet.models import User

from .company import InventedCompany

pytestmark = pytest.mark.django_db(transaction=True)

SIGN_IN, CONFIRM = "/accounts/login/code/", "/accounts/login/code/confirm/"
NEW_CODE = "/accounts/reauthenticate/code/"
CARD = "/card/8f14e45f-ceea-467f-9575-6b1a2c3d4e5f"
# The parameter that web/src adds if a change requires a new code.
CHANGE = "/app/settings/?company=2&confirmed=m1"


@pytest.fixture(autouse=True)
def no_earlier_requests():
    cache.clear()


@pytest.fixture
def company(no_jobs):
    return InventedCompany()


@pytest.fixture
def person():
    return Client()


def ask(person, email="anna@example.com", to=CARD):
    return person.post(SIGN_IN, {"email": email, "next": to}, follow=True)


def code_in(message):
    return re.search(r"^([A-Z0-9-]{6,})$", message.body, re.MULTILINE)[1]


def text_of(page):
    return page.content.decode()


def title_of(page):
    return re.search(r"<title>(.*)</title>", text_of(page))[1]


def described(page, field):
    """The description of a field for screen readers."""
    tag = re.search(rf'<input[^>]*id="{field}"[^>]*>', text_of(page))[0]
    ids = re.search(r'aria-describedby="([^"]*)"', tag)[1].split()
    texts = [re.search(rf'id="{name}"[^>]*>(.*?)</p>', text_of(page), re.DOTALL)[1] for name in ids]
    return re.sub(r"<[^>]*>", "", " ".join(texts)), 'aria-invalid="true"' in tag


# --- Signing in and signing up -----------------------------------------------------------


def test_a_new_person_gets_an_account_with_the_first_code(person):
    ask(person, "Anna@Example.com")
    (sent,) = mail.outbox
    assert sent.subject == f"{code_in(sent)} is your Deriba code"
    assert person.post(CONFIRM, {"code": code_in(sent), "next": CARD}).url == CARD
    assert person.get("/api/now").status_code == 200
    assert EmailAddress.objects.filter(email="anna@example.com", verified=True, primary=True).exists()
    # The second sign-in opens the same account.
    ask(Client())
    assert User.objects.count() == 1


def test_nobody_finds_out_who_has_an_account(company):
    User.objects.create_user("blocked@example.com", is_active=False)
    seen = set()
    for email in ("lena@example.com", "blocked@example.com", "nobody@example.com"):
        mail.outbox.clear()
        page = ask(Client(), email)
        (sent,) = mail.outbox
        assert sent.to == [email]
        texts = [text_of(page), sent.subject, sent.body]
        secret = re.compile(rf'{email}|{code_in(sent)}|name="csrfmiddlewaretoken" value="\w+"')
        seen.add((str(page.redirect_chain), *(secret.sub("", text) for text in texts)))
    assert len(seen) == 1


def test_a_blocked_person_learns_it_only_after_the_code(person):
    User.objects.create_user("eve@example.com", is_active=False)
    ask(person, "eve@example.com")
    page = person.post(CONFIRM, {"code": code_in(mail.outbox[0])}, follow=True)
    assert title_of(page) == "Your account is blocked - Deriba"
    assert person.get("/api/now").status_code == 401
    assert User.objects.count() == 1


def test_the_old_page_for_signing_up_leads_to_the_only_one(person):
    assert person.get(f"/accounts/signup/?next={CARD}").url == f"{SIGN_IN}?next={CARD}"


def test_a_known_address_from_google_gets_a_way_to_sign_in(person, rf):
    """The library's own e-mail mentions a page for passwords, which does not exist here."""
    with context.request_context(rf.get("/")):
        get_adapter().send_account_already_exists_mail("lena@example.com")
    (sent,) = mail.outbox
    assert sent.subject == "You already have a Deriba account"
    assert "password" not in sent.body.replace("/accounts/password/reset/", "")
    assert person.get(re.search(r"http://\S+(/accounts/\S+)", sent.body)[1]).url == SIGN_IN


def test_google_provides_the_name_of_a_new_person(person, settings, monkeypatch):
    settings.SOCIALACCOUNT_PROVIDERS = {"google": {"APPS": [{"client_id": "1", "secret": "1"}]}}
    monkeypatch.setattr(GoogleOAuth2Adapter, "get_access_token_data", lambda *_, **__: {"access_token": "1"})
    account = {"sub": "1", "email": "lena@example.com", "email_verified": True, "given_name": "Lena <b>"}
    monkeypatch.setattr(
        GoogleOAuth2Adapter,
        "complete_login",
        lambda self, request, *_, **__: self.get_provider().sociallogin_from_response(request, account),
    )

    def sign_in():
        address = person.get("/accounts/google/login/").url
        (state,) = parse_qs(urlsplit(address).query)["state"]
        assert person.get("/accounts/google/login/callback/", {"code": "1", "state": state}).url == "/app/"

    account["family_name"] = "Admin"
    sign_in()
    user = User.objects.get()
    assert (user.name, user.short_name) == ("Lena b Admin", "Lena")
    # The next sign-in does not change the account.
    person.post(reverse("account_logout"))
    account["given_name"] = None
    sign_in()
    assert User.objects.get().name == "Lena b Admin"


def test_a_stolen_session_cannot_connect_another_account(company, settings, monkeypatch):
    settings.SOCIALACCOUNT_PROVIDERS = {"microsoft": {"APPS": [{"client_id": "1", "secret": "1"}]}}
    monkeypatch.setattr(MicrosoftGraphOAuth2Adapter, "get_access_token_data", lambda *_, **__: {"access_token": "1"})
    account = {"id": "eve", "mail": "eve@example.com", "displayName": "Eve"}
    monkeypatch.setattr(
        MicrosoftGraphOAuth2Adapter,
        "complete_login",
        lambda self, request, *_, **__: self.get_provider().sociallogin_from_response(request, account),
    )
    address = company.client.get("/accounts/microsoft/login/?process=connect").url
    (state,) = parse_qs(urlsplit(address).query)["state"]
    answer = company.client.get("/accounts/microsoft/login/callback/", {"code": "1", "state": state})
    assert answer.url == reverse("socialaccount_login_error")
    # The library completes a pending change after the next code.
    company.client.post(NEW_CODE, {"recipient": "lena@example.com", "next": CHANGE})
    company.client.post(f"{NEW_CODE}confirm/", {"code": code_in(mail.outbox[-1]), "next": CHANGE})
    assert not SocialAccount.objects.exists()


def test_one_address_gets_few_mails(person, monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr("allauth.core.internal.ratelimit.time.time", lambda: now[0])
    for _ in range(15):
        now[0] += 60
        page = ask(Client())
    assert len(mail.outbox) == 10
    # The hint of the field follows.
    assert described(page, "id_email")[0].startswith(
        "Deriba did not send a code, because too many codes were requested for this address or from your network "
        "within an hour. Try again in an hour."
    )
    now[0] += 3600
    ask(Client())
    assert len(mail.outbox) == 11


@pytest.mark.parametrize("email", ['"Open\\ https://evil.example/now"@example.com', "www.evil.example/now@example.com"])
def test_an_address_contains_no_link(person, email):
    page = ask(person, email)
    said, is_invalid = described(page, "id_email")
    assert is_invalid
    assert said.startswith("Enter an e-mail address without quotation marks, slashes or spaces.")
    assert (mail.outbox, User.objects.count()) == ([], 0)


def test_one_computer_cannot_write_to_many_addresses(monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr("allauth.core.internal.ratelimit.time.time", lambda: now[0])
    for number in range(70):
        now[0] += 10
        Client().post(SIGN_IN, {"email": f"person{number}@example.com"})
    assert len(mail.outbox) == User.objects.count() == 60


# --- Return to the previous page ----------------------------------------------------------


def next_of(address):
    return parse_qs(urlsplit(address).query).get("next")


def test_another_address_keeps_the_way_back(person):
    page = ask(person)
    link = re.search(r'<a href="([^"]*)">Use a different', text_of(page))[1]
    assert next_of(link) == [CARD]
    # The library would return to the page for the code.
    assert person.get(link).status_code == 200


def test_the_way_back_survives_wrong_and_old_codes(person):
    ask(person)
    for _ in range(2):
        assert person.post(CONFIRM, {"code": "WRONG", "next": CARD}).status_code == 200
    page = person.post(CONFIRM, {"code": "WRONG", "next": CARD}, follow=True)
    ((address, _),) = page.redirect_chain
    assert (urlsplit(address).path, next_of(address)) == (SIGN_IN, [CARD])
    assert (
        "This code is no longer valid, because codes expire after 10 minutes or three wrong entries. "
        "Request a new code."
    ) in text_of(page)
    # Without a pending sign-in, the page must not report an error.
    page = Client().get(f"{CONFIRM}?next={CARD}", follow=True)
    assert next_of(page.redirect_chain[0][0]) == [CARD]
    assert "does not work" not in text_of(page)


def test_a_change_survives_wrong_codes_too(company):
    company.client.post(NEW_CODE, {"recipient": "lena@example.com", "next": CHANGE})
    for _ in range(3):
        answer = company.client.post(f"{NEW_CODE}confirm/", {"code": "WRONG", "next": CHANGE})
    assert (urlsplit(answer.url).path, next_of(answer.url)) == (NEW_CODE, [CHANGE])


def test_going_back_without_the_change(company):
    """The parameter states that the user entered the code, so only the page for the code may add it."""
    company.client.post(NEW_CODE, {"recipient": "lena@example.com", "next": CHANGE})
    for page in (NEW_CODE, f"{NEW_CODE}confirm/"):
        shown = text_of(company.client.get(page, {"next": CHANGE}))
        assert '<a href="/app/settings/?company=2">Cancel</a>' in shown
        for strange in ("https://evil.example/", "javascript:alert(1)", ""):
            shown = text_of(company.client.get(page, {"next": strange}))
            assert '<a href="/app/">Cancel</a>' in shown


# --- Texts of the pages -------------------------------------------------------------------


def test_a_new_code_replaces_the_old_one_with_a_word(person):
    page = ask(person)
    assert title_of(page) == "Enter your code - Deriba"
    assert described(page, "id_code") == ("The code that we sent to anna@example.com is valid for 10 minutes.", False)
    for _ in range(2):
        assert "Send a new code" in text_of(page)
        page = person.post(CONFIRM, {"action": "resend", "next": CARD}, follow=True)
        assert described(page, "id_code") == (
            "We sent a new code to anna@example.com. It replaces the previous code but expires at the same time, "
            "10 minutes after you requested the first code.",
            False,
        )
    assert "Send a new code" not in text_of(page)
    first, *_, last = [code_in(message) for message in mail.outbox]
    assert person.post(CONFIRM, {"code": first, "next": CARD}).status_code == 200
    assert person.post(CONFIRM, {"code": last, "next": CARD}).url == CARD


def test_a_screen_reader_reads_the_errors(person):
    page = person.post(SIGN_IN, {"email": "anna@"})
    assert title_of(page) == "Error: Sign in - Deriba"
    said, is_invalid = described(page, "id_email")
    assert is_invalid
    assert said.startswith("Enter a valid email address.")
    ask(person)
    page = person.post(CONFIRM, {"code": "WRONG"})
    assert title_of(page) == "Error: Enter your code - Deriba"
    said, is_invalid = described(page, "id_code")
    assert is_invalid
    assert said.startswith("Incorrect code. Enter the code from the most recent e-mail.")


def test_each_page_has_a_name_and_our_look(company, person, settings, rf):
    settings.SOCIALACCOUNT_PROVIDERS = {"google": {"APPS": [{"client_id": "1", "secret": "1"}]}}
    assert "Sign in with Google" in text_of(person.get(SIGN_IN))
    google = get_adapter_of_google().get_provider(rf.get("/"), "google")
    new_person = SocialLogin(user=User(), account=SocialAccount(provider="google", uid="1"), provider=google)
    session = person.session
    session["socialaccount_sociallogin"] = new_person.serialize()
    session.save()
    pages = [
        (person, SIGN_IN, "Sign in"),
        (person, reverse("account_inactive"), "Your account is blocked"),
        (person, reverse("socialaccount_login_cancelled"), "Sign-in canceled"),
        (person, reverse("socialaccount_login_error"), "The sign-in failed"),
        (person, reverse("socialaccount_signup"), "Your e-mail address"),
        (person, f"/join/{company.code}", "Connect this Mac to your company"),
        (person, "/downloads/Deriba.pkg", "Download not available yet"),
        (company.client, NEW_CODE, "Confirm your identity"),
        (company.client, reverse("account_logout"), "Sign out"),
    ]
    for client, address, title in pages:
        page = client.get(address)
        assert title_of(page) == f"{title} - Deriba"
        assert text_of(page).count("<h1>") == 1
        # People who are signed in stay in the dashboard.
        area = "/app" if client is company.client else ""
        assert f'<a href="{area}/privacy/">Privacy</a>' in text_of(page)


def test_an_old_page_says_what_to_do():
    page = Client(enforce_csrf_checks=True).post(SIGN_IN, {"email": "anna@example.com"})
    assert page.status_code == 403
    assert title_of(page) == "This page has expired - Deriba"


def test_a_person_with_a_link_reads_first_how_to_use_the_app(company, person, settings, tmp_path):
    page = text_of(person.get(f"/join/{company.code}"))
    assert "Deriba is not available for download yet." in page
    # The company sees more than problems, and additional data of offices and servers.
    assert "whether this Mac is on, and the time of its last report" in page
    assert "in an office, also the times of the problems and repairs, and the packet loss" in page
    assert "If an administrator marks this Mac as a server, your company receives the same data as in an office" in page
    settings.DOWNLOADS_DIRECTORY = tmp_path
    (tmp_path / "Deriba.pkg").touch()
    page = text_of(person.get(f"/join/{company.code}"))
    link = f"{settings.PUBLIC_URL}/join/{company.code}"
    assert page.index(f'<pre id="link">{link}</pre>') < page.index("Open Deriba.") < page.index("<details>")
    assert page.index("<details>") < page.index(f"sudo deriba connect {link}") < page.index("</details>")
