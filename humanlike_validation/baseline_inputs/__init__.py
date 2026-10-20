"""Offline baseline projections reusing the four existing scoring protocols."""
from .study import load_study
from .runner import prepare_inputs

__all__ = ["load_study", "prepare_inputs"]
