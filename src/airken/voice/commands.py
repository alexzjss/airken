"""Pedidos falados que o airken atende sozinho. O resto segue para o Flyboard.

Só reconhece a frase inteira: "fecha a aba de cima" não pode virar "fecha".
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_UNITS = "zero um dois tres quatro cinco seis sete oito nove dez onze doze treze quatorze quinze"
_WORDS = {word: n for n, word in enumerate(_UNITS.split())}
_WORDS |= {"uma": 1, "duas": 2, "catorze": 14, "dezesseis": 16, "dezessete": 17, "dezoito": 18}
_WORDS |= {"dezenove": 19, "cem": 100, "metade": 50, "maximo": 100, "minimo": 0}
_WORDS |= {
    word: 10 * n
    for n, word in enumerate(
        "vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split(), 2
    )
}

_THIS = r"(?: (?:isso|isto|esse|essa|esta|este|aqui|ai))?"
_WINDOW = rf"(?: (?:a |o |essa |esta )?(?:janela|programa|aplicativo|app))?{_THIS}"
_PUT = (
    r"(?:joga|jogue|manda|mande|leva|leve|passa|passe|poe|coloca|coloque|move|mova|encaixa|encaixe)"
)
_ON = rf"{_PUT}{_WINDOW} (?:pra|para|na|no|a|ao|em)(?: (?:a|o))?"

# fmt: off
_SHOW = r"(?:mostra|mostre|mostrar|ver)?(?: (?:os|as))? ?"
_THERE = r"(?:nisso|nisto|aqui|ai|nesse|nessa)"
_LESS = r"(?:abaixa|abaixe|diminui|diminua)"
_PLAY = r"(?:pausa|pause|pausar|toca|toque|tocar|continua|continue|play)"
_ALARM = r"(?:timer|cronometro|temporizador|alarme|lembrete)"
_STOP = r"(?:cancela|cancele|desliga|desligue|para|pare|tira|tire|desativa|desative|apaga|apague)"
_RULES: tuple[tuple[str, str, str], ...] = (
    (rf"(?:fecha|feche|fechar){_WINDOW}", "window", "close"),
    (rf"(?:minimiza|minimize|minimizar|esconde|esconda){_WINDOW}", "window", "minimize"),
    (rf"(?:maximiza|maximize|maximizar|aumenta|aumente){_WINDOW}", "window", "maximize"),
    (rf"(?:restaura|restaure|restaurar){_WINDOW}", "window", "restore"),
    (rf"{_ON} (?:tela|ecra) (?:cheia|toda|inteira)", "window", "maximize"),
    (rf"{_ON} (?:outra tela|outro monitor|segunda tela|segundo monitor)", "window", "screen-other"),
    (rf"{_ON} (?:lado )?esquerd[ao]", "window", "left"),
    (rf"{_ON} (?:lado )?direit[ao]", "window", "right"),
    (rf"(?:clica|clique|clicar|aperta|aperte)(?: {_THERE})?", "click", "left"),
    (r"(?:abre|abra|abrir) (?:isso|isto|esse|essa|este|esta|aqui)", "click", "double"),
    (r"(?:botao direito|menu)(?: (?:nisso|aqui))?", "click", "right"),
    (rf"{_SHOW}(?:botoes|etiquetas|numeros)", "show", "labels"),
    (rf"{_SHOW}(?:janelas)(?: abertas)?", "show", "windows"),
    (r"(?:ajuda|me ajuda|o que (?:eu )?posso fazer|o que da (?:para|pra) fazer)(?: aqui)?", "show",
     "help"),
    (r"(?:mudo|silencio|sem som|tira o som|tire o som)", "key", "mute"),
    (r"(?:mais volume|aumenta o (?:volume|som)|aumente o (?:volume|som)|mais alto)", "volume", "+"),
    (rf"(?:menos volume|{_LESS} o (?:volume|som)|mais baixo)", "volume", "-"),
    (rf"{_PLAY}(?: (?:a |o )?(?:musica|video))?", "key", "play_pause"),
    (r"(?:proxima|pula|pule|passa)(?: (?:a |essa )?(?:musica|faixa))", "key", "media_next"),
    (r"(?:musica|faixa) anterior|volta a musica", "key", "media_prev"),
    (r"(?:copia|copie|copiar)(?: isso| isto)?", "key", "ctrl+c"),
    (r"(?:cola|cole|colar)(?: isso| isto| aqui)?", "key", "ctrl+v"),
    (r"(?:desfaz|desfaca|desfazer)(?: isso| isto)?", "key", "ctrl+z"),
    (r"(?:salva|salve|salvar)(?: isso| isto)?", "key", "ctrl+s"),
    (r"(?:nova aba|abre uma (?:nova )?aba|abra uma (?:nova )?aba)", "key", "ctrl+t"),
    (r"(?:fecha|feche) (?:a |essa |esta )?aba", "key", "ctrl+w"),
    (r"(?:volta|volte|voltar)(?: (?:a )?pagina)?", "key", "alt+left"),
    (r"(?:tela|area) de trabalho|mostra a (?:tela|area) de trabalho", "key", "win+d"),
    (r"(?:guarda|guarde|salva|salve) (?:esse |este |o )?arranjo", "layout-save", ""),
    (r"(?:(?:me )?(?:diz|diga|fala) )?(?:as horas|que horas sao)(?: agora)?", "panel", "time"),
    (r"(?:mostra|mostre|abre|abra)?(?: o)? ?painel(?: rapido)?", "panel", ""),
    (r"(?:quanto|como esta a|quanta)(?: (?:tem de|resta de))? ?bateria", "panel", "battery"),
    (r"(?:que|qual)(?: e (?:a|essa))? musica(?: (?:e essa|esta tocando))?", "panel", "music"),
    (rf"quanto (?:tempo )?falta(?: (?:para|pra|pro|no|do) (?:o )?{_ALARM})?", "timer-left", ""),
    (rf"{_STOP} (?:o |esse |este |meu )?{_ALARM}", "timer-cancel", ""),
    (r"(?:liga|ligue|ativa|ative|poe|coloca)?(?: (?:o|em|no))? ?nao perturbe", "quiet", "on"),
    (rf"{_STOP} (?:o )?nao perturbe", "quiet", "off"),
    (r"(?:pronto|(?:guarda|salva|termina) (?:a |essa )?rotina)", "taught", ""),
    (r"(?:fica quieto|fique quieto|para de falar|pare de falar|silencia a voz)", "hush", ""),
    (r"(?:pode falar|volta a falar|volte a falar)", "speak", ""),
    (r"(?:pega|pegue|segura|segure)(?: (?:isso|isto|esse|essa|a selecao|aqui))?", "object", "take"),
    (r"(?:solta|solte|larga|largue)(?: (?:isso|isto|aqui|ai))*", "object", "here"),
    (rf"{_PUT}(?: (?:isso|isto|esse|essa))? (?:pro|para o|pra o|no|ao) (?:meu )?celular",
     "object", "phone"),
    (r"(?:mostra|mostre|abre|abra|ver)?(?: a)? ?bandeja", "show", "tray"),
    (r"(?:mostra|mostre|abre|abra|fecha|feche)?(?: a)? ?central(?: completa)?", "show", "hub"),
    (r"(?:folheia|folhear|separa|separar)(?: a| os| minha)? ?(?:pasta|arquivos|fotos|downloads)",
     "object", "album"),
    (rf"{_SHOW}janelas no (?:espaco|ar)", "show", "space"),
    (r"(?:mostra|mostre|abre|abra|ver|veja|ve)?(?: isso| isto)? ?em (?:3d|tres d)",
     "object", "view"),
    (r"(?:limpa|limpe|esvazia|esvazie) a bandeja", "object", "clear"),
    (r"(?:escaneia|escaneie|escanear|digitaliza|digitalize|fotografa|le|leia)"
     r"(?: (?:isso|isto|esse|essa|este|esta|o|a))?"
        r"(?: (?:papel|folha|pagina|livro|codigo|qr code))?",
     "object", "scan"),
    (r"(?:abre|abra|mostra|mostre|fecha|feche)?(?: o)? ?teclado(?: no ar)?", "show", "keys"),
    (r"(?:(?:liga|ligue|abre|comeca|sai do) )?(?:o )?modo (?:de )?apresentacao", "show", "present"),
    (r"(?:desenha|desenhe|desenhar|risca|riscar)(?: na tela)?", "show", "draw"),
    (r"(?:apaga|apague|limpa|limpe) (?:o desenho|os riscos|a tela)", "object", "wipe"),
    (r"(?:bloqueia|bloqueie|trava|trave) (?:o |a |meu )?(?:pc|computador|tela)", "lock", ""),
    (r"(?:cancela|cancele|cancelar|deixa pra la|esquece|nada)", "cancel", ""),
)
# fmt: on
_COMPILED = tuple((re.compile(pattern), kind, value) for pattern, kind, value in _RULES)
_VOLUME = re.compile(r"(?:(?:poe|coloca|coloque|deixa) o )?volume (?:em |no |a |para |pra )?(.+)")
_LABEL = re.compile(r"(?:clica no |clique no |no |numero |botao |o )?(?:numero )?(.+)")
_LAYOUT = re.compile(
    r"(?:(?:liga|ligue|ativa|ative|abre|abra|faz|inicia) )?(?:o |a )?(?:arranjo|modo|rotina) (.+)"
)
_MACRO = re.compile(r"(?:(?:roda|rode|executa|execute|faz|faca) (?:a )?macro|macro|roda|rode) (.+)")
_OPEN = re.compile(r"(?:abre|abra|abrir|vai para|vai pro|vai pra|va para)(?: (?:o|a|os|as))? (.+)")
_TIMER = re.compile(
    r"(?:(?:poe|coloca|coloque|cria|crie|faz|faca|inicia|inicie|marca|marque|liga|ligue) )?"
    rf"(?:um |o )?{_ALARM}(?: (?:de|para|pra|em|daqui a))? (.+)"
)
_REMIND = re.compile(
    r"\s*(?:me\s+)?(?:lembr[ae](?:r)?|avis[ae])(?:-me|\s+me|\s+eu)?[,:]?\s+(.+)", re.I | re.S
)
_TEACH = re.compile(
    r"(?:ensina|ensinar|aprende|aprenda|grava|grave|cria|crie|nova|novo)"
    r"(?: (?:a|o|uma|um|essa|esse|nova|novo))* (?:rotina|modo)(?: (.+))?"
)
_FORGET = re.compile(
    r"(?:apaga|apague|esquece|esqueca|remove|remova) (?:a |o )?(?:rotina|modo|arranjo) (.+)"
)
_PART = re.compile(r"\b(?:e|depois)\b .*\b(?:clica|clique|digita|digite|escreve|escreva|preenche)")
_FIX = re.compile(r"(?:troca|troque|corrige|corrija|muda|mude) (.+?) (?:por|para|pra) (.+)", re.I)
_DROP = re.compile(r"(?:apaga|apague|desfaz|desfaca)(?: isso| isto| tudo)?")


@dataclass(frozen=True, slots=True)
class Intent:
    kind: str
    value: str = ""
    here: bool = False  # falou "isso": vale o que está sob o cursor


def plain(text: str) -> str:
    folded = unicodedata.normalize("NFD", text.lower())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    folded = re.sub(r"[^a-z0-9%+ ]+", " ", folded)
    return re.sub(r"\s+", " ", re.sub(r"\bpor favor\b", "", folded)).strip()


def number(text: str) -> int | None:
    """``30``, ``30%``, ``trinta e cinco``; ``None`` se sobrar qualquer palavra."""
    text = re.sub(r"\s*(?:%|por cento)$", "", text.strip())
    if re.fullmatch(r"\d{1,3}", text):
        return int(text)
    parts = [part for part in text.split() if part not in ("e", "o", "a")]
    values = [_WORDS.get(part) for part in parts]
    if not values or None in values or len(values) > 2:
        return None
    if len(values) == 2 and not (values[0] >= 20 and values[0] % 10 == 0 and 0 < values[1] < 10):
        return None
    return sum(values)


def understand(text: str, labels: bool = False) -> Intent | None:
    """``None``: não é daqui. ``labels``: há números na tela esperando um deles."""
    said = plain(text)
    if not said:
        return None
    if labels and (match := _LABEL.fullmatch(said)) and (n := number(match[1])) is not None:
        return Intent("label", str(n))
    here = bool(
        re.search(r"\b(?:isso|isto|esse|essa|esta|este|aqui|ai|nisso|nisto|nesse|nessa)\b", said)
    )
    for pattern, kind, value in _COMPILED:
        if pattern.fullmatch(said):
            return Intent(kind, value, here)
    if intent := _planned(text, said):
        return intent
    if (match := _VOLUME.fullmatch(said)) and (level := number(match[1])) is not None:
        return Intent("volume", str(min(level, 100)))
    if match := _MACRO.fullmatch(said):
        return Intent("macro", match[1])
    if match := _LAYOUT.fullmatch(said):
        return Intent("layout", match[1])
    if (match := _OPEN.fullmatch(said)) and not _PART.search(said):
        return Intent("open", match[1])
    return None


def _planned(text: str, said: str) -> Intent | None:
    """Timers, lembretes e rotinas."""
    from airken.voice.when import seconds, split_reminder

    if (match := _TIMER.fullmatch(said)) and (total := seconds(match[1])):
        return Intent("timer", str(total))
    if match := _REMIND.fullmatch(text):
        what, wait, clock = split_reminder(match[1])
        if what:
            return Intent("remind", f"{seconds(wait) or ''}|{clock}|{what}")
    if match := _FORGET.fullmatch(said):
        return Intent("layout-forget", match[1])
    if match := _TEACH.fullmatch(said):
        return Intent("teach", match[1] or "")
    return None


def fix_dictation(text: str, last: str) -> str | None:
    """Correção falada do último ditado: o texto novo, ``""`` para apagar, ``None`` se é ditado."""
    if not last:
        return None
    if _DROP.fullmatch(plain(text)):
        return ""
    match = _FIX.fullmatch(text.strip().rstrip(".!"))
    if not match:
        return None
    old, new = match[1].strip(" \"'“”"), match[2].strip(" \"'“”")
    found = re.search(rf"(?<!\w){re.escape(old)}(?!\w)", last, re.IGNORECASE)
    if not found:
        return None  # a palavra não estava lá: era ditado mesmo
    return last[: found.start()] + new + last[found.end() :]
