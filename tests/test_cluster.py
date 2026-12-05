"""Carga contra uma implantação já no ar: CHAT_URL=http://... python -m pytest tests/test_cluster.py"""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

URL = os.getenv("CHAT_URL")
HISTORY = int(os.getenv("CHAT_HISTORY_SIZE", "100"))  # igual ao ConfigMap

pytestmark = pytest.mark.skipif(not URL, reason="defina CHAT_URL")


def test_load_on_deployment():
    room = requests.post(f"{URL}/rooms", json={"name": "carga"}, timeout=10).json()["id"]
    total = 3 * HISTORY

    def send(i):
        return requests.post(f"{URL}/rooms/{room}/messages",
                             json={"user": "u", "text": str(i)}, timeout=30)

    with ThreadPoolExecutor(max_workers=30) as pool:
        responses = list(pool.map(send, range(total)))

    created = sorted(r.json()["seq"] for r in responses if r.status_code == 201)
    stored = requests.get(f"{URL}/rooms/{room}/messages", timeout=10).json()["messages"]
    replicas = {r.headers["X-Instance"] for r in responses}
    print("réplicas que atenderam:", sorted(replicas))
    assert created == list(range(1, total + 1))
    assert [m["seq"] for m in stored] == created[-HISTORY:]
    assert len(replicas) >= 2
