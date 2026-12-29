"""Keeps the contents of messages and the codes of links out of the log."""

import logging
import re

# Procrastinate logs a job as name[number](all arguments). Messages are arguments.
ARGUMENTS = re.compile(r"(\w+\[\d+\])\(.*\)", re.DOTALL)
# Django logs the address of each page that does not exist, such as a link with one character too many.
CODES = re.compile(r"(/(?:join|tickets|card)/).*", re.DOTALL)


class WithoutArguments(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith("procrastinate"):
            record.msg, record.args = ARGUMENTS.sub(r"\1", record.getMessage()), None
        return True


class WithoutCodes(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "django.request":
            record.msg, record.args = CODES.sub(r"\1...", record.getMessage()), None
        return True
