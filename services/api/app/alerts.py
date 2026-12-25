"""Mails the people who run UrbanClime when the app or a worker logs an error."""

import logging
import threading
import time
import traceback

from redis.exceptions import RedisError

from app.config import settings
from app.mail import send_mail
from app.rate_limit import redis

QUIET_S = 3600  # the same error again within this time isn't mailed
_seen: dict[str, float] = {}


def _new(kind: str) -> bool:
    try:
        return bool(redis.set(f"alerted:{kind}", 1, nx=True, ex=QUIET_S))
    except RedisError:  # perhaps the very thing that broke
        now = time.monotonic()
        if now - _seen.get(kind, -QUIET_S) < QUIET_S:
            return False
        _seen[kind] = now
        return True


class Mailer(logging.Handler):
    def __init__(self, wait: bool) -> None:
        super().__init__(logging.ERROR)
        self.wait = wait

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == "urbanclime.mail":  # a broken mail server can't mail about itself
            return
        try:
            self._mail(record)
        except Exception:
            self.handleError(record)

    def _mail(self, record: logging.LogRecord) -> None:
        error = record.exc_info[1] if record.exc_info else None
        places = traceback.extract_tb(error.__traceback__) if error else []
        what = f"{type(error).__name__} in {record.name}" if error else record.name
        where = f"{places[-1].filename}:{places[-1].lineno}" if places else ""
        if not _new(f"{what}:{where}:{record.msg}"):
            return
        # An error's own words can hold what a customer typed, so they stay in the log.
        body = "\n".join(
            [
                record.getMessage().split("\n")[0][:200],
                "",
                *(f"{p.filename}:{p.lineno} in {p.name}" for p in places),
                "",
                "The log has the rest. The same error isn't mailed again for an hour.",
            ]
        )
        for address in filter(None, map(str.strip, settings.error_emails_to.split(","))):
            mail = threading.Thread(target=send_mail, args=(address, f"UrbanClime error: {what}", body))
            mail.start()
            if self.wait:
                mail.join()


def watch(wait: bool = False) -> None:
    """`wait` until the mail is sent, where the process may end right after."""
    if settings.error_emails_to:
        logging.getLogger("urbanclime").addHandler(Mailer(wait))
