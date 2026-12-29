"""The health check of the worker, whose failure would otherwise stay unnoticed."""

from datetime import timedelta

from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateEvent

from . import jobs

LONGEST_TIME_WITHOUT_A_LOOK = timedelta(minutes=5)


def worker(request: HttpRequest) -> HttpResponse:
    """For an external monitoring service. Do not use it as the probe of the server, because the pages do
    not need the worker."""
    looks = ProcrastinateEvent.objects.filter(job__task_name=jobs.look_for_silence.name, type="succeeded")
    if looks.filter(at__gt=timezone.now() - LONGEST_TIME_WITHOUT_A_LOOK).exists():
        return HttpResponse("ok", content_type="text/plain")
    minutes = LONGEST_TIME_WITHOUT_A_LOOK // timedelta(minutes=1)
    text = f"The worker has not completed its regular check in the last {minutes} minutes."
    return HttpResponse(text, status=503, content_type="text/plain")
