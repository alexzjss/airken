"""Gestos: transforma quadros de mão em comandos, sem E/S nem relógio."""

from airken.gestures.engine import GestureEngine
from airken.gestures.training import TrainingSession, TrainingStatus

__all__ = ["GestureEngine", "TrainingSession", "TrainingStatus"]
