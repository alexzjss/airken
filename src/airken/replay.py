"""Reproduz uma gravação no motor de gestos ATUAL e compara com o que aconteceu na hora.

Uso: ``python -m airken.replay arquivo.jsonl.gz [--set gestures.pointer_speed=1.2 ...]
[--around-marks 2.0] [--csv saida.csv]``

É um laço aberto: a pessoa reagiu ao cursor da época, então a comparação mostra como o
motor de hoje lê os mesmos movimentos, não o que a pessoa teria feito com ele.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import fields
from pathlib import Path
from statistics import median

import numpy as np

from airken.config import Config
from airken.session import RecordedFrame, Session, load_session
from airken.types import EngineOutput, EngineState, Mode

TICK = 0.03  # o mesmo intervalo do pipeline quando não chega quadro
MAX_TICKS = 100
MAGNET = {
    "snapped": "corrigidos",
    "inside": "já no alvo",
    "none": "sem alvo ao alcance",
    "unread": "sem leitura da tela",
    "off": "ímã desligado",
}
GAP = 0.1  # s sem quadro já se percebe como engasgo
STILL_SPAN = 0.012  # quanto a palma pode variar (alturas de imagem) e ainda estar parada
STILL_SECONDS = 0.4
PALM = (0, 5, 9, 13, 17)
CONTINUOUS = ("MoveTo", "GrabMove", "Scroll", "Zoom", "Resize")  # viram contagem
BIG = ("Shortcut", "Zoom", "ResizeStart", "Resize", "ResizeEnd")  # fora do motor fino


def replay(
    session: Session, config: Config, make_engine: Callable | None = None
) -> list[EngineOutput]:
    """Uma saída por quadro gravado; os comandos de ``tick`` entram no quadro seguinte."""
    if make_engine is None:
        # Importado só aqui: o relatório usa sempre o motor como está agora.
        from airken.gestures.engine import GestureEngine

        make_engine = GestureEngine
    engine = make_engine(config.gestures)
    starts = _start_cursors(session.frames)
    outputs: list[EngineOutput] = []
    enabled: bool | None = None
    previous = math.inf
    mode = Mode.IDLE
    for index, frame in enumerate(session.frames):
        commands: list = []
        if frame.enabled != enabled:
            enabled = frame.enabled
            commands += engine.reset().commands
            previous, mode = math.inf, Mode.IDLE
        if not enabled:
            outputs.append(EngineOutput(EngineState(), tuple(commands)))
            continue
        # Como no pipeline: parado, o cursor relativo parte de onde o da época estava.
        if mode is Mode.IDLE and starts[index] is not None:
            engine.start = starts[index]
        t = frame.hands.t
        for step in range(1, MAX_TICKS):
            if previous + step * TICK >= t - 0.015:
                break
            commands += engine.tick(previous + step * TICK).commands
        previous = t
        output = engine.process(frame.hands)
        mode = output.state.mode
        outputs.append(EngineOutput(output.state, (*commands, *output.commands)))
    return outputs


def _start_cursors(frames: list[RecordedFrame]) -> list[tuple[float, float] | None]:
    """Para cada quadro, o próximo cursor gravado antes de o controle desligar."""
    starts: list = [None] * len(frames)
    following = None
    for i in range(len(frames) - 1, -1, -1):
        following = frames[i].state.cursor or following if frames[i].enabled else None
        starts[i] = following
    return starts


def apply_override(config: Config, text: str) -> None:
    """``secao.campo=valor``, convertido para o tipo do campo."""
    path, separator, raw = text.partition("=")
    section_name, _, name = path.strip().partition(".")
    section = getattr(config, section_name, None) if section_name else None
    if not separator or section is None or name not in {f.name for f in fields(section)}:
        raise ValueError(f"Ajuste desconhecido: {text!r} (use secao.campo=valor)")
    current, raw = getattr(section, name), raw.strip()
    if isinstance(current, bool):
        if raw.lower() not in ("true", "false", "1", "0", "sim", "nao", "não"):
            raise ValueError(f"{path} espera true ou false")
        value = raw.lower() in ("true", "1", "sim")
    else:
        value = type(current)(raw)
    setattr(section, name, value)


# --- medidas ---


def _counts(commands: Sequence[Sequence]) -> Counter:
    return Counter(type(c).__name__ for group in commands for c in group)


def _intervals(session: Session) -> list[float]:
    times = [f.hands.t for f in session.frames]
    return [b - a for a, b in zip(times, times[1:], strict=False) if b > a]


def _mode_times(session: Session, states: list[EngineState]) -> dict[Mode, float]:
    totals = dict.fromkeys(Mode, 0.0)
    frames = session.frames
    for i in range(len(frames) - 1):
        totals[states[i].mode] += min(max(frames[i + 1].hands.t - frames[i].hands.t, 0.0), GAP)
    return totals


def _still_segments(frames: list[RecordedFrame]) -> list[range]:
    """Trechos em que a palma quase não saiu do lugar (medido na imagem, não no cursor)."""
    segments: list[range] = []
    start, low, high = 0, None, None
    for i, frame in enumerate([*frames, None]):
        point = None
        if frame is not None and frame.enabled and frame.hands.hands:
            aspect = frame.hands.aspect
            point = frame.hands.hands[0].points[list(PALM)].mean(axis=0) * (aspect, 1.0)
        if point is not None and low is not None:
            new_low, new_high = np.minimum(low, point), np.maximum(high, point)
            if np.max(new_high - new_low) <= STILL_SPAN:
                low, high = new_low, new_high
                continue
        if low is not None and frames[i - 1].hands.t - frames[start].hands.t >= STILL_SECONDS:
            segments.append(range(start, i))
        start, low, high = i, point, point
    return segments


def _jitter(
    segments: list[range], states: list[EngineState], size: tuple[float, float]
) -> float | None:
    """Desvio RMS do cursor apontando com a mão parada, na unidade de ``size``."""
    total, count = 0.0, 0
    for segment in segments:
        points = [
            states[i].cursor
            for i in segment
            if states[i].mode is Mode.POINTING and states[i].cursor is not None
        ]
        if len(points) < 5:
            continue
        values = np.array(points) * size
        total += float(((values - values.mean(axis=0)) ** 2).sum())
        count += len(values)
    return math.sqrt(total / count) if count else None


def _timeline(session: Session, outputs: list[EngineOutput], mark_t: float, around: float):
    """Linhas (tempo relativo, origem, texto) com o que mudou perto de uma marca."""
    lines = []
    for label, states, commands in (
        ("gravado", [f.state for f in session.frames], [f.commands for f in session.frames]),
        ("agora  ", [o.state for o in outputs], [o.commands for o in outputs]),
    ):
        mode, repeated = None, {}
        for i, frame in enumerate(session.frames):
            dt = frame.hands.t - mark_t
            if abs(dt) > around:
                continue
            if states[i].mode is not mode:
                mode = states[i].mode
                lines.append((dt, label, f"modo {mode.value}"))
            for command in commands[i]:
                name = type(command).__name__
                if name in CONTINUOUS:
                    repeated[name] = repeated.get(name, 0) + 1
                    continue
                detail = getattr(command, "throw", None) or getattr(command, "action", None)
                lines.append((dt, label, name + (f" ({detail.value})" if detail else "")))
        if repeated:
            summary = ", ".join(f"{n} x{c}" for n, c in repeated.items())
            lines.append((around, label, f"no trecho: {summary}"))
    return sorted(lines, key=lambda line: line[0])


def report(session: Session, outputs: list[EngineOutput], around: float = 2.0) -> str:
    frames = session.frames
    out = [
        f"Gravação de {session.header.get('started', '?')} "
        f"(airken {session.header.get('app', '?')}, {session.header.get('platform', '?')})"
    ]
    if session.end is None:
        out.append("Aviso: a gravação não foi encerrada direito; lida até onde deu.")
    elif session.end.get("limit"):
        out.append("Aviso: a gravação parou sozinha no limite de tempo.")
    if not frames:
        return "\n".join([*out, "Nenhum quadro gravado."])

    intervals = _intervals(session)
    duration = frames[-1].hands.t - frames[0].hands.t
    fps = 1 / median(intervals) if intervals else 0.0
    gaps = [g for g in intervals if g > GAP]
    with_hand = sum(1 for f in frames if f.hands.hands)
    enabled = sum(1 for f in frames if f.enabled)
    portrait = sum(1 for f in frames if f.hands.aspect < 1)
    out += [
        f"Duração: {duration:.1f} s · {len(frames)} quadros · {fps:.1f} fps (mediana)",
        f"Engasgos (> {GAP * 1000:.0f} ms): {len(gaps)}"
        + (f", o maior de {max(gaps) * 1000:.0f} ms" if gaps else ""),
        f"Mão visível em {with_hand / len(frames):.0%} dos quadros · "
        f"controle ligado em {enabled / len(frames):.0%} · "
        f"câmera em retrato em {portrait / len(frames):.0%}",
        "",
        f"{'Comandos':<16}{'gravado':>10}{'agora':>10}",
    ]
    old = _counts([f.commands for f in frames])
    new = _counts([o.commands for o in outputs])
    out += [f"{name:<16}{old[name]:>10}{new[name]:>10}" for name in sorted(old | new)]
    if not old and not new:
        out.append("(nenhum)")
    if any(old[name] for name in BIG):
        out.append(f"Obs.: {', '.join(BIG)} vêm dos gestos grandes, que não são reproduzidos.")

    recorded, current = [f.state for f in frames], [o.state for o in outputs]
    times_old, times_new = _mode_times(session, recorded), _mode_times(session, current)
    out += ["", f"{'Tempo por modo':<16}{'gravado':>10}{'agora':>10}"]
    out += [
        f"{m.value:<16}{times_old[m]:>8.1f} s{times_new[m]:>8.1f} s"
        for m in Mode
        if times_old[m] or times_new[m]
    ]

    screen = session.header.get("meta", {}).get("screen")
    size, unit = ((1000.0, 1000.0), "milésimos da tela")
    if isinstance(screen, list) and len(screen) == 2:
        size, unit = (float(screen[0]), float(screen[1])), "px"
    segments = _still_segments(frames)
    values = [_jitter(segments, s, size) for s in (recorded, current)]
    shown = ["sem dados" if v is None else f"{v:.1f} {unit}" for v in values]
    out += ["", f"Tremor com a mão parada (RMS): gravado {shown[0]} · agora {shown[1]}"]

    clicks = Counter(e.data.get("magnet") for e in session.events if e.kind == "click")
    if clicks:
        parts = [f"{text} {clicks[key]}" for key, text in MAGNET.items() if clicks[key]]
        out.append(f"Ímã em {clicks.total()} cliques: {', '.join(parts)}")

    out.append("")
    if not session.marks:
        out.append('Nenhuma marca "deu errado" na gravação.')
    for number, mark in enumerate(session.marks, 1):
        note = f": {mark.note}" if mark.note else ""
        out.append(f"Marca {number} aos {mark.t - frames[0].hands.t:.1f} s{note}")
        out += [
            f"  {dt:+6.2f} s  {label}  {text}"
            for dt, label, text in _timeline(session, outputs, mark.t, around)
        ]
    return "\n".join(out)


def write_csv(path: Path, session: Session, outputs: list[EngineOutput]) -> None:
    def cells(state: EngineState, commands) -> list:
        x, y = state.cursor or ("", "")
        names = " ".join(type(c).__name__ for c in commands)
        return [state.mode.value, x, y, round(state.pinch, 3), names]

    columns = ("modo", "x", "y", "pinca", "comandos")
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
            ["t", "ligado", "maos"]
            + [f"gravado_{c}" for c in columns]
            + [f"agora_{c}" for c in columns]
        )
        start = session.frames[0].hands.t if session.frames else 0.0
        for frame, output in zip(session.frames, outputs, strict=True):
            writer.writerow(
                [round(frame.hands.t - start, 4), int(frame.enabled), len(frame.hands.hands)]
                + cells(frame.state, frame.commands)
                + cells(output.state, output.commands)
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m airken.replay", description=__doc__)
    parser.add_argument("file", type=Path, help="gravação .jsonl.gz")
    parser.add_argument("--set", action="append", default=[], metavar="secao.campo=valor")
    parser.add_argument("--around-marks", type=float, default=2.0, metavar="SEGUNDOS")
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args(argv)
    try:
        session = load_session(args.file)
        config = session.config()
        for text in args.set:
            apply_override(config, text)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2
    outputs = replay(session, config)
    print(report(session, outputs, args.around_marks))
    if args.csv:
        write_csv(args.csv, session, outputs)
        print(f"\nCSV salvo em {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
