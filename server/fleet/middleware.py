"""Gives administrators of the server access to the list of companies on the admin pages."""

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from . import tenancy


class StaffMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        is_administration = request.path.startswith("/admin/fleet/company/")
        if not (is_administration and request.user.is_active and request.user.is_superuser):
            return self.get_response(request)
        with tenancy.of_companies(tenancy.all_company_ids()):
            response = self.get_response(request)
            # Render the template now, because it reads the database and the access ends after this
            # function.
            return response.render() if hasattr(response, "render") and callable(response.render) else response
