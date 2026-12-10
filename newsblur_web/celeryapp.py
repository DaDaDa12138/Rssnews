from __future__ import absolute_import, unicode_literals

import logging
import os
import threading

from celery import Celery, signals
from celery.beat import Service
from celery.worker.components import Beat as BeatBootstep
from django.apps import apps

# set the default Django settings module for the 'celery' program.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "newsblur_web.settings")

app = Celery("newsblur_web")

# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
# - namespace='CELERY' means all celery-related configuration keys
#   should have a `CELERY_` prefix.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Load task modules from all registered Django app configs.
app.autodiscover_tasks(lambda: [n.name for n in apps.get_app_configs()])

BEAT_RESTART_DELAY = 5.0
BEAT_MAX_INTERVAL = 1

logger = logging.getLogger("celery.beat")


class EmbeddedBeatThread(threading.Thread):
    """Run the beat scheduler in a daemon thread of the worker process.

    Celery's own embedded beat (celery.beat.EmbeddedService without thread=True)
    starts a second interpreter, which imports Django a second time and costs
    about 110MB of resident memory for a timer that only pushes three task names
    into Redis every minute. See newsblur_web/supervisor.py, which starts the
    worker with -B.

    Service.start() only catches KeyboardInterrupt and SystemExit, so one
    transient error inside scheduler.tick() would end periodic tasks for good.
    The loop below rebuilds the Service instead of letting the thread die.
    """

    def __init__(self, app, **service_kwargs):
        super().__init__(name="Beat", daemon=True)
        self.app = app
        self.service_kwargs = service_kwargs
        self.service = None
        self.stopping = threading.Event()

    def run(self):
        self.app.set_current()
        while not self.stopping.is_set():
            self.service = Service(self.app, **self.service_kwargs)
            try:
                self.service.start()
                break
            except Exception:
                logger.exception("beat loop failed, restarting in %.0fs", BEAT_RESTART_DELAY)
                self.stopping.wait(BEAT_RESTART_DELAY)
        self.service = None

    def stop(self):
        self.stopping.set()
        if self.service is not None:
            self.service.stop(wait=True)


def _create_embedded_beat(bootstep, worker):
    """Replace celery.worker.components.Beat.create, which forks a process."""
    return EmbeddedBeatThread(
        worker.app,
        max_interval=BEAT_MAX_INTERVAL,
        schedule_filename=worker.schedule_filename,
        scheduler_cls=worker.scheduler,
    )


BeatBootstep.create = _create_embedded_beat


_ai_heartbeat_started = False


def _write_ai_heartbeat():
    """Refresh the idle marker without disturbing a running digest."""
    import time

    import redis
    from django.conf import settings

    client = redis.Redis(connection_pool=settings.REDIS_POOL)
    key = settings.AI_WORKER_HEARTBEAT_KEY
    current = client.get(key)
    if isinstance(current, bytes):
        current = current.decode("utf-8", "ignore")
    if current and current.startswith("busy"):
        return
    client.set(key, "idle:%s" % time.time(), ex=180)


def _ai_heartbeat_loop():
    import time

    while True:
        try:
            _write_ai_heartbeat()
        except Exception:  # noqa: BLE001
            logger.debug("could not refresh the AI worker heartbeat", exc_info=True)
        time.sleep(45)


@__import__("celery.signals", fromlist=["worker_ready"]).worker_ready.connect
def mark_ai_worker_ready(sender=None, **kwargs):
    """Give /_health/ai a fresh heartbeat as soon as the AI worker boots.

    worker_ready fires once, so a single write would expire after 180 s and
    turn a healthy idle worker red. A daemon thread refreshes the marker every
    45 s; the digest runner still owns it while a digest is busy.
    """
    global _ai_heartbeat_started
    hostname = getattr(sender, "hostname", "") or ""
    if "ai@" not in hostname:
        return
    try:
        _write_ai_heartbeat()
    except Exception:  # noqa: BLE001
        logger.debug("could not mark the AI worker ready", exc_info=True)
    if not _ai_heartbeat_started:
        _ai_heartbeat_started = True
        threading.Thread(
            target=_ai_heartbeat_loop, name="ai-heartbeat", daemon=True
        ).start()


@signals.heartbeat_sent.connect
def refresh_ai_worker_heartbeat(sender=None, **kwargs):
    """Keep the AI worker heartbeat fresh while it sits idle.

    worker_ready fires once. The key has a 180 s TTL, so an idle AI worker used
    to turn /_health/ai red three minutes after every deploy even though the
    process was healthy. The digest runner owns the key while it is busy; this
    handler only refreshes an idle or missing value.
    """
    hostname = getattr(sender, "hostname", "") or ""
    if "ai@" not in hostname:
        return
    try:
        import time

        import redis
        from django.conf import settings

        client = redis.Redis(connection_pool=settings.REDIS_POOL)
        key = settings.AI_WORKER_HEARTBEAT_KEY
        current = client.get(key)
        if isinstance(current, bytes):
            current = current.decode("utf-8", "ignore")
        if current and current.startswith("busy"):
            return
        client.set(key, "idle:%s" % time.time(), ex=180)
    except Exception:  # noqa: BLE001
        logger.debug("could not refresh the AI worker heartbeat", exc_info=True)


@app.on_after_finalize.connect
def setup_periodic_tasks(sender, **kwargs):
    """Import task modules after Celery is fully configured."""
    if sender.conf.imports:
        for module_name in sender.conf.imports:
            try:
                __import__(module_name)
            except ImportError as e:
                print(f"Failed to import {module_name}: {e}")
