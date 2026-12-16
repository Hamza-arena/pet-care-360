from datetime import datetime, timezone

from sqlalchemy import select

from ..extensions import db
from ..models import RateLimitBucket


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class DatabaseRateLimiter:
    """A shared database limiter using an atomic insert and a row lock."""

    def __init__(self, window_seconds=1.0, limit=1):
        self.window_seconds = float(window_seconds)
        self.limit = int(limit)

    def _insert_if_missing(self, key, now):
        dialect = db.engine.dialect.name
        values = {
            "limiter_key": key,
            "window_started": now,
            "request_count": 0,
            "updated_at": now,
        }
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert

            statement = insert(RateLimitBucket).values(**values).on_conflict_do_nothing(
                index_elements=[RateLimitBucket.limiter_key]
            )
            db.session.execute(statement)
        elif dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert

            statement = insert(RateLimitBucket).values(**values).on_conflict_do_nothing(
                index_elements=[RateLimitBucket.limiter_key]
            )
            db.session.execute(statement)
        elif db.session.get(RateLimitBucket, key) is None:
            db.session.add(RateLimitBucket(**values))
            db.session.flush()

    def try_acquire(self, key="geocoder", now=None):
        now = _as_utc(now or datetime.now(timezone.utc))
        # End a cache lookup transaction before SQLite acquires its writer lock.
        db.session.rollback()
        try:
            if db.engine.dialect.name == "sqlite":
                db.session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            self._insert_if_missing(key, now)
            bucket = db.session.execute(
                select(RateLimitBucket)
                .where(RateLimitBucket.limiter_key == key)
                .with_for_update()
            ).scalar_one()
            started = _as_utc(bucket.window_started)
            if (now - started).total_seconds() >= self.window_seconds:
                bucket.window_started = now
                bucket.request_count = 1
                allowed = True
            elif bucket.request_count < self.limit:
                bucket.request_count += 1
                allowed = True
            else:
                allowed = False
            bucket.updated_at = now
            db.session.commit()
            return allowed
        except Exception:
            db.session.rollback()
            raise
