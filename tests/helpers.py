"""Duas réplicas reais (gunicorn) e um leitor de SSE para os testes distribuídos."""
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_replica(name, **env):
    port = free_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "gunicorn", "-c", "gunicorn.conf.py"],
        cwd=ROOT,
        env={**os.environ, "PORT": str(port), "INSTANCE_NAME": name, **env},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            if requests.get(f"{url}/readyz", timeout=1).ok:
                return process, url
        except requests.RequestException:
            time.sleep(0.1)
    process.kill()
    raise RuntimeError("a réplica não subiu")


class EventStream:
    """Lê um stream SSE em segundo plano."""

    def __init__(self, url, **kwargs):
        self.response = requests.get(url, stream=True, timeout=30, **kwargs)
        self.response.raise_for_status()
        self.events = queue.Queue()
        self.closed = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        event = {}
        try:
            for line in self.response.iter_lines(chunk_size=1, decode_unicode=True):
                if not line:
                    if "event" in event:
                        self.events.put(event)
                    event = {}
                elif not line.startswith(":"):
                    field, _, value = line.partition(": ")
                    event[field] = json.loads(value) if field == "data" else value
        except Exception:  # conexão fechada pelo teste
            pass
        finally:
            self.closed.set()

    def next(self, kind, timeout=5):
        """Próximo evento do tipo pedido."""
        deadline = time.time() + timeout
        while True:
            event = self.events.get(timeout=max(deadline - time.time(), 0.01))
            if event["event"] == kind:
                return event

    def drain(self, seconds):
        time.sleep(seconds)
        events = []
        while not self.events.empty():
            events.append(self.events.get())
        return events

    def close(self):
        self.response.close()
