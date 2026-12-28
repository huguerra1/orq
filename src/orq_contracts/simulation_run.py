"""Entrada compartilhada para execuções locais com o executor simulado."""

import json
from pathlib import Path

from .canonical import canonical_digest
from .runner import SequentialRunner
from .simulated_executor import SimulationScript


def read_json(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def create_simulation(
    store_root: Path, *, workflow: Path, request: Path, catalog: Path,
    policy: Path, script: Path, knowledge_catalog: Path, vault_root: Path, on_event=None,
) -> SequentialRunner:
    document = read_json(script)
    simulation = SimulationScript(document, expected_digest=canonical_digest(document))
    return SequentialRunner.create(
        store_root,
        workflow=read_json(workflow),
        request=read_json(request),
        catalog=read_json(catalog),
        policy=read_json(policy),
        script=simulation,
        knowledge_catalog=read_json(knowledge_catalog),
        vault_root=vault_root,
        clock=simulation.make_clock(),
        on_event=on_event,
    )
