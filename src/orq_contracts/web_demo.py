"""Interface loopback para o exemplo de referência, com um worker por vez."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from threading import Lock, Thread

from .projections import RunProjection
from .runner import SequentialRunner
from .simulation_run import create_simulation, read_json


HOST = "127.0.0.1"
WORKFLOW_ID = "workflow-reference"
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "v0.1"
WORKFLOW = FIXTURES / "valid" / "workflow-reference.json"
ASSETS = Path(__file__).with_name("web")
STATIC_ROUTES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
}
LOGGER = logging.getLogger(__name__)


class ReferenceDemo:
    def __init__(self, store_root: Path):
        self.store_root = store_root
        workflow = read_json(WORKFLOW)
        self.workflow = {
            "id": workflow["workflow_id"],
            "tasks": [
                {"id": task["task_id"], "dependencies": task["dependencies"]}
                for task in workflow["tasks"]
            ],
        }
        self._lock = Lock()
        self._run = None
        self._worker = None

    def snapshot(self):
        with self._lock:
            return {"workflow": self.workflow, "run": self._run}

    def start(self):
        with self._lock:
            if self._run and self._run["active"]:
                return False
            self._run = {
                "active": True, "state": "queued", "run_id": None,
                "sequence": 0, "tasks": {}, "result": None, "error": None,
            }
            self._worker = Thread(target=self._execute, name="orq-reference")
            try:
                self._worker.start()
            except RuntimeError:
                self._worker = None
                self._run = None
                raise
            return True

    def wait(self):
        if self._worker:
            self._worker.join()

    def _publish(self, **changes):
        with self._lock:
            self._run = {**self._run, **changes}

    def _observe(self, runner: SequentialRunner, _event: dict):
        projection: RunProjection = runner.projection
        verdicts = {}
        for evaluation in projection.evaluations.values():
            attempt_id = evaluation.request["scope"].get("attempt_id")
            if attempt_id and evaluation.report:
                verdicts[attempt_id] = evaluation.report["verdict"]
        self._publish(
            state=projection.state,
            run_id=projection.id,
            sequence=projection.as_of_global_sequence,
            tasks={
                task.id: {
                    "state": task.state,
                    "attempts": [
                        {
                            "number": projection.attempts[attempt_id].header["attempt_number"],
                            "state": projection.attempts[attempt_id].state,
                            "verdict": verdicts.get(attempt_id),
                        }
                        for attempt_id in task.attempt_ids
                    ],
                }
                for task in projection.tasks.values()
            },
        )

    def _execute(self):
        try:
            store = Path(mkdtemp(prefix="execution-", dir=self.store_root))
            vault = FIXTURES / "vault"
            with create_simulation(
                store,
                workflow=WORKFLOW,
                request=FIXTURES / "run-request.json",
                catalog=FIXTURES / "run-catalog.json",
                policy=FIXTURES / "run-policy.json",
                script=FIXTURES / "valid" / "simulation-script-reference.json",
                knowledge_catalog=vault / "catalog-snapshot.json",
                vault_root=vault,
                on_event=self._observe,
            ) as runner:
                projection = runner.run()
                result = {
                    "journal_digest": runner.journal.final_digest["value"],
                    "verdict": (projection.global_report or {}).get("verdict"),
                    "artifact": None,
                }
                if projection.state == "succeeded":
                    binding = next(
                        binding for binding in projection.published_summary["output_bindings"]
                        if binding["output_id"] == "final-report"
                    )
                    artifact = projection.artifacts[binding["artifact"]["artifact_id"]]
                    result["artifact"] = {
                        "id": artifact["artifact_id"],
                        "output_id": binding["output_id"],
                        "digest": artifact["content_digest"]["value"],
                        "content": json.loads(runner.store.read(artifact["locator"])),
                    }
            self._publish(active=False, result=result)
        except Exception:
            LOGGER.exception("Falha na interface de simulação")
            self._publish(active=False, error="A interface não conseguiu concluir a leitura da simulação. Consulte o terminal.")


class DemoServer(ThreadingHTTPServer):
    # Espere pelos handlers antes de aguardar o worker e remover seu store.
    daemon_threads = False

    def __init__(self, demo: ReferenceDemo, port: int):
        self.demo = demo
        super().__init__((HOST, port), DemoHandler)
        self.authority = f"{HOST}:{self.server_port}"
        self.url = f"http://{self.authority}"


class DemoHandler(BaseHTTPRequestHandler):
    server: DemoServer
    timeout = 3

    def _respond(self, status, content_type, content):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status, payload):
        self._respond(status, "application/json", json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def _allowed_host(self):
        if self.headers.get_all("Host") == [self.server.authority]:
            return True
        self._json(HTTPStatus.FORBIDDEN, {"error": "Use o endereço local exibido no terminal."})
        return False

    def do_GET(self):
        if not self._allowed_host():
            return
        if self.path == "/api/run":
            self._json(HTTPStatus.OK, self.server.demo.snapshot())
        elif self.path in STATIC_ROUTES:
            filename, content_type = STATIC_ROUTES[self.path]
            self._respond(HTTPStatus.OK, content_type, (ASSETS / filename).read_bytes())
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "Página indisponível."})

    def do_POST(self):
        if not self._allowed_host():
            return
        if self.path != "/api/run":
            self._json(HTTPStatus.NOT_FOUND, {"error": "Operação indisponível."})
            return
        if self.headers.get_all("Origin") != [self.server.url]:
            self._json(HTTPStatus.FORBIDDEN, {"error": "Origem da solicitação inválida."})
            return
        lengths = self.headers.get_all("Content-Length") or []
        if (
            self.headers.get_all("Content-Type") != ["application/json"]
            or "Transfer-Encoding" in self.headers
            or len(lengths) != 1
            or not (lengths[0].isdigit() and lengths[0].isascii() and len(lengths[0]) <= 3)
        ):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Solicitação inválida."})
            return
        try:
            selection = json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"))
        except ValueError:
            selection = None
        if selection != {"workflow_id": WORKFLOW_ID}:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Selecione o workflow de referência."})
            return
        try:
            started = self.server.demo.start()
        except RuntimeError:
            LOGGER.exception("Falha ao iniciar a simulação")
            self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "Não foi possível iniciar a simulação."})
            return
        self._json(HTTPStatus.ACCEPTED if started else HTTPStatus.CONFLICT, self.server.demo.snapshot())

    def log_request(self, code="-", size="-"):
        # A consulta de progresso é periódica; exceções continuam no terminal.
        pass


def serve(port: int = 8765):
    if not 0 <= port <= 65535:
        raise ValueError("a porta deve estar entre 0 e 65535")
    with TemporaryDirectory(prefix="orq-interface-") as directory:
        demo = ReferenceDemo(Path(directory))
        try:
            with DemoServer(demo, port) as server:
                print(f"ORQ · Abra {server.url} no navegador. Ctrl+C encerra.", flush=True)
                server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            demo.wait()
