"""The configuration profile of a company for Jamf, Intune, Iru, Mosyle and Fleet.

deriba_cli/contrib/macos/package/example.mobileconfig explains the settings of the profile.
"""

import plistlib
import uuid

from django.conf import settings

from .models import Company


def has_package() -> bool:
    """The package exists only after a release (docs/RUNNING.md)."""
    return (settings.DOWNLOADS_DIRECTORY / "Deriba.pkg").is_file()


def make(company: Company, link: str) -> bytes:
    """Creates the profile. Its identifiers stay the same for a company, so a new profile replaces the old one."""

    def payload(kind: str, name: str, **settings: object) -> dict[str, object]:
        identifier = f"org.deriba.company.{name}"
        number = uuid.uuid5(uuid.NAMESPACE_DNS, f"{company.id}.{identifier}")
        return {
            "PayloadType": kind,
            "PayloadVersion": 1,
            "PayloadIdentifier": identifier,
            "PayloadUUID": str(number).upper(),
        } | settings

    rules = {"RepairLevel": company.level, "CompanyLink": link, "AgentTasks": company.agent_tasks}
    if company.agent_folder:
        rules["AgentFolder"] = company.agent_folder
    messages = {"BundleIdentifier": "org.deriba.notifier", "NotificationsEnabled": True, "AlertType": 1}
    content = [
        payload("org.deriba", "settings", **rules),
        payload("com.apple.notificationsettings", "notifications", NotificationSettings=[messages]),
        payload(
            "com.apple.servicemanagement", "background", Rules=[{"RuleType": "LabelPrefix", "RuleValue": "org.deriba."}]
        ),
    ]
    whole = payload(
        "Configuration",
        "all",
        PayloadScope="System",
        PayloadDisplayName="Deriba",
        PayloadOrganization=company.name,
        PayloadContent=content,
    )
    return plistlib.dumps(whole)
