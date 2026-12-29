"""The admin pages for the operators of the server. They do not show measurements of companies."""

from django.contrib import admin
from unfold.admin import ModelAdmin

from .models import Company, User


@admin.register(User)
class UserAdmin(ModelAdmin):
    list_display = ["email", "name", "is_staff", "is_active", "date_joined"]
    search_fields = ["email", "name"]
    fields = ["email", "name", "is_active", "is_staff", "is_superuser", "date_joined", "last_login"]
    readonly_fields = ["date_joined", "last_login"]
    ordering = ["email"]

    def has_delete_permission(self, request: object, obj: object = None) -> bool:
        """The database refuses to delete members of a company, which these pages cannot access. People delete
        their own accounts, and is_active blocks them."""
        return False


@admin.register(Company)
class CompanyAdmin(ModelAdmin):
    """Lists the companies. The database allows this only through middleware.py."""

    list_display = ["name", "created_at", "level", "monthly_limit_cents"]
    fields = ["name", "created_at", "time_zone", "monthly_limit_cents"]
    readonly_fields = ["created_at", "name", "time_zone"]
    search_fields = ["name"]

    def has_add_permission(self, request: object) -> bool:
        return False

    def has_delete_permission(self, request: object, obj: object = None) -> bool:
        return False
