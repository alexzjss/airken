"""Não perturbe. Importável apenas no Windows.

O Windows não oferece um caminho oficial para isto. Usa-se a mesma interface interna do painel
de Configurações e, como ela pode mudar, só se acredita no que se lê de volta.
"""

from __future__ import annotations

import logging
import time
from ctypes import HRESULT, POINTER, c_wchar_p

log = logging.getLogger(__name__)

SETTINGS = "{F53321FA-34F8-4B7F-B9A3-361877CB94CF}"
INTERFACE = "{6BFF4732-81EC-4FFB-AE67-B6C1BC29631F}"
OFF, ON = "Microsoft.QuietHoursProfile.Unrestricted", "Microsoft.QuietHoursProfile.PriorityOnly"
SETTLES = 1.5  # s


def _settings():
    from comtypes import COMMETHOD, GUID, IUnknown, client

    class QuietHoursSettings(IUnknown):
        _iid_ = GUID(INTERFACE)
        _methods_ = [
            COMMETHOD([], HRESULT, "get_UserSelectedProfile", (["out"], POINTER(c_wchar_p))),
            COMMETHOD([], HRESULT, "put_UserSelectedProfile", (["in"], c_wchar_p)),
        ]

    return client.CreateObject(GUID(SETTINGS), interface=QuietHoursSettings)


def read() -> bool | None:
    try:
        return _settings().get_UserSelectedProfile() != OFF
    except Exception:
        log.debug("Não perturbe indisponível", exc_info=True)
        return None


def write(on: bool) -> bool:
    try:
        settings = _settings()
        settings.put_UserSelectedProfile(ON if on else OFF)
        # A mudança passa por outro processo: a leitura pode vir antes dela
        end = time.monotonic() + SETTLES
        while (settings.get_UserSelectedProfile() != OFF) != on:
            if time.monotonic() > end:
                return False
            time.sleep(0.05)
        return True
    except Exception:
        log.warning("Não foi possível mudar o Não perturbe", exc_info=True)
        return False
