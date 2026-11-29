const byId = (id) => document.getElementById(id);
const workflow = byId("workflow");
const execute = byId("execute");
const taskList = byId("task-list");
const notice = byId("notice");
const theme = byId("theme");

function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-pressed", String(dark));
  document.querySelector('meta[name="theme-color"]').content = dark ? "#101925" : "#eff6ff";
}

try {
  setTheme(localStorage.getItem("orq-theme") !== "light");
} catch {
  setTheme(true);
}

theme.addEventListener("click", () => {
  const dark = theme.getAttribute("aria-pressed") !== "true";
  setTheme(dark);
  try {
    localStorage.setItem("orq-theme", dark ? "dark" : "light");
  } catch {
    // A escolha ainda vale nesta página quando o armazenamento está indisponível.
  }
});

const states = {
  queued: ["Na fila", "active"],
  created: ["Preparando", "active"],
  pending: ["Pendente", "neutral"],
  ready: ["Pronta", "active"],
  running: ["Em execução", "active"],
  evaluating: ["Em avaliação", "active"],
  waiting_evaluation: ["Aguardando avaliação", "warn"],
  reconciling: ["Em reconciliação", "warn"],
  retry_wait: ["Aguardando nova tentativa", "warn"],
  completed: ["Concluída", "good"],
  succeeded: ["Concluída", "good"],
  failed: ["Falhou", "bad"],
  blocked: ["Bloqueada", "warn"],
  stopping: ["Encerrando", "warn"],
  cancelled: ["Cancelada", "warn"],
  timed_out: ["Tempo esgotado", "bad"],
  unknown: ["Estado desconhecido", "warn"],
  indeterminate: ["Indeterminada", "warn"],
  pass: ["Aprovada", "good"],
  fail: ["Reprovada", "bad"],
  inconclusive: ["Inconclusiva", "warn"],
};
const taskNames = {
  T1: "Gerar o primeiro relatório",
  T5: "Gerar o relatório final",
};

function setState(element, [label, tone]) {
  if (element.textContent !== label) element.textContent = label;
  element.dataset.tone = tone;
}

function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function renderTask(task, current) {
  const row = make("li");
  row.id = `task-${task.id}`;
  row.tabIndex = -1;
  const id = make("span", "task-id", task.id);
  const head = make("div", "task-head");
  const title = make("h3", "", taskNames[task.id] || `Processar a saída de ${task.dependencies.join(", ")}`);
  const state = make("span", "state");
  setState(state, states[current?.state] || states.pending);
  head.append(title, state);
  row.append(id, head);

  const attempts = make("ul", "attempts");
  for (const attempt of current?.attempts || []) {
    const line = make("li");
    const execution = make("span", "", states[attempt.state]?.[0] || attempt.state);
    line.append(make("span", "", `Tentativa ${attempt.number} ·`), execution);
    if (attempt.verdict) {
      const verdict = make("span", "state");
      setState(verdict, states[attempt.verdict] || states.unknown);
      line.append(verdict);
    }
    attempts.append(line);
  }
  if (attempts.children.length) row.append(attempts);
  return row;
}

function renderMap(tasks, run) {
  const map = byId("workflow-map");
  if (!map.children.length) {
    for (const [index, task] of tasks.entries()) {
      const node = make("li", "map-node");
      const link = make("a", "map-link", task.id);
      link.href = `#task-${task.id}`;
      link.addEventListener("click", (event) => {
        event.preventDefault();
        byId(`task-${task.id}`).focus();
      });
      node.dataset.linked = String(task.dependencies.includes(tasks[index - 1]?.id));
      node.append(link, make("span", "map-state"));
      map.append(node);
    }
  }
  for (const [index, task] of tasks.entries()) {
    const node = map.children[index];
    const [label, tone] = states[run?.tasks[task.id]?.state] || states.pending;
    node.dataset.tone = tone;
    node.lastElementChild.textContent = label;
    const dependency = task.dependencies.length ? `, depende de ${task.dependencies.join(", ")}` : "";
    node.firstElementChild.setAttribute("aria-label", `${task.id}, ${label}${dependency}`);
  }
}

function render(payload) {
  const run = payload.run;
  if (workflow.value !== payload.workflow.id) {
    workflow.replaceChildren(new Option("Referência T1–T5", payload.workflow.id));
  }
  workflow.disabled = execute.disabled = Boolean(run?.active);
  const tasks = payload.workflow.tasks;
  const focusedTask = taskList.contains(document.activeElement) ? document.activeElement.id : "";
  taskList.replaceChildren(...tasks.map((task) => renderTask(task, run?.tasks[task.id])));
  if (focusedTask) byId(focusedTask)?.focus({ preventScroll: true });
  renderMap(tasks, run);
  const completed = Object.values(run?.tasks || {}).filter((task) => task.state === "succeeded").length;
  byId("progress").textContent = `${completed} de ${tasks.length} concluídas`;

  const result = run?.result;
  const artifact = result?.artifact;
  const status = run?.error ? ["Falha na interface", "bad"] :
    run ? states[run.state] || states.unknown : ["Pronto para executar", "neutral"];
  setState(byId("run-status"), status);
  byId("run-meta").hidden = !run;
  byId("run-id").textContent = run?.run_id || "Aguardando o journal";
  byId("journal-sequence").textContent = run?.sequence ?? "";
  byId("run-verdict-row").hidden = !result?.verdict;
  byId("run-verdict").textContent = result?.verdict === "pass" ? "Aprovado" : states[result?.verdict]?.[0] || "";
  byId("journal-digest-row").hidden = !result?.journal_digest;
  byId("journal-digest").textContent = result?.journal_digest || "";
  byId("artifact").hidden = !artifact;
  byId("output-id").textContent = artifact?.output_id || "";
  byId("artifact-digest").textContent = artifact?.digest || "";
  byId("artifact-content").textContent = artifact ? JSON.stringify(artifact.content, null, 2) : "";
  const empty = byId("result-empty");
  empty.hidden = Boolean(artifact);
  empty.textContent = run?.error || (run && !run.active
    ? "A execução terminou sem publicar o relatório final."
    : "O relatório final aparece aqui quando a execução for concluída.");
}

function showNotice(message) {
  notice.textContent = message;
  notice.hidden = !message;
}

let refreshing = false;
let poll;

function update(payload) {
  render(payload);
  if (payload.run?.active) poll = setTimeout(refresh, 250);
}

async function refresh() {
  clearTimeout(poll);
  refreshing = true;
  try {
    const response = await fetch("/api/run");
    if (!response.ok) throw new Error();
    showNotice("");
    update(await response.json());
  } catch {
    workflow.disabled = execute.disabled = true;
    showNotice("Aguardando conexão com o servidor local…");
    poll = setTimeout(refresh, 1000);
  } finally {
    refreshing = false;
  }
}

byId("run-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (execute.disabled || refreshing) return;
  const workflowId = workflow.value;
  workflow.disabled = execute.disabled = true;
  showNotice("");
  try {
    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workflow_id: workflowId }),
    });
    const payload = await response.json();
    if (!response.ok && response.status !== 409) {
      showNotice(payload.error || "Não foi possível iniciar a simulação.");
      workflow.disabled = execute.disabled = false;
      return;
    }
    update(payload);
  } catch {
    await refresh();
  }
});

refresh();
