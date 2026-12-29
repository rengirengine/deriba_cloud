"""The web pages. The other modules contain the APIs."""

import asyncio
import base64
import hashlib
import mimetypes
import re
from collections.abc import AsyncIterator
from pathlib import Path

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.db import connection
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.views import defaults
from django.views.decorators.cache import never_cache

from . import messages, payment, profile, tenancy
from .models import Activity, Company

# Next.js writes inline styles into the pages. Only the page for payments loads scripts from another host.
POLICY = (
    "default-src 'self'; script-src 'self' {}; style-src 'self' 'unsafe-inline' {}; img-src 'self' data: {}; frame-src 'self' {}; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
BYTES_OF_A_CHUNK = 1 << 16
INLINE_SCRIPT = re.compile(rb"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", re.DOTALL)


def health(request: HttpRequest) -> HttpResponse:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


def _send(file: Path, cache: str, status: int = 200, *, has_payments: bool = False) -> HttpResponse:
    content = file.read_bytes()
    kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
    headers = {"Cache-Control": cache, "Content-Type": f"{kind}; charset=utf-8" if kind.startswith("text/") else kind}
    if kind == "text/html":
        # The pages contain a few inline scripts, which the policy allows by their hashes.
        scripts = sorted(
            f"'sha256-{base64.b64encode(hashlib.sha256(script).digest()).decode()}'"
            for script in set(INLINE_SCRIPT.findall(content))
        )
        looks = form = ""
        if has_payments:
            # Paddle does not document the hosts of its checkout. Test a payment after each change here.
            sandbox = "sandbox-" if payment.is_sandbox() else ""
            looks, form = f"https://{sandbox}cdn.paddle.com", f"https://{sandbox}buy.paddle.com"
            scripts.append("https://cdn.paddle.com")
            # The checkout opens additional windows, for example for PayPal, which must be able to access it.
            headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
        headers["Content-Security-Policy"] = POLICY.format(" ".join(scripts), looks, looks, form)
    return HttpResponse(content, status=status, headers=headers)


def page(request: HttpRequest, path: str) -> HttpResponse:
    """Serves the files that `npm run build` creates in web/. The URL pattern prevents access to other folders."""
    is_private = path.startswith(("app/", "card/"))
    if is_private and not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    file = settings.WEB_DIRECTORY / path
    if file.is_dir():
        file /= "index.html"
    if not file.is_file():
        raise Http404("This page does not exist. If you are developing, run `npm run build` in web/.")
    if is_private:
        # The page needs this cookie for its first request.
        get_token(request)
    has_payments = settings.IS_BILLING_ON and file == settings.WEB_DIRECTORY / "buy" / "index.html"
    return _send(file, "no-store" if is_private else "no-cache", has_payments=has_payments)


def not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    if request.path.startswith(("/app/", "/card/")) and request.user.is_authenticated:
        # People who are signed in stay in the dashboard.
        response = render(request, "not_found.html", status=404)
        response.headers["Cache-Control"] = "no-store"
        return response
    file = settings.WEB_DIRECTORY / "404.html"
    return _send(file, "no-store", 404) if file.is_file() else defaults.page_not_found(request, exception)


class Download(FileResponse):
    """Reads the file in small parts. Under ASGI, Django would first load the complete file into the
    memory, and a few downloads at the same time could then stop the server."""

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while chunk := await asyncio.to_thread(self.file_to_stream.read, BYTES_OF_A_CHUNK):
            yield chunk


def download(request: HttpRequest, name: str) -> HttpResponse | FileResponse:
    """Serves the package and the app, or an explanation before the first release."""
    path = settings.DOWNLOADS_DIRECTORY / name
    if not path.is_file():
        return render(request, "no_download.html", {"name": name}, status=404)
    return Download(path.open("rb"), as_attachment=True, content_type="application/octet-stream")


def join_page(request: HttpRequest, code: str) -> HttpResponse:
    """Explains how to connect a Mac. The page is public, so it does not reveal whether the code is valid."""
    if not code.replace("-", "").isalnum() or len(code) > 40:
        raise Http404
    link = f"{settings.PUBLIC_URL}/join/{code}"
    return render(request, "join.html", {"link": link, "has_package": profile.has_package()})


@never_cache
def tickets_page(request: HttpRequest, question: str) -> HttpResponse:
    """Confirms the e-mail address for tickets. This requires a click on the page, because some mail programs
    open links automatically."""
    asked = messages.read_question(question)
    if asked is None:
        return render(request, "tickets_invalid.html", {"days": messages.DAYS_FOR_AN_ANSWER}, status=404)
    company_id, email = asked
    with tenancy.of_companies([company_id]):
        company = Company.objects.filter(id=company_id).first()
        if company is None or email not in (company.asked_ticket_email, company.ticket_email):
            return render(request, "tickets_invalid.html", {"days": messages.DAYS_FOR_AN_ANSWER}, status=404)
        if request.method == "POST" and company.asked_ticket_email == email:
            company.ticket_email, company.asked_ticket_email = email, ""
            company.save(update_fields=["ticket_email", "asked_ticket_email"])
            Activity.objects.create(
                company=company, person=email, text="Confirmed that Deriba may send tickets to this address."
            )
        page = {"company": company.name, "email": email, "is_done": company.ticket_email == email}
    return render(request, "tickets.html", page)
