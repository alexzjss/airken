"use strict";

// O token vem no fragmento da URL, que nunca é enviado ao servidor nem vai para logs.
const token = location.hash.slice(1);
const $ = (id) => document.getElementById(id);
const preview = $("preview");

let settings = { width: 1280, height: 720, fps: 60 };
let facing = "user";
let running = false;
let attempt = 0; // cada tentativa nova invalida as anteriores
let failures = 0;
let stream = null;
let pc = null;
let sender = null;
let session = null;
let wakeLock = null;
let retryTimer = 0;
let pollTimer = 0;
let dropTimer = 0;
let lastSent = null;

function setState(text, kind) {
  $("state-text").textContent = text;
  $("state").className = "state " + kind;
}

function showMessage(text) {
  $("message").textContent = text || "";
  $("message").hidden = !text;
}

function api(path, options = {}) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 8000);
  return fetch(path, {
    ...options,
    signal: abort.signal,
    cache: "no-store",
    headers: { "X-Airken-Token": token, "Content-Type": "application/json" },
  }).finally(() => clearTimeout(timer));
}

function cameraError(error) {
  const messages = {
    NotAllowedError:
      "Permissão da câmera negada. Libere a câmera nas configurações do navegador " +
      "para este site e toque em Começar.",
    NotFoundError: "Nenhuma câmera encontrada neste aparelho.",
    NotReadableError: "A câmera está em uso por outro app. Feche-o e tente de novo.",
    OverconstrainedError: "Esta câmera não aceita o formato pedido. Tente a outra câmera.",
  };
  return messages[error.name] || "Não foi possível abrir a câmera (" + error.name + ").";
}

function closeCamera() {
  if (!stream) return;
  for (const track of stream.getTracks()) {
    track.onended = null;
    track.stop();
  }
  stream = null;
  preview.srcObject = null;
  $("placeholder").hidden = false;
}

async function openCamera() {
  closeCamera(); // o iOS não entrega duas câmeras ao mesmo tempo
  const opened = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: {
      facingMode: { ideal: facing },
      width: { ideal: settings.width },
      height: { ideal: settings.height },
      frameRate: { ideal: settings.fps },
    },
  });
  if (!running) {
    opened.getTracks().forEach((track) => track.stop());
    return null;
  }
  closeCamera();
  stream = opened;
  const track = stream.getVideoTracks()[0];
  if ("contentHint" in track) track.contentHint = "motion";
  track.onended = () => scheduleRetry("A câmera foi interrompida.");
  preview.srcObject = stream;
  preview.classList.toggle("mirror", facing === "user");
  $("placeholder").hidden = true;
  preview.play().catch(() => {});
  return track;
}

function closeConnection() {
  clearInterval(pollTimer);
  clearTimeout(dropTimer);
  if (pc) {
    pc.onconnectionstatechange = null;
    pc.close();
  }
  pc = sender = lastSent = null;
}

function waitForIce(peer) {
  // Sem trickle: a oferta vai completa. O limite cobre redes que nunca terminam a coleta.
  return new Promise((resolve) => {
    if (peer.iceGatheringState === "complete") return resolve();
    const done = () => {
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(done, 2000);
    peer.addEventListener("icegatheringstatechange", () => {
      if (peer.iceGatheringState === "complete") done();
    });
  });
}

async function tuneSender() {
  const parameters = sender.getParameters();
  if (!parameters.encodings || !parameters.encodings.length) return;
  parameters.encodings[0].maxBitrate = 8000000;
  parameters.encodings[0].maxFramerate = settings.fps;
  parameters.degradationPreference = "maintain-framerate";
  await sender.setParameters(parameters).catch(() => {});
}

async function connect(current) {
  closeConnection();
  setState("Conectando…", "busy");
  const track = stream && stream.getVideoTracks()[0];
  if (!track || track.readyState !== "live" || track.muted) {
    if (!(await openCamera())) return;
  }
  if (current !== attempt) return;

  const peer = new RTCPeerConnection({ iceServers: [] });
  pc = peer;
  sender = peer.addTransceiver(stream.getVideoTracks()[0], {
    direction: "sendonly",
    streams: [stream],
  }).sender;
  peer.onconnectionstatechange = () => onConnectionState(peer);

  await peer.setLocalDescription(await peer.createOffer());
  await waitForIce(peer);
  if (current !== attempt) return;

  const response = await api("/api/offer", {
    method: "POST",
    body: JSON.stringify({ type: "offer", sdp: peer.localDescription.sdp }),
  });
  if (current !== attempt) return;
  if (response.status === 403) return expired();
  if (!response.ok) throw new Error("o PC recusou a conexão (" + response.status + ")");
  const answer = await response.json();
  if (current !== attempt) return;
  session = answer.session;
  dropTimer = setTimeout(() => scheduleRetry("O vídeo não conectou."), 10000);
  await peer.setRemoteDescription({ type: "answer", sdp: answer.sdp });
  await tuneSender();

  let missed = 0;
  pollTimer = setInterval(async () => {
    try {
      const reply = await api("/api/status");
      if (current !== attempt) return;
      if (reply.status === 403) return expired();
      const data = await reply.json();
      missed = 0;
      if (data.session === null) scheduleRetry("O PC encerrou a conexão.");
      else if (data.session !== session) takenOver();
    } catch {
      if (current === attempt && ++missed >= 2) scheduleRetry("Sem resposta do PC.");
    }
  }, 2000);
}

function onConnectionState(peer) {
  if (peer !== pc) return;
  if (peer.connectionState === "connected") {
    clearTimeout(dropTimer);
    failures = 0;
    setState("Transmitindo", "live");
    showMessage("");
  } else if (peer.connectionState === "failed") {
    scheduleRetry("A conexão caiu.");
  } else if (peer.connectionState === "disconnected") {
    setState("Reconectando…", "busy");
    clearTimeout(dropTimer);
    dropTimer = setTimeout(() => scheduleRetry("A conexão caiu."), 3000);
  }
}

async function run(current, automatic) {
  try {
    if (automatic && session) {
      // Se outro celular assumiu, reconectar roubaria a vez dele sem parar.
      const reply = await api("/api/status");
      if (current !== attempt) return;
      if (reply.status === 403) return expired();
      const data = await reply.json();
      if (data.session && data.session !== session) return takenOver();
    }
    await connect(current);
  } catch (error) {
    if (current !== attempt) return;
    if (error.name && error.name.match(/^(NotAllowed|NotFound|Overconstrained)Error$/)) {
      stop();
      setState("Sem câmera", "bad");
      showMessage(cameraError(error));
      return;
    }
    scheduleRetry(
      error.name === "NotReadableError" ? cameraError(error) : "Não foi possível falar com o PC."
    );
  }
}

function scheduleRetry(reason) {
  if (!running) return;
  attempt += 1;
  closeConnection();
  clearTimeout(retryTimer);
  const delay = Math.min(8000, 500 * 2 ** failures);
  failures += 1;
  setState("Reconectando…", "busy");
  showMessage(
    reason + " Tentando de novo" +
    (failures > 3 ? ". Confira se o airken está aberto e na mesma rede." : "…")
  );
  const current = attempt;
  retryTimer = setTimeout(() => {
    if (current === attempt && document.visibilityState === "visible") run(current, true);
  }, delay);
}

async function keepAwake() {
  if (!running || wakeLock || document.visibilityState !== "visible") return;
  try {
    wakeLock = await navigator.wakeLock.request("screen");
    wakeLock.addEventListener("release", () => (wakeLock = null));
    if (!running) wakeLock.release();
  } catch {
    $("hint").textContent =
      "Desative o bloqueio automático do celular e mantenha esta página aberta.";
  }
}

function start() {
  running = true;
  failures = 0;
  session = null;
  attempt += 1;
  $("toggle").textContent = "Parar";
  $("toggle").classList.add("stop");
  showMessage("");
  keepAwake();
  run(attempt, false);
}

function stop() {
  running = false;
  attempt += 1;
  clearTimeout(retryTimer);
  closeConnection();
  closeCamera();
  if (wakeLock) wakeLock.release();
  $("toggle").textContent = "Começar";
  $("toggle").classList.remove("stop");
  $("info").hidden = true;
  setState("Pronto", "idle");
}

function expired() {
  stop();
  $("toggle").disabled = true;
  setState("Código vencido", "bad");
  showMessage("O airken foi reiniciado. Leia o QR code de novo.");
}

function takenOver() {
  stop();
  setState("Desconectado", "bad");
  showMessage("Outro celular assumiu a câmera. Toque em Começar para voltar a usar este.");
}

async function flip() {
  facing = facing === "user" ? "environment" : "user";
  $("flip").textContent = "Câmera: " + (facing === "user" ? "frontal" : "traseira");
  if (!running || !stream) return;
  $("flip").disabled = true;
  try {
    const track = await openCamera();
    if (track && sender) await sender.replaceTrack(track);
  } catch (error) {
    showMessage(cameraError(error));
    scheduleRetry("Falha ao trocar de câmera.");
  }
  $("flip").disabled = false;
}

// Mostra o que de fato está saindo, que pode ser menos que o pedido à câmera.
async function updateInfo() {
  if (!running || !stream) return;
  const track = stream.getVideoTracks()[0];
  let { width, height, frameRate: fps } = track.getSettings();
  if (pc && sender) {
    const report = await pc.getStats().catch(() => null);
    report?.forEach((item) => {
      if (item.type !== "outbound-rtp" || item.framesEncoded === undefined) return;
      width = item.frameWidth || width;
      height = item.frameHeight || height;
      if (lastSent && item.timestamp > lastSent.timestamp) {
        fps =
          ((item.framesEncoded - lastSent.frames) * 1000) / (item.timestamp - lastSent.timestamp);
      }
      lastSent = { frames: item.framesEncoded, timestamp: item.timestamp };
    });
  }
  if (!width) return;
  $("info").textContent = `${width}×${height} · ${Math.round(fps || 0)} fps`;
  $("info").hidden = false;
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !running) return;
  keepAwake();
  const track = stream && stream.getVideoTracks()[0];
  if (!track || track.readyState !== "live" || track.muted || pc?.connectionState !== "connected") {
    closeCamera(); // ao voltar do segundo plano, o iOS costuma devolver a câmera congelada
    failures = 0;
    attempt += 1;
    clearTimeout(retryTimer);
    run(attempt, true);
  }
});
window.addEventListener("online", () => running && scheduleRetry("A rede voltou."));
window.addEventListener("pagehide", closeConnection);
$("toggle").addEventListener("click", () => (running ? stop() : start()));
$("flip").addEventListener("click", flip);
setInterval(updateInfo, 1000);

(async function init() {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    $("toggle").disabled = true;
    setState("Conexão insegura", "bad");
    showMessage("Abra o endereço https:// do QR code, no Safari (iPhone) ou no Chrome (Android).");
    return;
  }
  if (!token) {
    $("toggle").disabled = true;
    setState("Link incompleto", "bad");
    showMessage("Abra esta página lendo o QR code mostrado no PC.");
    return;
  }
  try {
    const reply = await api("/api/config");
    if (reply.status === 403) return expired();
    settings = await reply.json();
  } catch {
    showMessage("Não consegui falar com o PC agora; vou tentar ao começar.");
  }
})();
