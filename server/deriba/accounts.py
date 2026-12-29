"""The pages for signing in.

The library offers more pages, such as those for passwords and additional addresses. They are not included
here, because someone with a stolen session could use them to take over the account.
"""

from collections.abc import Callable
from functools import wraps
from typing import Any
from urllib.parse import urlsplit

from allauth.account import views
from allauth.account.forms import RequestLoginCodeForm
from allauth.account.utils import get_next_redirect_url, passthrough_next_redirect_url
from allauth.core import context
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.core.internal import ratelimit
from allauth.socialaccount import views as other_accounts
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialLogin
from allauth.socialaccount.providers.base import AuthProcess
from allauth.urls import build_provider_urlpatterns
from django.contrib import messages
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, QueryDict
from django.urls import path, reverse
from django.views.generic import RedirectView

from fleet.models import User
from fleet.plain import plain

# Everyone can request e-mails to any address, so the library limits the requests. Each process counts
# separately. Two processes in three containers therefore allow six times as many.
LIMITS = {"code": "10/h/key,60/h/ip"}
# The e-mail to an invited address contains the name of the inviter. Quotation marks, slashes and spaces
# could turn the name into a link or a sentence.
SIGNS_OF_A_LINK = set('"\\/ ')
PAGES_FOR_A_NEW_CODE = ["account_login", "account_request_login_code", "account_request_reauthentication_code"]


class OtherAccounts(DefaultSocialAccountAdapter):
    def populate_user(self, request: HttpRequest, sociallogin: SocialLogin, data: dict[str, Any]) -> User:
        """The library stores the first and the last name in two fields that User does not have."""
        user = super().populate_user(request, sociallogin, data)
        user.name = plain(f"{data.get('first_name') or ''} {data.get('last_name') or ''}")[:100]
        return user

    def pre_social_login(self, request: HttpRequest, sociallogin: SocialLogin) -> None:
        """Prevents the connection of a second account. Someone with a stolen session could start it, and the
        library would complete it after the next sign-in of the real user."""
        if sociallogin.state.get("process") == AuthProcess.CONNECT:
            raise ImmediateHttpResponse(HttpResponseRedirect(reverse("socialaccount_login_error")))


def too_many_codes(time: str) -> ValidationError:
    return ValidationError(
        "Deriba did not send a code, because too many codes were requested for this address or from your network "
        f"within {time}. Try again in {time}."
    )


class AddressForm(RequestLoginCodeForm):
    def clean_email(self) -> str:
        try:
            email = super().clean_email()
        except ValidationError:
            # The library has its own limits per minute.
            raise too_many_codes("a minute") from None
        if set(email.rpartition("@")[0]) & SIGNS_OF_A_LINK:
            raise ValidationError("Enter an e-mail address without quotation marks, slashes or spaces.")
        if not ratelimit.consume(context.request, app="deriba", action="code", config=LIMITS, key=email.lower()):
            raise too_many_codes("an hour")
        return email


class SignInView(views.RequestLoginCodeView):
    """The page for signing in and signing up. All addresses receive the same pages and the same e-mail, so
    that visitors cannot find out who has an account."""

    form_class = AddressForm

    def form_valid(self, form: AddressForm) -> HttpResponse:
        if form._user is None:
            # The library rejects blocked users after the code.
            form._user, _ = User.objects.get_or_create(
                email=form.cleaned_data["email"].lower(), defaults={"password": make_password(None)}
            )
        return super().form_valid(form)

    def _redirect_to_pending_stage(self, request: HttpRequest, stage: object) -> None:
        """Lets users enter another address. The library would return them to the code."""


class WayBack:
    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Removes the parameter of the address that repeats the click if the user returns without a code."""
        address = urlsplit(get_next_redirect_url(self.request) or "/app/")
        query = QueryDict(address.query, mutable=True)
        query.pop("confirmed", None)
        return super().get_context_data(**kwargs) | {"back": address._replace(query=query.urlencode()).geturl()}


class NewCodeView(WayBack, views.RequestReauthenticationCodeView):
    pass


class CodePage(WayBack):
    template_name = "account/code.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        return super().get_context_data(**kwargs) | {"is_new_code": self._process.state["resend_count"] > 0}

    def form_invalid(self, form: Any) -> HttpResponse:
        if self._process.record_invalid_attempt():
            return self.render_to_response(self.get_context_data(form=form))
        is_change = self.request.user.is_authenticated
        return HttpResponseRedirect(
            reverse("account_request_reauthentication_code" if is_change else "account_request_login_code")
        )


class CodeView(CodePage, views.ConfirmLoginCodeView):
    pass


class CodeForChangeView(CodePage, views.ConfirmReauthenticationCodeView):
    pass


class CodeForOtherAccountView(CodePage, views.ConfirmEmailVerificationCodeView):
    pass


def explaining_the_end(view: Callable[[HttpRequest], HttpResponse]) -> Callable[[HttpRequest], HttpResponse]:
    """The library returns to the first page after too many wrong codes or too much time. It does not state
    the reason, and it forgets the page that the user wanted to open."""

    @wraps(view)
    def page(request: HttpRequest) -> HttpResponse:
        response = view(request)
        address = urlsplit(response.headers.get("Location", "")).path
        if address in map(reverse, PAGES_FOR_A_NEW_CODE):
            response["Location"] = passthrough_next_redirect_url(request, address, "next")
            if request.method == "POST":
                messages.error(
                    request,
                    "This code is no longer valid, because codes expire after 10 minutes or three wrong entries. "
                    "Request a new code.",
                )
        return response

    return page


to_sign_in = RedirectView.as_view(pattern_name="account_request_login_code", query_string=True)
to_new_code = RedirectView.as_view(pattern_name="account_request_reauthentication_code", query_string=True)
to_dashboard = RedirectView.as_view(url="/app/")

urlpatterns = [
    path("login/code/", SignInView.as_view(), name="account_request_login_code"),
    path("login/code/confirm/", explaining_the_end(CodeView.as_view()), name="account_confirm_login_code"),
    path(
        "confirm-email/",
        explaining_the_end(CodeForOtherAccountView.as_view()),
        name="account_email_verification_sent",
    ),
    path("logout/", views.logout, name="account_logout"),
    path("inactive/", views.account_inactive, name="account_inactive"),
    path("reauthenticate/code/", NewCodeView.as_view(), name="account_request_reauthentication_code"),
    path(
        "reauthenticate/code/confirm/",
        explaining_the_end(CodeForChangeView.as_view()),
        name="account_confirm_reauthentication_code",
    ),
    path("3rdparty/login/cancelled/", other_accounts.login_cancelled, name="socialaccount_login_cancelled"),
    path("3rdparty/login/error/", other_accounts.login_error, name="socialaccount_login_error"),
    path("3rdparty/signup/", other_accounts.signup, name="socialaccount_signup"),
    # The library requires these names.
    path("login/", to_sign_in, name="account_login"),
    path("signup/", to_sign_in, name="account_signup"),
    path("password/reset/", to_sign_in, name="account_reset_password"),
    path("reauthenticate/", to_new_code, name="account_reauthenticate"),
    path("email/", to_dashboard, name="account_email"),
    path("3rdparty/", to_dashboard, name="socialaccount_connections"),
    *build_provider_urlpatterns(),
]
