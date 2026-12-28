import hashlib
from http.client import HTTPConnection
import json
from threading import Event, Thread
from time import monotonic, sleep

import pytest

from orq_contracts.journal import RunJournal
from orq_contracts.web_demo import DemoServer, ReferenceDemo


@pytest.fixture
def server(tmp_path):
    demo = ReferenceDemo(tmp_path)
    with DemoServer(demo, 0) as httpd:
        thread = Thread(target=httpd.serve_forever)
        thread.start()
        try:
            yield httpd
        finally:
            httpd.shutdown()
            thread.join()
            demo.wait()


def request(server, method, url, body=None, **headers):
    connection = HTTPConnection(*server.server_address, timeout=5)
    try:
        connection.request(method, url, body, headers)
        response = connection.getresponse()
        content = response.read()
        if response.headers.get_content_type() == "application/json":
            content = json.loads(content)
        return response.status, content
    finally:
        connection.close()


def start(server, **headers):
    return request(server, "POST", "/api/run", b'{"workflow_id":"workflow-reference"}',
                   **{"Content-Type": "application/json", "Origin": server.url, **headers})


def finished_run(server):
    deadline = monotonic() + 25
    while monotonic() < deadline:
        status, payload = request(server, "GET", "/api/run")
        assert status == 200
        if not payload["run"]["active"]:
            run = payload["run"]
            assert run["error"] is None
            assert run["state"] == "succeeded"
            return run
        sleep(0.05)
    pytest.fail("a simulação local não encerrou")


def test_reference_through_http_with_isolated_repeats(server, tmp_path, monkeypatch):
    observe = server.demo._observe
    first_event = Event()
    proceed = Event()

    def observe_and_pause(runner, event):
        observe(runner, event)
        first_event.set()
        assert proceed.wait(10)

    monkeypatch.setattr(server.demo, "_observe", observe_and_pause)
    assert [request(server, "GET", path)[0] for path in ("/", "/style.css", "/app.js")] == [200] * 3
    idle = request(server, "GET", "/api/run")[1]
    assert [task["id"] for task in idle["workflow"]["tasks"]] == ["T1", "T2", "T3", "T4", "T5"]
    assert idle["run"] is None

    try:
        assert start(server)[0] == 202
        assert first_event.wait(10)
        assert start(server)[0] == 409
        in_progress = request(server, "GET", "/api/run")[1]["run"]
        assert in_progress["active"] and in_progress["sequence"] > 0
    finally:
        proceed.set()

    first = finished_run(server)
    assert all(task["state"] == "succeeded" for task in first["tasks"].values())
    assert first["tasks"]["T3"]["attempts"] == [
        {"number": 1, "state": "completed", "verdict": "fail"},
        {"number": 2, "state": "completed", "verdict": "pass"},
    ]
    report = first["result"]["artifact"]
    assert first["result"]["verdict"] == "pass"
    assert report["output_id"] == "final-report"
    assert report["content"]["task_id"] == "T5"

    assert start(server)[0] == 202
    assert finished_run(server) == first
    stores = list(tmp_path.iterdir())
    assert len(stores) == 2
    for store in stores:
        with RunJournal.open(store, "run-reference") as journal:
            assert journal.final_digest["value"] == first["result"]["journal_digest"]
            artifact = journal.directory / "artifacts" / "sha256" / report["digest"]
            content = artifact.read_bytes()
            assert hashlib.sha256(content).hexdigest() == report["digest"]
            assert json.loads(content) == report["content"]


def test_http_rejects_unrecognized_origin_workflow_and_paths(server, tmp_path):
    assert start(server, Origin="http://example.test")[0] == 403
    assert start(server, Host="example.test")[0] == 403
    assert request(server, "POST", "/api/run", b'{"workflow_id":"other"}',
                   Origin=server.url, **{"Content-Type": "application/json"})[0] == 400
    assert request(server, "GET", "/fixtures/v0.1/run-request.json")[0] == 404
    assert request(server, "GET", "/api/run")[1]["run"] is None
    assert not list(tmp_path.iterdir())
