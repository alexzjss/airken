"use strict";

// O celular como mouse e teclado do PC. Usa `token`, `stored` e `$` de app.js. O PC só aceita
// o que conhece (veja remote.py); aqui os dedos viram essas mensagens.

const TAP_MS = 220;
const TAP_SLOP = 9; // px que o dedo treme sem querer arrastar
const AGAIN_MS = 170; // um segundo toque logo depois segura o botão
const SCROLL_STEP = 2.4; // unidades de roda por px; 120 = um dente
const GLIDE = 0.94; // o que sobra da velocidade a cada quadro depois de soltar

let line = null; // a conexão com o PC
let padOpen = false;
let padLock = null;
const fingers = new Map();
let most = 0; // dedos ao mesmo tempo neste toque
let began = 0;
let travelled = 0;
let pendingClick = 0;
let dragging = false;
let again = false; // segundo toque logo depois do primeiro
let swiped = false;
let owed = { move: [0, 0], scroll: [0, 0] };
let glide = [0, 0];
let drawing = 0;
let typedBefore = "";

const CLOSED = {
  4000: "Parado no PC. Toque para voltar a controlar.",
  4001: "No PC, ligue Personalizar → Conforto → Celular como controle.",
  4002: "Já há dois celulares controlando.",
  4003: "Este celular não está pareado. Leia o QR code do PC.",
};

function tell(kind, value) {
  if (line && line.readyState === WebSocket.OPEN && line.welcome) {
    line.send(JSON.stringify({ [kind]: value }));
  }
}

function padState(text, live = false) {
  $("pad-state").textContent = text;
  $("surface").classList.toggle("live", live);
}

function dial() {
  if (!padOpen || (line && line.readyState <= WebSocket.OPEN)) return;
  padState("Conectando…");
  const socket = new WebSocket(`wss://${location.host}/api/pad`);
  line = socket;
  socket.onopen = () => socket.send(token || stored("token") || "");
  socket.onmessage = () => {
    socket.welcome = true;
    padState("Deslize para mover. Toque para clicar.", true);
  };
  socket.onclose = ({ code }) => {
    if (socket !== line) return;
    line = null;
    dragging = false;
    if (!padOpen) return;
    padState(CLOSED[code] || "Sem resposta do PC. Tentando de novo…");
    if (!CLOSED[code]) setTimeout(dial, 1500);
  };
}

async function openPad() {
  padOpen = true;
  $("pad").hidden = false;
  undim();
  dial();
  try {
    padLock = await navigator.wakeLock.request("screen");
  } catch {
    // sem isso a tela pode apagar; tocar nela já evita
  }
}

function closePad() {
  padOpen = false;
  $("pad").hidden = true;
  $("typing").blur();
  if (padLock) padLock.release().catch(() => {});
  padLock = null;
  if (line) line.close();
  line = null;
}

function buzz() {
  if (navigator.vibrate) navigator.vibrate(8);
}

function click(button = "left") {
  tell("click", button);
  buzz();
}

// Uma mensagem por quadro da tela: o dedo gera muito mais eventos do que o PC precisa.
function flush() {
  drawing = 0;
  for (const kind of ["move", "scroll"]) {
    const [x, y] = owed[kind];
    if (x || y) tell(kind, [Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
    owed[kind] = [0, 0];
  }
  if (fingers.size === 0 && Math.hypot(...glide) > 0.6) {
    owed.scroll = [glide[0], glide[1]];
    glide = [glide[0] * GLIDE, glide[1] * GLIDE];
    ask();
  }
}

function ask() {
  drawing ||= requestAnimationFrame(flush);
}

function onDown(event) {
  event.preventDefault();
  if (!line) return dial();
  $("surface").setPointerCapture(event.pointerId);
  glide = [0, 0];
  if (fingers.size === 0) {
    most = travelled = 0;
    began = event.timeStamp;
    swiped = false;
    again = pendingClick !== 0;
    clearTimeout(pendingClick);
    pendingClick = 0;
  }
  fingers.set(event.pointerId, { x: event.clientX, y: event.clientY, at: event.timeStamp });
  most = Math.max(most, fingers.size);
}

function onMove(event) {
  const finger = fingers.get(event.pointerId);
  if (!finger) return;
  const dx = event.clientX - finger.x;
  const dy = event.clientY - finger.y;
  const dt = Math.max(event.timeStamp - finger.at, 1);
  Object.assign(finger, { x: event.clientX, y: event.clientY, at: event.timeStamp });
  travelled += Math.hypot(dx, dy) / fingers.size;
  if (travelled < TAP_SLOP) return;
  if (most === 1) {
    if (again && !dragging) {
      dragging = true;
      tell("hold", true);
      buzz();
    }
    const quick = 1.1 + Math.min((Math.hypot(dx, dy) / dt) * 1.5, 2.6);
    owed.move[0] += dx * quick;
    owed.move[1] += dy * quick;
  } else if (most === 2 && fingers.size === 2) {
    // O conteúdo acompanha os dedos, como na tela do próprio celular
    const step = [(-dx / 2) * SCROLL_STEP, (dy / 2) * SCROLL_STEP];
    owed.scroll[0] += step[0];
    owed.scroll[1] += step[1];
    glide = [0.6 * glide[0] + 0.8 * step[0], 0.6 * glide[1] + 0.8 * step[1]];
  } else if (most >= 3 && !swiped && travelled > 50) {
    swiped = true;
    tell("key", dy < 0 ? "win+tab" : "win+d");
    buzz();
  }
  ask();
}

function onUp(event) {
  if (!fingers.delete(event.pointerId) || fingers.size) return;
  if (dragging) {
    flushNow();
    dragging = false;
    tell("hold", false);
    return;
  }
  const tap = event.type === "pointerup" && travelled < TAP_SLOP &&
    event.timeStamp - began < TAP_MS;
  if (most !== 2 || tap) glide = [0, 0];
  if (tap && most === 2) return click("right");
  if (tap && most === 1) {
    if (again) {
      click();
      return click();
    }
    pendingClick = setTimeout(() => {
      pendingClick = 0;
      click();
    }, AGAIN_MS);
    return;
  }
  if (again && most === 1) click(); // o primeiro toque valia; o segundo só demorou
  ask();
}

function flushNow() {
  cancelAnimationFrame(drawing);
  flush();
}

// O teclado do celular corrige e completa palavras: em vez de teclas, manda a diferença
// entre o que estava escrito e o que ficou.
function onTyping() {
  const now = $("typing").value;
  let same = 0;
  while (same < now.length && same < typedBefore.length && now[same] === typedBefore[same]) same++;
  const gone = [...typedBefore.slice(same)].length;
  const fresh = now.slice(same);
  for (let i = 0; i < gone; i++) tell("key", "back");
  for (let i = 0; i < fresh.length; i += 200) tell("text", fresh.slice(i, i + 200));
  typedBefore = now;
}

function onTypingKey(event) {
  if (event.key === "Enter") {
    event.preventDefault();
    tell("key", "enter");
    $("typing").value = typedBefore = "";
  } else if (event.key === "Backspace" && !$("typing").value) {
    tell("key", "back");
  }
}

function showKeys(name) {
  for (const tab of document.querySelectorAll("#pad [data-tab]")) {
    const on = tab.dataset.tab === name;
    tab.setAttribute("aria-pressed", String(on));
    $("keys-" + tab.dataset.tab).hidden = !on;
  }
  if (name === "text") $("typing").focus();
}

const surface = $("surface");
surface.addEventListener("pointerdown", onDown);
surface.addEventListener("pointermove", onMove);
surface.addEventListener("pointerup", onUp);
surface.addEventListener("pointercancel", onUp);
surface.addEventListener("contextmenu", (event) => event.preventDefault());
$("open-pad").addEventListener("click", openPad);
$("close-pad").addEventListener("click", closePad);
$("typing").addEventListener("input", onTyping);
$("typing").addEventListener("keydown", onTypingKey);
for (const tab of document.querySelectorAll("#pad [data-tab]")) {
  tab.addEventListener("click", () => showKeys(tab.dataset.tab));
}
for (const button of document.querySelectorAll("#pad [data-click]")) {
  button.addEventListener("click", () => click(button.dataset.click));
}
for (const button of document.querySelectorAll("#pad [data-key]")) {
  // Segurar repete: volume e setas pedem isso
  let timer = 0;
  const send = () => {
    tell("key", button.dataset.key);
    buzz();
  };
  const stop = () => clearTimeout(timer);
  button.addEventListener("pointerdown", (event) => {
    event.preventDefault(); // o teclado do celular continua aberto
    send();
    if (!button.hasAttribute("data-repeat")) return;
    const repeat = () => {
      send();
      timer = setTimeout(repeat, 90);
    };
    timer = setTimeout(repeat, 400);
  });
  for (const type of ["pointerup", "pointerleave", "pointercancel"]) {
    button.addEventListener(type, stop);
  }
  button.addEventListener("click", (event) => {
    if (event.detail === 0) send(); // pelo leitor de tela ou por um teclado
  });
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && padOpen) dial();
});
