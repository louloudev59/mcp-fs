"""Fournisseurs d'intelligence artificielle."""

from .base import AIError, AIProvider, Chunk
from .france_student import FranceStudentProvider

__all__ = ["AIError", "AIProvider", "Chunk", "FranceStudentProvider"]
