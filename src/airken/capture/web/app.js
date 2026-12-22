"use strict";

// O token vem no fragmento da URL, que nunca é enviado ao servidor nem vai para logs.
// Depois do primeiro QR ele fica guardado, e o endereço sem o fragmento também funciona.
const fromUrl = location.hash.slice(1);
let token = fromUrl;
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
let resting = false; // o PC não vê mão há um tempo e pediu poucos quadros
let wakeLock = null;
let retryTimer = 0;
let pollTimer = 0;
let dropTimer = 0;
let lastSent = null;
let cameraTurn = 0; // só a abertura de câmera mais recente vale
let mode = null; // [largura, altura] em uso
let tuning = 0; // tentativa em que há uma busca de modo em andamento
let slowReadings = 0;
let dimTimer = 0;
let dimWanted = false;
const tuned = {}; // por câmera: true depois de escolhido o modo; número = buscas interrompidas

// Os lados são os do sensor deitado: o navegador os troca sozinho quando o celular está
// em pé, então nada aqui força uma orientação.
const SMALLER_MODES = [[1280, 720], [960, 540], [640, 480]];
const WARMUP_MS = 2000; // a exposição e o codificador precisam assentar
const MEASURE_MS = 1500;
const SLOW_FPS = 27;
const REMEMBER_MS = 12 * 3600 * 1000; // a luz muda; no dia seguinte vale tentar 720p de novo
const DIM_AFTER_MS = 8000;
const REST_FPS = 12;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function stored(key) {
  try {
    return JSON.parse(localStorage.getItem("airken." + key));
  } catch {
    return null;
  }
}

function store(key, value) {
  try {
    if (value === null) localStorage.removeItem("airken." + key);
    else localStorage.setItem("airken." + key, JSON.stringify(value));
  } catch {
    // modo privado: só não lembramos
  }
}

function modes() {
  const first = [settings.width, settings.height];
  return [first, ...SMALLER_MODES.filter(([w, h]) => w * h < first[0] * first[1])];
}

function savedMode() {
  const saved = stored("mode." + facing);
  if (!saved || Date.now() - saved.at > REMEMBER_MS) return null;
  return modes().find(([w, h]) => w === saved.width && h === saved.height) || null;
}

function setState(text, kind) {
  $("state-text").textContent = text;
  $("state").className = "state " + kind;
  scheduleDim();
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

async function openCamera(wanted = savedMode() || modes()[0]) {
  closeCamera(); // o iOS não entrega duas câmeras ao mesmo tempo
  const turn = ++cameraTurn;
  const opened = await navigator.mediaDevices.getUserMedia({
    audio: false,
    video: {
      facingMode: { ideal: facing },
      width: { ideal: wanted[0] },
      height: { ideal: wanted[1] },
      frameRate: { ideal: settings.fps },
      resizeMode: { ideal: "none" }, // modos nativos: sem recorte ao girar o celular
    },
  });
  if (!running || turn !== cameraTurn) {
    opened.getTracks().forEach((track) => track.stop());
    return null;
  }
  closeCamera();
  stream = opened;
  mode = wanted;
  const track = stream.getVideoTracks()[0];
  if ("contentHint" in track) track.contentHint = "motion";
  track.onended = () => scheduleRetry("A câmera foi interrompida.");
  preview.srcObject = stream;
  preview.classList.toggle("mirror", facing === "user");
  $("placeholder").hidden = true;
  preview.play().catch(() => {});
  return track;
}

// Quadros por segundo que a CÂMERA entrega; null quando não dá para saber.
function measureFps(ms) {
  if (!preview.requestVideoFrameCallback) return Promise.resolve(null);
  return new Promise((resolve) => {
    let first = null;
    let last = null;
    let open = true;
    const onFrame = (now, data) => {
      if (!open) return;
      last = { frames: data.presentedFrames, at: now };
      first ||= last;
      preview.requestVideoFrameCallback(onFrame);
    };
    preview.requestVideoFrameCallback(onFrame);
    setTimeout(() => {
      open = false;
      const usable = document.visibilityState === "visible" && last && last.at > first.at;
      resolve(usable ? ((last.frames - first.frames) * 1000) / (last.at - first.at) : null);
    }, ms);
  });
}

// Câmeras de celular alongam a exposição no escuro e perdem quadros. Mede o modo atual e,
// se ficar abaixo do alvo, passa UMA vez pelos modos menores e fica com o melhor.
async function chooseMode() {
  const camera = facing;
  if (tuning === attempt || tuned[camera] === true || !stream) return;
  const current = (tuning = attempt);
  const stale = () => current !== attempt || camera !== facing || !running;

  const reopen = async (wanted) => {
    const track = await openCamera(wanted);
    if (track && !stale()) await sender.replaceTrack(track);
  };
  const settle = async () => {
    await sleep(WARMUP_MS);
    return stale() ? null : measureFps(MEASURE_MS);
  };

  try {
    const cap = stream.getVideoTracks()[0].getCapabilities?.().frameRate?.max;
    const target = Math.min(50, settings.fps * 0.83, (cap || 60) * 0.83);
    const first = mode;
    let fps = await settle();
    if (fps === null || stale()) return;
    const results = [{ wanted: first, fps }];
    if (fps < target) {
      for (const wanted of modes()) {
        if (wanted[0] === first[0] && wanted[1] === first[1]) continue;
        await reopen(wanted);
        fps = await settle();
        if (fps === null || stale()) return;
        results.push({ wanted, fps });
        if (fps >= target) break;
      }
    }
    // Resolução menor só vale a pena se trouxer quadros de verdade.
    const top = Math.max(...results.map((result) => result.fps));
    const best = results
      .filter((result) => result.fps >= top - 4)
      .sort((a, b) => b.wanted[0] - a.wanted[0])[0];
    if (best.wanted !== mode) await reopen(best.wanted);
    if (stale()) return;
    let reached = best.fps;
    if (reached < Math.min(40, target)) reached = await shortenExposure(reached, stale);
    if (stale()) return;
    tuned[camera] = true;
    const [width, height] = best.wanted;
    store(
      "mode." + camera,
      best.fps >= Math.max(target, SLOW_FPS) ? { width, height, at: Date.now() } : null
    );
  } catch (error) {
    if (!stale()) scheduleRetry(cameraError(error));
  } finally {
    if (tuning === current) tuning = 0;
    // Interrompida (rede, troca de câmera): tenta de novo, mas não para sempre.
    if (tuned[camera] !== true) {
      tuned[camera] = (tuned[camera] || 0) + 1;
      if (tuned[camera] >= 3) tuned[camera] = true;
    }
  }
}

function brightness() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 32;
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.drawImage(preview, 0, 0, 32, 32);
  const { data } = context.getImageData(0, 0, 32, 32);
  let sum = 0;
  for (let i = 0; i < data.length; i += 4) sum += data[i] + data[i + 1] + data[i + 2];
  return sum / (data.length / 4) / 3;
}

// Só o Chrome do Android deixa fixar a exposição. Como isso pode escurecer a imagem a
// ponto de a mão sumir, o resultado é conferido e desfeito se não compensar.
async function shortenExposure(before, stale) {
  const track = stream && stream.getVideoTracks()[0];
  const caps = track?.getCapabilities?.() || {};
  if (!caps.exposureMode?.includes("manual") || !caps.exposureTime || !caps.iso) return before;
  const light = brightness();
  const now = track.getSettings();
  const clamp = (value, range) => Math.min(range.max, Math.max(range.min, value));
  const exposureTime = clamp(10000 / settings.fps, caps.exposureTime); // unidade: 100 µs
  // Menos tempo de exposição se compensa com mais sensibilidade.
  const gain = now.exposureTime > exposureTime ? now.exposureTime / exposureTime : 2;
  const iso = clamp((now.iso || 400) * gain, caps.iso);
  try {
    // Em duas chamadas: o tempo só é aceito depois que o modo manual valeu.
    await track.applyConstraints({ advanced: [{ exposureMode: "manual" }] });
    await track.applyConstraints({ advanced: [{ exposureTime, iso }] });
    await sleep(WARMUP_MS);
    const fps = stale() ? null : await measureFps(MEASURE_MS);
    if (fps !== null && fps >= before + 5 && brightness() >= Math.max(40, light * 0.6)) return fps;
  } catch {
    // o aparelho anunciou e não aceitou
  }
  await track.applyConstraints({ advanced: [{ exposureMode: "continuous" }] }).catch(() => {});
  return before;
}

async function watchLight() {
  if (running && tuning !== attempt && stream) {
    const fps = await measureFps(MEASURE_MS);
    if (fps !== null && fps > 1) {
      if (fps < SLOW_FPS) slowReadings += 1;
      else if (fps >= SLOW_FPS + 3) slowReadings = 0;
    }
  }
  if (!running) slowReadings = 0;
  $("light").hidden = slowReadings < 2;
  setTimeout(watchLight, 1500);
}

function undim() {
  clearTimeout(dimTimer);
  dimTimer = 0;
  $("dim").hidden = true;
}

// A tela preta poupa bateria (muito em OLED) sem parar a câmera nem a transmissão.
function scheduleDim() {
  if (!dimWanted || !$("state").classList.contains("live")) return undim();
  if (dimTimer || !$("dim").hidden) return;
  dimTimer = setTimeout(() => {
    dimTimer = 0;
    $("dim").hidden = false;
  }, DIM_AFTER_MS);
}

function setDim(wanted) {
  dimWanted = wanted;
  $("dimmer").textContent = "Tela escura: " + (wanted ? "sim" : "não");
  $("dimmer").setAttribute("aria-pressed", String(wanted));
  undim();
  scheduleDim();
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
  if (!sender) return;
  const parameters = sender.getParameters();
  if (!parameters.encodings || !parameters.encodings.length) return;
  parameters.encodings[0].maxBitrate = settings.width > 1280 ? 14000000 : 8000000;
  parameters.encodings[0].maxFramerate = resting ? REST_FPS : settings.fps;
  parameters.degradationPreference = "maintain-framerate";
  await sender.setParameters(parameters).catch(() => {});
}

// O PC fala por aqui: chega em milissegundos, sem esperar a próxima consulta.
function openChannel(peer) {
  const channel = peer.createDataChannel("airken");
  channel.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if ("rest" in message && peer === pc) {
      resting = message.rest;
      tuneSender();
    }
  };
  return channel;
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
  resting = false;
  openChannel(peer);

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
      checkOutbox(data.outbox);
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
    chooseMode();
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
  for (const camera of Object.keys(tuned)) delete tuned[camera];
  attempt += 1;
  $("install").hidden = true;
  $("toggle").textContent = "Parar";
  $("toggle").classList.add("stop");
  showMessage("");
  keepAwake();
  const current = attempt;
  refreshSettings().then(() => {
    if (running && current === attempt) run(current, false);
  });
}

// O modo pode ter mudado no PC desde que a página abriu.
async function refreshSettings() {
  try {
    const reply = await api("/api/config");
    if (reply.ok) settings = await reply.json();
  } catch {
    // sem resposta: segue com o que já sabemos
  }
}

function stop() {
  running = false;
  attempt += 1;
  cameraTurn += 1;
  clearTimeout(retryTimer);
  closeConnection();
  closeCamera();
  if (wakeLock) wakeLock.release();
  $("toggle").textContent = "Começar";
  $("toggle").classList.remove("stop");
  $("info").hidden = true;
  showInstallTip();
  setState("Pronto", "idle");
}

function expired() {
  stop();
  store("token", null);
  $("install").hidden = true;
  $("toggle").disabled = true;
  setState("Pareamento removido", "bad");
  showMessage("Este celular não está mais pareado. Leia o QR code mostrado no PC.");
}

function takenOver() {
  stop();
  setState("Desconectado", "bad");
  showMessage("Outro celular assumiu a câmera. Toque em Começar para voltar a usar este.");
}

async function flip() {
  facing = facing === "user" ? "environment" : "user";
  slowReadings = 0;
  $("flip").textContent = "Câmera: " + (facing === "user" ? "frontal" : "traseira");
  if (!running || !stream) return;
  if (tuning === attempt) {
    closeCamera(); // abandona a busca da outra câmera e reconecta já com a nova
    cameraTurn += 1;
    failures = 0;
    return scheduleRetry("Trocando de câmera.");
  }
  $("flip").disabled = true;
  try {
    const track = await openCamera();
    if (track && sender) {
      await sender.replaceTrack(track);
      if (pc?.connectionState === "connected") chooseMode();
    }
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
  $("dim-info").textContent = $("info").textContent;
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
$("dimmer").addEventListener("click", () => {
  store("dim", !dimWanted);
  setDim(!dimWanted);
});
$("dim").addEventListener("click", () => {
  undim();
  scheduleDim();
});
setDim(stored("dim") === true);
setInterval(updateInfo, 1000);
watchLight();

// Guarda o segredo que funcionou e o mantém na barra: assim o ícone criado na tela de
// início leva o pareamento junto, mesmo que o iOS não compartilhe o armazenamento.
function remember() {
  if (!token) return;
  store("token", token);
  if (location.hash.slice(1) !== token) history.replaceState(null, "", "#" + token);
}

function showInstallTip() {
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.maxTouchPoints > 4;
  $("install").textContent = /Android/.test(navigator.userAgent)
    ? "Para abrir com um toque: menu ⋮ → Adicionar à tela inicial."
    : ios
      ? "Para abrir com um toque: Compartilhar → Adicionar à Tela de Início " +
        "(desligue “Abrir como App da Web”)."
      : "";
  $("install").hidden = !$("install").textContent || navigator.standalone === true;
}

// Sem pergunta pendente, a câmera começa sozinha; senão fica o botão grande.
async function cameraGranted() {
  try {
    return (await navigator.permissions.query({ name: "camera" })).state === "granted";
  } catch {
    return false; // navegador sem essa consulta
  }
}

// Outro QR lido na mesma aba só muda o fragmento, e a página não recarregaria sozinha.
window.addEventListener("hashchange", () => location.reload());

(async function init() {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    $("toggle").disabled = true;
    setState("Conexão insegura", "bad");
    showMessage("Abra o endereço https:// do QR code, no Safari (iPhone) ou no Chrome (Android).");
    return;
  }
  try {
    // O do endereço vale primeiro; um ícone antigo cai para o guardado (ou o cookie).
    const saved = stored("token");
    let reply;
    for (token of new Set([fromUrl, saved || ""].filter((t, i) => t || i))) {
      reply = await api("/api/config");
      if (reply.status !== 403) break;
    }
    if (reply.status === 403) {
      if (fromUrl || saved) return expired();
      $("toggle").disabled = true;
      setState("Não pareado", "bad");
      showMessage("Abra esta página lendo o QR code mostrado no PC.");
      return;
    }
    if (reply.ok) {
      settings = await reply.json();
      remember();
      showInstallTip();
    }
  } catch {
    token = fromUrl || stored("token") || "";
    showMessage("Não consegui falar com o PC agora; vou tentar ao começar.");
  }
  if (!running && (await cameraGranted())) start();
})();
