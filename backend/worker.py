"""The background worker process.

    python worker.py              # both queues, documents first
    python worker.py bulk         # only the slow queue

Run as its own container (see docker-compose.yml). Keeping it separate from
the API is the point of F4: a sixty-page statement being read by a model has
no business occupying a thread that is supposed to be answering HTTP.

**Queue order matters.** Listed as `documents bulk`, RQ drains `documents`
first and only looks at `bulk` when the first is empty — so a single invoice
uploaded behind a long statement is still answered in seconds. Running one
worker per queue would be better still on a bigger box; on a 2 GB VPS one
worker that prioritises correctly is the right trade.

The Flask app is built once, here, and handed to every job. Building it
per-job would re-read config, re-create the engine and re-register blueprints
for every document.
"""
import logging
import os
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("worker")


def main() -> int:
    from jobs import QUEUES, queue_url

    url = queue_url()
    if not url:
        logger.error(
            "JOB_QUEUE_URL is not set, so there is no queue to work. The API "
            "will run extractions inline; this process has nothing to do."
        )
        return 1

    try:
        import redis
        from redis import Redis
        from rq import Queue, Worker
    except ImportError:
        logger.error("rq and redis must be installed to run a worker")
        return 1

    class ResilientWorker(Worker):
        """A worker whose command channel survives an idle socket timeout.

        RQ subscribes to a pubsub channel for remote commands (suspend,
        resume, kill-horse). Its exception handler says, in its own words,
        that it exists so the thread can "continue & retry to connect after a
        connection problem the same way the main worker loop indefinitely
        retries" - but it only does that for `ConnectionError`. A
        `TimeoutError`, which is what an idle pubsub socket raises behind a
        container network or a NAT, falls through to `raise` and kills the
        thread.

        The worker itself is unaffected and keeps processing jobs, so this is
        not fatal - but it dumps a traceback that reads like a crash and
        silently costs the deployment its control channel. Treating a timeout
        the way RQ already treats a connection error restores both.
        """

        def _pubsub_exception_handler(self, exc, pubsub, pubsub_thread):
            if isinstance(exc, redis.exceptions.TimeoutError):
                self.log.debug(
                    "pubsub socket went idle; resubscribing: %s", exc
                )
                # Returning rather than raising lets redis-py's thread loop
                # go round again, which reconnects and re-subscribes.
                return
            super()._pubsub_exception_handler(exc, pubsub, pubsub_thread)

    requested = [name for name in sys.argv[1:] if name in QUEUES]
    names = requested or list(QUEUES)

    connection = Redis.from_url(
        url,
        # Long enough to connect, short enough to fail fast if Redis is gone.
        socket_connect_timeout=5,
        # Keeps an idle connection alive through container networking rather
        # than letting it be silently dropped and rediscovered as an error.
        socket_keepalive=True,
        # redis-py pings a connection that has been idle this long and
        # replaces it if it is dead. This is the documented remedy for the
        # pubsub thread above, and it also keeps the main loop's BLPOP honest.
        health_check_interval=30,
        # socket_timeout is deliberately NOT set: RQ's Worker._set_connection
        # raises it to its own connection_timeout (dequeue_timeout + 10, so
        # 415s at the default worker_ttl of 420) and only ever raises it, so
        # anything smaller set here would be overridden without a word.
    )
    # Fail loudly and immediately rather than idling against a dead Redis:
    # a worker that looks healthy and is doing nothing is worse than one that
    # restarts.
    connection.ping()

    # One app for the whole process, passed into each job.
    from app import create_app
    from config import Config

    app = create_app(Config)

    # Anything left in `processing` from a previous life is swept before the
    # first new job is taken. This is the acceptance criterion: no row stays
    # in `processing` after a worker restart.
    from extraction_jobs import sweep_stuck

    with app.app_context():
        swept = sweep_stuck()
        if swept:
            logger.warning("swept %d extraction(s) abandoned by a previous "
                           "worker", swept)

    # Expired originals, for every organization with a retention policy. The
    # on-read trigger covers organizations people are looking at; this covers
    # the ones nobody has opened since the policy took effect.
    from retention import purge_all

    with app.app_context():
        try:
            removed = purge_all()
            if removed:
                logger.info("retention removed originals for %d document(s)", removed)
        except Exception:
            # Housekeeping must never stop the worker from taking work.
            logger.exception("retention purge failed at startup")

    queues = [Queue(name, connection=connection) for name in names]

    worker = ResilientWorker(queues, connection=connection)
    # Reported because a pubsub thread dying on an idle timeout is governed by
    # this value, and it is set in three places that can disagree: here, RQ's
    # _set_connection, and anything in the environment. Printing what the
    # connection ACTUALLY ended up with turns the next such report from a
    # guess into a reading.
    logger.info(
        "worker starting on queues: %s (socket_timeout=%s, health_check=%s)",
        ", ".join(names),
        connection.connection_pool.connection_kwargs.get("socket_timeout"),
        connection.connection_pool.connection_kwargs.get("health_check_interval"),
    )

    worker.work(with_scheduler=True)
    return 0


if __name__ == "__main__":
    # The job function resolves as "extraction_jobs.run_extraction", so the
    # worker's working directory has to be the backend package root. The
    # container sets this; the guard catches a hand-run from the wrong place.
    if not os.path.exists("extraction_jobs.py"):
        logger.error("run this from the backend directory")
        sys.exit(1)
    sys.exit(main())
