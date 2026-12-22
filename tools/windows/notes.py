"""Mostra o trecho do NOVIDADES.md de uma versão: ``python notes.py 0.2.0``."""

import re
import sys
from pathlib import Path


def notes(version: str) -> str:
    text = (Path(__file__).parents[2] / "NOVIDADES.md").read_text("utf-8")
    found = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return found[1].strip() if found else ""


if __name__ == "__main__":
    body = notes(sys.argv[1])
    if not body:
        raise SystemExit(f"NOVIDADES.md não fala da versão {sys.argv[1]}")
    sys.stdout.reconfigure(encoding="utf-8")
    print(body)
