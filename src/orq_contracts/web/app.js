const byId = (id) => document.getElementById(id);
const message = byId("message");
const messages = byId("messages");
const execute = byId("execute");
const notice = byId("notice");
const theme = byId("theme");
const historyKey = "orq-conversation";
const chat = { entries: [], awaitingResult: false };
let workflowId;

function renderMessage(entry, incoming = false) {
  const row = make("li", "message");
  row.dataset.author = entry.author;
  if (incoming) row.classList.add("message-incoming");
  row.append(make("span", "message-author", entry.author === "user" ? "Você" : "ORQ · demonstração"),
    make("p", "", entry.text));
  messages.append(row);
  messages.scrollTop = messages.scrollHeight;
}

function saveChat() {
  try {
    sessionStorage.setItem(historyKey, JSON.stringify(chat));
  } catch {
    // O histórico continua disponível enquanto a página estiver aberta.
  }
}

function addMessage(author, text) {
  const entry = { author, text };
  if (chat.entries.length >= 100) {
    chat.entries.shift();
    messages.firstElementChild.remove();
  }
  chat.entries.push(entry);
  renderMessage(entry, true);
  saveChat();
}

try {
  const saved = JSON.parse(sessionStorage.getItem(historyKey));
  if (Array.isArray(saved?.entries)) {
    chat.awaitingResult = Boolean(saved.awaitingResult);
    chat.entries = saved.entries;
  } else {
    const previous = JSON.parse(sessionStorage.getItem("orq-chat"));
    if (Array.isArray(previous?.entries)) {
      chat.entries = previous.entries.filter((entry) => entry.author === "user");
      saveChat();
    }
  }
  chat.entries.forEach((entry) => renderMessage(entry));
} catch {
  // O chat pode iniciar sem um histórico salvo.
}

byId("suggest").addEventListener("click", () => {
  message.value = "/simular";
  message.focus();
});

function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-pressed", String(dark));
  document.querySelector('meta[name="theme-color"]').content = dark ? "#0b0b0c" : "#eff6ff";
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

function make(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function render(payload) {
  const run = payload.run;
  workflowId = payload.workflow.id;
  execute.disabled = Boolean(run?.active);
  if (chat.awaitingResult && !run?.active) {
    chat.awaitingResult = false;
    addMessage("system", run?.state === "succeeded" && !run.error
      ? "A demonstração terminou."
      : "A demonstração não pôde ser concluída.");
  }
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
    execute.disabled = true;
    showNotice("Aguardando conexão com o servidor local…");
    poll = setTimeout(refresh, 1000);
  } finally {
    refreshing = false;
  }
}

byId("run-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (execute.disabled || refreshing) return;
  const text = message.value.trim();
  if (!text) return;
  addMessage("user", text);
  message.value = "";
  message.focus();
  if (text !== "/simular") {
    addMessage("system", "A conversa livre ainda não está disponível nesta demonstração. Para experimentar, envie /simular.");
    return;
  }
  execute.disabled = true;
  showNotice("");
  try {
    const response = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workflow_id: workflowId }),
    });
    const payload = await response.json();
    if (!response.ok && response.status !== 409) {
      addMessage("system", "Não foi possível iniciar a demonstração.");
      execute.disabled = false;
      return;
    }
    chat.awaitingResult = true;
    addMessage("system", response.status === 409
      ? "Já há uma demonstração em andamento."
      : "A demonstração começou.");
    update(payload);
  } catch {
    addMessage("system", "Não consegui confirmar o envio.");
    await refresh();
  }
});

refresh();
