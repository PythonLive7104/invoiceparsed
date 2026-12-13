"""One place for "now", so the deprecated `datetime.utcnow()` is not scattered.

Returns a NAIVE UTC datetime, exactly what `datetime.utcnow()` returned. That is
deliberate: every `db.DateTime` column in this schema is naive and holds UTC, and
comparisons throughout the code are between naive values. Making this
timezone-aware would raise "can't compare offset-naive and offset-aware" on the
first comparison with a stored value. Moving the whole schema to aware datetimes
is a separate migration, not a side effect of silencing a warning.
"""
from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
