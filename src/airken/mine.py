"""O que a pessoa criou: gestos próprios, macros, os lugares do anel e as ações por programa.

Fica em ``mine.json``, separado dos ajustes. De um gesto próprio guardam-se só medidas da mão
(dedos esticados, distâncias), nunca imagem.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

log = logging.getLogger(__name__)

MOST = 12  # gestos próprios; com mais, eles começam a se parecer entre si
MOST_MACROS, MOST_STEPS = 24, 60


@dataclass(frozen=True, slots=True)
class OwnGesture:
    id: str  # "own:1"
    name: str
    shape: tuple[float, ...]  # medidas de ``airken.gestures.own``
    points: tuple[tuple[float, float], ...] = ()  # os 21 pontos, em metros, para desenhar
    action: str = ""


@dataclass(frozen=True, slots=True)
class AppRules:
    """Um programa e o que muda nele: gesto → ação. ``""`` como ação = nada, só ali."""

    exe: str  # em minúsculas, como "chrome.exe"
    name: str
    actions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Macro:
    """Passos em ordem: ações como as dos menus, mais ``text:`` e ``wait:segundos``."""

    id: str  # "macro:1"
    name: str
    steps: tuple[str, ...] = ()


class Mine:
    """Lido pela thread dos gestos e mudado pela interface: cada mudança troca a tupla inteira."""

    def __init__(self, path: Path | None = None, front: Callable[[], str] = lambda: "") -> None:
        self._path = path
        self._front = front
        self.gestures: tuple[OwnGesture, ...] = ()
        self.apps: tuple[AppRules, ...] = ()
        self.labels: dict[str, str] = {}  # nome dos programas escolhidos como ação
        self.macros: tuple[Macro, ...] = ()
        self.rings: dict[str, dict[int, str]] = {}  # menu: lugar → ação; "" = vazio
        self._load()

    # --- gestos ---

    def action(self, gesture: str, usual: str) -> str:
        """O que o gesto faz agora, no programa em primeiro plano."""
        if self.apps:
            exe = self._front()
            for rules in self.apps:
                if rules.exe == exe:
                    return rules.actions.get(gesture, usual)
        return usual

    def own_action(self, gesture: str) -> str:
        return next((self.action(g.id, g.action) for g in self.gestures if g.id == gesture), "")

    def add(
        self, name: str, shape: tuple[float, ...], points: tuple[tuple[float, float], ...] = (),
        action: str = "",
    ) -> OwnGesture:  # fmt: skip
        used = {gesture.id for gesture in self.gestures}
        fresh = next(f"own:{n}" for n in range(1, MOST + 2) if f"own:{n}" not in used)
        made = OwnGesture(fresh, name.strip()[:40] or "Meu gesto", shape, points, action)
        self.gestures = (*self.gestures, made)
        self.save()
        return made

    def change(self, gesture: str, **changes: str) -> None:
        self.gestures = tuple(
            replace(g, **changes) if g.id == gesture else g for g in self.gestures
        )
        self.save()

    def remove(self, gesture: str) -> None:
        self.gestures = tuple(g for g in self.gestures if g.id != gesture)
        # O número pode ser reusado: a regra antiga não pode cair no gesto novo
        self.apps = tuple(
            replace(r, actions={k: v for k, v in r.actions.items() if k != gesture})
            for r in self.apps
        )
        self.save()

    # --- por programa ---

    def rules(self, exe: str) -> AppRules | None:
        return next((rules for rules in self.apps if rules.exe == exe), None)

    def add_app(self, exe: str, name: str) -> None:
        if exe and self.rules(exe.lower()) is None:
            self.apps = (*self.apps, AppRules(exe.lower(), name))
            self.save()

    def remove_app(self, exe: str) -> None:
        self.apps = tuple(rules for rules in self.apps if rules.exe != exe)
        self.save()

    def set_rule(self, exe: str, gesture: str, action: str | None) -> None:
        """``None`` volta a seguir o que vale em todos os programas."""

        def changed(rules: AppRules) -> AppRules:
            actions = {k: v for k, v in rules.actions.items() if k != gesture}
            if action is not None:
                actions[gesture] = action
            return replace(rules, actions=actions)

        self.apps = tuple(changed(r) if r.exe == exe else r for r in self.apps)
        self.save()

    def name_action(self, action: str, label: str) -> None:
        self.labels = {**self.labels, action: label}
        self.save()

    # --- anel ---

    def set_slot(self, menu: str, slot: int, action: str | None) -> None:
        """``None`` devolve o lugar ao automático."""
        ring = {k: v for k, v in self.rings.get(menu, {}).items() if k != slot}
        if action is not None:
            ring[slot] = action
        self.rings = {**self.rings, menu: ring}
        self.save()

    def reset_ring(self, menu: str) -> None:
        self.rings = {k: v for k, v in self.rings.items() if k != menu}
        self.save()

    # --- macros ---

    def macro(self, which: str) -> Macro | None:
        return next((m for m in self.macros if m.id == which), None)

    def add_macro(self, name: str, steps: tuple[str, ...] = ()) -> Macro | None:
        if len(self.macros) >= MOST_MACROS:
            return None
        used = {macro.id for macro in self.macros}
        fresh = next(f"macro:{n}" for n in range(1, MOST_MACROS + 2) if f"macro:{n}" not in used)
        made = Macro(fresh, name.strip()[:40] or "Macro", steps[:MOST_STEPS])
        self.macros = (*self.macros, made)
        self.save()
        return made

    def change_macro(
        self, which: str, name: str | None = None, steps: tuple[str, ...] | None = None
    ) -> None:
        def changed(macro: Macro) -> Macro:
            title = macro.name if name is None else name.strip()[:40] or macro.name
            return Macro(which, title, macro.steps if steps is None else steps[:MOST_STEPS])

        self.macros = tuple(changed(m) if m.id == which else m for m in self.macros)
        self.save()

    def remove_macro(self, which: str) -> None:
        """Apaga e tira de onde era usada; o número pode voltar em outra macro."""
        self.macros = tuple(m for m in self.macros if m.id != which)
        self.gestures = tuple(
            replace(g, action="") if g.action == which else g for g in self.gestures
        )
        self.apps = tuple(
            replace(r, actions={k: "" if v == which else v for k, v in r.actions.items()})
            for r in self.apps
        )
        self.rings = {
            menu: {slot: action for slot, action in ring.items() if action != which}
            for menu, ring in self.rings.items()
        }
        self.save()

    def names(self) -> dict[str, str]:
        """Nome de cada ação que só a pessoa conhece."""
        return {**self.labels, **{macro.id: macro.name for macro in self.macros}}

    # --- disco ---

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            self.gestures = tuple(_gesture(item) for item in data.get("gestures", ()))[:MOST]
            self.apps = tuple(
                AppRules(str(r["exe"]), str(r["name"]), _texts(r["actions"]))
                for r in data.get("apps", ())
            )
            self.labels = _texts(data.get("labels", {}))
            self.macros = tuple(
                Macro(str(m["id"]), str(m["name"]), tuple(str(s) for s in m["steps"]))
                for m in data.get("macros", ())
            )[:MOST_MACROS]
            self.rings = {
                str(menu): {int(k): str(v) for k, v in ring.items() if 0 <= int(k) < 8}
                for menu, ring in data.get("rings", {}).items()
            }
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            log.warning("Gestos próprios ilegíveis; começando do zero", exc_info=True)

    def save(self) -> None:
        if self._path is None:
            return
        data = {
            "gestures": [asdict(g) for g in self.gestures],
            "apps": [asdict(r) for r in self.apps],
            "labels": self.labels,
            "macros": [asdict(m) for m in self.macros],
            "rings": self.rings,
        }
        try:
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            temporary.replace(self._path)
        except OSError:
            log.warning("Não foi possível salvar os gestos próprios", exc_info=True)


def _texts(data: dict) -> dict[str, str]:
    return {str(k): str(v) for k, v in data.items()}


def _gesture(item: dict) -> OwnGesture:
    return OwnGesture(
        str(item["id"]),
        str(item["name"]),
        tuple(float(v) for v in item["shape"]),
        tuple((float(x), float(y)) for x, y in item["points"]),
        str(item["action"]),
    )
