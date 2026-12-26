"""Named errors, so that each caller can decide what to do."""


class WaterGuardError(Exception):
    """The base of all errors that this product raises on purpose."""


class UnknownPipeError(WaterGuardError):
    """The network has no pipe with this name. Ask the engineer."""


class UnknownUnitError(WaterGuardError):
    """The pressure unit is not known. Ask the engineer."""


class NetworkFileError(WaterGuardError):
    """The network file is missing or cannot be read."""


class SolverError(WaterGuardError):
    """The solver gave no trustworthy result. The verdict must be "cannot tell"."""


class SolverTimeoutError(SolverError):
    """The solver did not finish in its time limit."""


class ModelUnavailableError(WaterGuardError):
    """The language model gave no complete answer. Read the question with rules instead."""
