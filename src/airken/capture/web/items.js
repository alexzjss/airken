"use strict";

// Troca de itens com o PC. Usa `token` e `api` de app.js; só há envio quando a pessoa toca.

let outbox = 0; // revisão já mostrada

function note(text, bad = false) {
  $("sent").textContent = text;
  $("sent").hidden = !text;
  $("sent").classList.toggle("bad", bad);
}

async function send(kind, name, body) {
  const query = new URLSearchParams({ kind, name });
  const reply = await fetch("/api/inbox?" + query, {
    method: "POST",
    headers: { "X-Airken-Token": token, "Content-Type": "application/octet-stream" },
    body,
  });
  if (!reply.ok) throw new Error(await reply.text());
}

async function sendFiles(input, kind) {
  const files = [...input.files];
  input.value = ""; // o mesmo arquivo pode ser enviado de novo
  try {
    for (const [index, file] of files.entries()) {
      note(files.length > 1 ? `Enviando ${index + 1} de ${files.length}…` : "Enviando…");
      await send(kind, file.name, file);
    }
    if (files.length) note("Chegou no PC.");
  } catch (error) {
    note("Não foi: " + (error.message || "sem resposta do PC"), true);
  }
}

async function sendText() {
  const text = $("text").value.trim();
  if (!text) return;
  try {
    await send("text", "", text);
    $("text").value = "";
    $("writer").close();
    note("Chegou no PC. É só colar.");
  } catch (error) {
    note("Não foi: " + (error.message || "sem resposta do PC"), true);
  }
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    note("Copiado.");
  } catch {
    note("O navegador não deixou copiar.", true);
  }
}

async function save(item) {
  try {
    note("Baixando…");
    const reply = await fetch("/api/outbox/" + item.id, { headers: { "X-Airken-Token": token } });
    if (!reply.ok) throw new Error("não está mais no PC");
    const file = new File([await reply.blob()], item.name, { type: reply.headers.get("Content-Type") });
    note("");
    if (navigator.canShare?.({ files: [file] })) {
      await navigator.share({ files: [file] });
      return;
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = item.name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  } catch (error) {
    if (error.name !== "AbortError") note("Não foi: " + error.message, true);
  }
}

// Tudo por textContent: o que vem do PC nunca vira HTML.
function show(items) {
  $("from-pc").hidden = !items.length;
  $("items").replaceChildren(
    ...items.map((item) => {
      const row = document.createElement("li");
      const name = document.createElement("span");
      name.textContent = item.label;
      row.append(name);
      const add = (text, act) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "secondary";
        button.textContent = text;
        button.addEventListener("click", act);
        row.append(button);
      };
      if (item.kind === "link") add("Abrir", () => window.open(item.text, "_blank", "noopener"));
      if (item.kind === "link" || item.kind === "text") add("Copiar", () => copy(item.text));
      else add("Salvar", () => save(item));
      return row;
    })
  );
}

// Chamado pelo acompanhamento da conexão, a cada resposta do PC.
async function checkOutbox(revision) {
  if (revision === undefined || revision === outbox) return;
  try {
    const reply = await api("/api/outbox");
    if (!reply.ok) return;
    show((await reply.json()).items);
    outbox = revision;
    undim();
    scheduleDim();
  } catch {
    // a próxima resposta tenta de novo
  }
}

for (const [button, input, kind] of [
  ["send-file", "file", "file"],
  ["send-scan", "photo", "scan"],
]) {
  $(button).addEventListener("click", () => $(input).click());
  $(input).addEventListener("change", () => sendFiles($(input), kind));
}
$("send-text").addEventListener("click", () => $("writer").showModal());
$("text-cancel").addEventListener("click", () => $("writer").close());
$("text-ok").addEventListener("click", sendText);
