"""Contexto: os mesmos poucos gestos fazem o que o app em primeiro plano pede.

O observador fica em ``airken.context.watcher`` e é importado de lá.
"""

from airken.context.mapper import ContextMapper

__all__ = ["ContextMapper"]
