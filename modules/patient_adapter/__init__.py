"""Independent patient simulators. Importing this package starts no services."""
from .contracts import PatientCaseView, PatientTurn, SpokenMessage


def create_patient(baseline_id, config=None, **kwargs):
    from .registry import create_patient as factory
    return factory(baseline_id, config, **kwargs)


__all__ = ["PatientCaseView", "PatientTurn", "SpokenMessage", "create_patient"]
