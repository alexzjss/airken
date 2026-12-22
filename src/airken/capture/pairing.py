"""Pareamento persistido: o celular lê o QR uma vez e continua valendo nas próximas execuções."""

from __future__ import annotations

import hmac
import json
import logging
import secrets
from pathlib import Path

from airken.capture.cert import write_private
from airken.config import data_dir

log = logging.getLogger(__name__)


class Pairing:
    """Segredo, endereço preferido e se algum celular já conectou.

    Porta e IP estáveis importam: mudando o endereço, o celular perde o que guardou.
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or data_dir() / "pairing.json"
        self.token = ""
        self.port = 0
        self.host = ""
        self.paired = False
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(data.get("token"), str) and len(data["token"]) >= 32:
                self.token = data["token"]
            if type(data.get("port")) is int and 0 < data["port"] < 65536:
                self.port = data["port"]
            if isinstance(data.get("host"), str):
                self.host = data["host"]
            self.paired = data.get("paired") is True and bool(self.token)
        except (OSError, ValueError, AttributeError):
            pass
        if not self.token:
            self.rotate()

    def matches(self, given: str) -> bool:
        # Tempo constante: a demora da resposta não pode revelar o segredo aos poucos.
        return hmac.compare_digest(given.encode("utf-8", "replace"), self.token.encode())

    def rotate(self) -> None:
        self.token = secrets.token_urlsafe(32)
        self.paired = False
        self.save()

    def save(self) -> None:
        data = {"token": self.token, "port": self.port, "host": self.host, "paired": self.paired}
        try:
            write_private(self._path, json.dumps(data).encode())
        except OSError:
            # Sem disco ainda funciona, só pede o QR de novo na próxima vez.
            log.warning("Não foi possível salvar o pareamento", exc_info=True)
