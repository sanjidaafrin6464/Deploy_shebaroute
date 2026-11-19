"""Short-lived, unguessable speech job handles; audio copies are always removed."""
import secrets
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


class SpeechJobs:
    def __init__(self, run, capacity=4, ttl=1800):
        self.run, self.ttl = run, ttl
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech")
        self.capacity = threading.BoundedSemaphore(capacity)
        self.lock = threading.Lock()
        self.items = {}

    def start(self, source):
        if not self.capacity.acquire(blocking=False):
            return {"error": {"code": "busy", "message": "Speech translation is busy. Please try again shortly."}, "status_code": 429}
        folder = None
        try:
            folder = tempfile.TemporaryDirectory(prefix="shebaroute-job-")
            target = Path(folder.name) / ("voice" + Path(source).suffix)
            shutil.copyfile(source, target)
            identity = secrets.token_hex(24)
            with self.lock:
                now = time.monotonic()
                self.items = {k: v for k, v in self.items.items()
                              if v["status"] in ("queued", "running") or now - v["updated"] < self.ttl}
                self.items[identity] = {"status": "queued", "updated": now}
            self.pool.submit(self._work, identity, str(target), folder)
            return {"job_id": identity, "status": "queued"}
        except Exception:
            if folder:
                folder.cleanup()
            self.capacity.release()
            raise

    def _work(self, identity, path, folder):
        try:
            with self.lock:
                self.items[identity].update(status="running", updated=time.monotonic())
            result = self.run(path)
            with self.lock:
                self.items[identity] = {"status": "failed" if "error" in result else "completed",
                                        "result": result, "updated": time.monotonic()}
        except Exception:
            with self.lock:
                self.items[identity] = {"status": "failed", "updated": time.monotonic(),
                    "result": {"error": {"code": "speech_failed", "message": "Speech translation failed. Please record again."}, "status_code": 503}}
        finally:
            folder.cleanup()
            self.capacity.release()

    def status(self, identity):
        with self.lock:
            item = self.items.get(identity)
            if not item or (item["status"] not in ("queued", "running") and time.monotonic() - item["updated"] >= self.ttl):
                self.items.pop(identity, None)
                return {"status": "expired", "error": {"code": "job_expired", "message": "Recording job expired or the Space restarted. Please record again."}, "status_code": 410}
            return {k: v for k, v in item.items() if k != "updated"}
