"""The database tables. Each row of a company contains its ID, and the row-level security limits all
queries to the current company (tenancy.py)."""

import secrets
import uuid

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.db.models import Q
from django.utils import timezone


class UserManager(BaseUserManager["User"]):
    def create_user(self, email: str, password: str | None = None, **fields: object) -> "User":
        user = self.model(email=self.normalize_email(email).lower(), **fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **fields: object) -> "User":
        return self.create_user(email, password, is_staff=True, is_superuser=True, **fields)


class User(AbstractBaseUser, PermissionsMixin):
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=100, blank=True)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    date_joined = models.DateTimeField(default=timezone.now)
    # For the limit in limits.py.
    created_companies = models.PositiveIntegerField(default=0)
    # The e-mails to people without an account that this person caused on that day (limits.py).
    mails_day = models.DateField(null=True, blank=True)
    mails_today = models.PositiveIntegerField(default=0)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    objects = UserManager()

    def __str__(self) -> str:
        return self.email

    @property
    def short_name(self) -> str:
        """The first name, or the part of the e-mail address before the @ sign."""
        return self.name.split(" ")[0] if self.name else self.email.split("@")[0].capitalize()


class Level(models.TextChoices):
    ADVISE = "advise"
    ASK = "ask"
    ALONE = "alone"


class AgentTasks(models.TextChoices):
    """The permission for Claude Code and Codex in the configuration profile of a company."""

    NEVER = "never"
    LOOK = "look"
    CHANGE = "change"


class LLMService(models.TextChoices):
    """The services that answer questions with the API key of a company."""

    CLAUDE = "claude", "Claude"
    CHATGPT = "chatgpt", "ChatGPT"


def new_secret() -> bytes:
    return secrets.token_bytes(32)


class Company(models.Model):
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(default=timezone.now)
    level = models.CharField(max_length=10, choices=Level, default=Level.ALONE)
    time_zone = models.CharField(max_length=64, default="UTC")
    # The key for the digests of the public addresses of this company.
    network_secret = models.BinaryField(default=new_secret)
    # Encrypted (secret_text.py).
    slack_webhook = models.TextField(blank=True)
    teams_webhook = models.TextField(blank=True)
    ticket_email = models.EmailField(blank=True)
    # An address whose owner has not confirmed it yet.
    asked_ticket_email = models.EmailField(blank=True)
    llm_key = models.TextField(blank=True)
    # The service that issued the key. It has no meaning without a key.
    llm_service = models.CharField(
        max_length=10, choices=LLMService, default=LLMService.CLAUDE, db_default=LLMService.CLAUDE
    )
    monthly_limit_cents = models.PositiveIntegerField(default=2000)
    last_morning = models.DateField(null=True, blank=True)
    agent_tasks = models.CharField(
        max_length=10, choices=AgentTasks, default=AgentTasks.NEVER, db_default=AgentTasks.NEVER
    )
    agent_folder = models.CharField(max_length=200, blank=True, db_default="")
    # The ID of the Paddle transaction that an owner has started, or an empty text (payment.py).
    open_payment = models.CharField(max_length=60, blank=True, db_default="")
    # The time when the company exceeded the number of its seats (plans.py).
    above_plan_since = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "companies"

    def __str__(self) -> str:
        return self.name


class OfCompany(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE)

    class Meta:
        abstract = True


class Role(models.TextChoices):
    """The roles, from the lowest to the highest. Each one includes the permissions of the lower ones
    (roles.py)."""

    VIEWER = "viewer", "Viewer"
    HELPER = "helper", "Help desk"
    ADMIN = "admin", "Administrator"
    OWNER = "owner", "Owner"


class Membership(OfCompany):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    role = models.CharField(max_length=10, choices=Role)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "user"], name="one_membership")]

    def __str__(self) -> str:
        return f"{self.user} at {self.company}"


class Invitation(OfCompany):
    """An invitation that the person has not accepted yet."""

    email = models.EmailField()
    role = models.CharField(max_length=10, choices=Role)
    # The invited person sees this address, because anybody can create a company with a familiar name.
    inviter = models.EmailField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "email"], name="one_invitation")]

    def __str__(self) -> str:
        return self.email


class Activity(OfCompany):
    """An entry in the activity log: one sentence without secrets and without the text of questions.
    Entries are kept for a year."""

    at = models.DateTimeField(default=timezone.now)
    # Stored as an address, because the person can leave the company.
    person = models.EmailField()
    text = models.TextField()

    class Meta:
        verbose_name_plural = "activities"
        indexes = [models.Index(fields=["company", "at"])]

    def __str__(self) -> str:
        return self.text


class Subscription(OfCompany):
    """The paid seats of a company, as described by the latest event from Paddle (payment.py)."""

    # The IDs of the subscription and the customer at Paddle.
    paddle_id = models.CharField(max_length=60, unique=True)
    customer = models.CharField(max_length=60)
    seats = models.PositiveIntegerField(db_default=0)
    # active, trialing, past_due, paused or canceled.
    status = models.CharField(max_length=20)
    renews_at = models.DateTimeField(null=True, blank=True)
    # The end of a canceled subscription.
    ends_at = models.DateTimeField(null=True, blank=True)
    # The time of the latest event. Older events can arrive later and are ignored.
    told_at = models.DateTimeField()

    def __str__(self) -> str:
        return f"{self.seats} seats of {self.company}"


class AlphaEnd(models.Model):
    """The end of the alpha for all companies (manage.py end_alpha). The table is empty until somebody has
    announced it."""

    at = models.DateTimeField()

    def __str__(self) -> str:
        return f"{self.at}"


class License(models.Model):
    """A personal license. The database allows access only with the payment or the e-mail address."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    # The transaction ID at Paddle, or a generated ID for a license without a payment.
    payment = models.CharField(max_length=60, unique=True)
    # Empty if the refund arrived before the payment.
    email = models.EmailField(max_length=320, blank=True)
    issued = models.DateField()
    sent_at = models.DateTimeField(null=True, blank=True)
    # Apps check licenses offline, so a refunded license stays valid. The server does not send it again.
    refunded_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.email


def new_code() -> str:
    # Excludes characters that look similar, because people type the code.
    return "-".join("".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(4)) for _ in range(4))


class JoinCode(OfCompany):
    """A code can add Macs to a company. It does not give access to data, and administrators can replace
    it."""

    code = models.CharField(max_length=19, default=new_code)
    digest = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.code


class Place(OfCompany):
    """A location: the public address that several Macs share, such as an office or a home."""

    class Kind(models.TextChoices):
        UNKNOWN = "unknown"
        OFFICE = "office"
        HOME = "home"

    network = models.CharField(max_length=64)
    name = models.CharField(max_length=60, blank=True)
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.UNKNOWN)
    created_at = models.DateTimeField(default=timezone.now)
    # The office that this new address may belong to, until it is certain (cards.move_offices).
    follows = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL)
    # The last automatic question to a language model from this location (llm.py).
    llm_asked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "network"], name="one_place_per_network")]

    def __str__(self) -> str:
        return self.name or self.network[:8]


class MacsInPlan(models.Manager["Mac"]):
    """The Macs with a seat."""

    def get_queryset(self) -> models.QuerySet["Mac"]:
        return super().get_queryset().filter(removed_at=None, is_outside_plan=False)


class Mac(OfCompany):
    # A digest of the hardware ID, which stays the same after a new installation.
    machine = models.CharField(max_length=64)
    token_digest = models.CharField(max_length=64, unique=True)
    # The token before another computer joined with the ID of this Mac. If the join was not proven,
    # token_replaced_at is set. When the old token is used again, the other computer was not this Mac
    # (contact.py).
    earlier_token_digest = models.CharField(max_length=64, blank=True, db_index=True)
    token_replaced_at = models.DateTimeField(null=True, blank=True)
    name = models.CharField(max_length=100)
    person = models.CharField(max_length=100, blank=True)
    model = models.CharField(max_length=60, blank=True)
    os_version = models.CharField(max_length=30, blank=True)
    deriba_version = models.CharField(max_length=40, blank=True)
    # Nobody uses this Mac directly, so administrators receive a notification when it is offline.
    is_server = models.BooleanField(default=False)
    # MacBooks also leave the office, so they never count as servers.
    is_portable = models.BooleanField(default=False)
    is_virtual = models.BooleanField(default=False)
    place = models.ForeignKey(Place, null=True, blank=True, on_delete=models.SET_NULL)
    # The last named office of this Mac. Its restrictions stay in force if the office receives a new
    # address.
    last_office = models.ForeignKey(Place, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    joined_at = models.DateTimeField(default=timezone.now)
    last_contact_at = models.DateTimeField(default=timezone.now)
    last_sign = models.CharField(max_length=20, blank=True)
    # The current problem, or empty texts.
    cause = models.CharField(max_length=40, blank=True)
    offered_repair = models.CharField(max_length=40, blank=True)
    problem_since = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    # The number of requests to a language model on that day (llm.py).
    llm_day = models.DateField(null=True, blank=True)
    llm_requests = models.PositiveIntegerField(default=0)
    # The number of minutes, problems and repairs that this Mac sent on that day (contact.py).
    rows_day = models.DateField(null=True, blank=True)
    rows_today = models.PositiveIntegerField(default=0, db_default=0)
    # The tasks that the user or the configuration profile allows, such as "claude codex" and "look"
    # (tasks.py).
    agents = models.CharField(max_length=20, blank=True)
    agent_level = models.CharField(max_length=10, blank=True)
    agents_seen_at = models.DateTimeField(null=True, blank=True)
    # The Mac does not have a seat. It still repairs itself, but the dashboard displays only its name
    # (plans.py).
    is_outside_plan = models.BooleanField(default=False, db_default=False)

    objects = models.Manager()
    in_plan = MacsInPlan()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "machine"], name="one_row_per_mac")]
        indexes = [models.Index(fields=["company", "last_contact_at"])]

    def __str__(self) -> str:
        return self.name


class Problem(OfCompany):
    """A problem that a Mac measured. For Macs at home, only the day is stored."""

    mac = models.ForeignKey(Mac, on_delete=models.CASCADE)
    place = models.ForeignKey(Place, null=True, blank=True, on_delete=models.SET_NULL)
    key = models.CharField(max_length=80)
    cause = models.CharField(max_length=40)
    day = models.DateField()
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["mac", "key"], name="one_row_per_problem")]
        indexes = [models.Index(fields=["company", "day"])]

    def __str__(self) -> str:
        return f"{self.cause} on {self.mac}"


class Repair(OfCompany):
    """A manual or automatic repair on a Mac."""

    mac = models.ForeignKey(Mac, on_delete=models.CASCADE)
    record = models.CharField(max_length=80)
    repair = models.CharField(max_length=40)
    # alone (automatic), asked (by the user of the Mac) or company.
    origin = models.CharField(max_length=10)
    state = models.CharField(max_length=20)
    at = models.DateTimeField()
    # True for repairs at home. Their time is noon of the day.
    is_private = models.BooleanField(default=False)
    seconds = models.PositiveIntegerField(default=0)
    # The change is no longer in effect, or the Mac cannot undo it.
    has_ended = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["mac", "record"], name="one_row_per_repair")]
        indexes = [models.Index(fields=["company", "at"])]

    def __str__(self) -> str:
        return f"{self.repair} on {self.mac}"


class Card(OfCompany):
    """A problem that requires an action. words.py creates its sentences."""

    class Kind(models.TextChoices):
        PROBLEM = "problem"
        OFFLINE = "offline"
        SILENT = "silent"
        NAME_PLACE = "name_place"
        NEW_MACS = "new_macs"
        ALONE = "alone"

    class State(models.TextChoices):
        OPEN = "open"
        WORKING = "working"
        DONE = "done"
        NOT_DONE = "not_done"
        UNDONE = "undone"
        DECLINED = "declined"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    kind = models.CharField(max_length=20, choices=Kind)
    # At most one open card has the same key.
    key = models.CharField(max_length=120)
    place = models.ForeignKey(Place, null=True, blank=True, on_delete=models.SET_NULL)
    cause = models.CharField(max_length=40, blank=True)
    repair = models.CharField(max_length=40, blank=True)
    state = models.CharField(max_length=10, choices=State, default=State.OPEN)
    # Values for one kind of card, such as the Macs of an offline office.
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    answered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "key"], condition=Q(ended_at=None), name="one_open_card_per_key")
        ]
        indexes = [models.Index(fields=["company", "ended_at", "created_at"])]

    def __str__(self) -> str:
        return self.key


class CardMac(OfCompany):
    card = models.ForeignKey(Card, on_delete=models.CASCADE, related_name="macs")
    mac = models.ForeignKey(Mac, on_delete=models.CASCADE)
    # has (the problem), gone, working, done, not_needed (the problem ended before the repair), not_done,
    # refused (the Mac did not start the repair), no_answer, undone, or kept (the undo failed).
    state = models.CharField(max_length=10, default="has")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["card", "mac"], name="one_row_per_mac_of_card")]

    def __str__(self) -> str:
        return f"{self.mac}: {self.state}"


class Command(OfCompany):
    """A repair that one Mac should run once before it expires."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    mac = models.ForeignKey(Mac, on_delete=models.CASCADE)
    card = models.ForeignKey(Card, null=True, blank=True, on_delete=models.SET_NULL)
    kind = models.CharField(max_length=10)  # repair or undo
    repair = models.CharField(max_length=40)
    record = models.CharField(max_length=80, blank=True)
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    taken_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    # waiting, taken, done, not_done, undone, refused or expired.
    state = models.CharField(max_length=10, default="waiting")

    class Meta:
        indexes = [models.Index(fields=["mac", "state"])]

    def __str__(self) -> str:
        return f"{self.kind} {self.repair}"


class Task(OfCompany):
    """A task for Claude Code or Codex on one Mac (tasks.py). LLMs must never create tasks."""

    class Agent(models.TextChoices):
        CLAUDE = "claude", "Claude Code"
        CODEX = "codex", "Codex"

    class State(models.TextChoices):
        WAITING = "waiting"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"
        REFUSED = "refused"
        STOPPED = "stopped"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    mac = models.ForeignKey(Mac, on_delete=models.CASCADE)
    agent = models.CharField(max_length=10, choices=Agent)
    # Empty for changes, because the Mac uses its own copy of the proposal.
    text = models.TextField(blank=True)
    # The task whose proposal this one carries out.
    of = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="changes")
    state = models.CharField(max_length=10, choices=State, default=State.WAITING)
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    asked_at = models.DateTimeField(default=timezone.now)
    # The user of the Mac who received the task. Only this user has the proposal.
    account = models.CharField(max_length=100, blank=True)
    seen_at = models.DateTimeField(null=True, blank=True)
    stopped_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    answer = models.TextField(blank=True)
    proposal = models.TextField(blank=True)
    # The reason why the Mac did not carry out the task, such as not_signed_in.
    reason = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["mac", "asked_at"])]

    def __str__(self) -> str:
        return f"{self.get_agent_display()} on {self.mac}"


class Rule(OfCompany):
    """A permission, a restriction or a pause that a member created."""

    class Kind(models.TextChoices):
        ALONE = "alone"
        NEVER = "never"
        PAUSE = "pause"
        WAKE = "wake"

    kind = models.CharField(max_length=10, choices=Kind)
    repair = models.CharField(max_length=40, blank=True)
    # Rules without a location and without a Mac apply to the whole company.
    place = models.ForeignKey(Place, null=True, blank=True, on_delete=models.CASCADE)
    mac = models.ForeignKey(Mac, null=True, blank=True, on_delete=models.CASCADE)
    until = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now)
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.kind} {self.repair}"


class Message(OfCompany):
    """A sent message. It prevents duplicates."""

    card = models.ForeignKey(Card, null=True, blank=True, on_delete=models.CASCADE)
    kind = models.CharField(max_length=20)
    channel = models.CharField(max_length=10)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["card", "kind", "channel"], name="one_message_per_card")]

    def __str__(self) -> str:
        return f"{self.kind} over {self.channel}"


class Cost(OfCompany):
    """The cost of the answers of Claude and ChatGPT in one month."""

    month = models.DateField()
    microdollars = models.BigIntegerField(default=0)
    # The part of microdollars that is reserved for running requests. Their real cost is much lower.
    reserved_microdollars = models.BigIntegerField(default=0)
    # The owners receive one message per month when the limit is reached.
    limit_told_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "month"], name="one_cost_per_month")]

    def __str__(self) -> str:
        return f"{self.month:%Y-%m}"


class Figure(OfCompany):
    """Anonymous statistics per day, without people, Macs, offices or addresses.

    Metabase reads only this table with its own database role.
    """

    class Kind(models.TextChoices):
        PROBLEM = "problem"
        REPAIR = "repair"
        MACS = "macs"

    day = models.DateField()
    kind = models.CharField(max_length=10, choices=Kind)
    # The cause, the repair or the macOS version.
    name = models.CharField(max_length=40)
    # The location of the problem (office, home, server), or the origin and the result of the repair.
    detail = models.CharField(max_length=40, blank=True)
    number = models.PositiveIntegerField()
    macs = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "day", "kind", "name", "detail"], name="one_figure")]

    def __str__(self) -> str:
        return f"{self.kind} {self.name} on {self.day}"


class Median(models.Aggregate):
    """The usual round-trip time of an hour, also in jobs.keep_measurements."""

    template = "percentile_cont(0.5) WITHIN GROUP (ORDER BY %(expressions)s)"
    output_field = models.FloatField()


class Minute(OfCompany):
    """The measurements of one target in one minute. The table has one partition per day
    (migrations/0002_tenants.py)."""

    pk = models.CompositePrimaryKey("mac_id", "target", "at")
    mac = models.ForeignKey(Mac, on_delete=models.DO_NOTHING, db_constraint=False)
    target = models.CharField(max_length=40)
    at = models.DateTimeField()
    lost_percent = models.FloatField()
    milliseconds = models.FloatField(null=True)

    class Meta:
        managed = False
        db_table = "fleet_minute"

    def __str__(self) -> str:
        return f"{self.target} at {self.at}"


class Hour(OfCompany):
    """The measurements of one target in one hour, which are kept for two years."""

    mac = models.ForeignKey(Mac, on_delete=models.CASCADE)
    target = models.CharField(max_length=40)
    at = models.DateTimeField()
    lost_percent = models.FloatField()
    milliseconds = models.FloatField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["mac", "target", "at"], name="one_row_per_hour")]

    def __str__(self) -> str:
        return f"{self.target} at {self.at}"
