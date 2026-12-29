from allauth.account.decorators import secure_admin_login
from django.contrib import admin
from django.urls import include, path, re_path

from fleet import health, llm, payment, views
from fleet.api import api as dashboard
from fleet.contact import api as macs
from fleet.models import LLMService

# Operators of the server sign in with a code too.
admin.site.login = secure_admin_login(admin.site.login)

urlpatterns = [
    path("health", views.health),
    path("health/worker", health.worker),
    path("mac/claude/v1/messages", llm.for_mac, {"service": LLMService.CLAUDE}),
    path("mac/chatgpt/v1/responses", llm.for_mac, {"service": LLMService.CHATGPT}),
    path("mac/", macs.urls),
    path("api/", dashboard.urls),
    path("accounts/", include("deriba.accounts")),
    path("admin/", admin.site.urls),
    path("paddle", payment.webhook),
    path("join/<str:code>", views.join_page),
    path("tickets/<str:question>", views.tickets_page),
    # One page for all cards. It reads the ID from the address.
    re_path(r"^card/[0-9a-f-]{36}$", views.page, {"path": "card/"}),
    re_path(r"^downloads/(?P<name>Deriba\.(?:pkg|dmg))$", views.download),
    # Wrong addresses below /api/ and /mac/ must return an error instead of a page.
    re_path(r"^(?!api/|mac/)(?P<path>(?:[a-z0-9-]+/)*(?:[^/]+\.\w+)?)$", views.page),
]
handler404 = views.not_found
