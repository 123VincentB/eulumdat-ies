class IESTypeError(ValueError):
    """Raised when the IES file is not Type C (photometric_type != 1)."""


class IESParseError(ValueError):
    """Raised when the IES file is malformed or cannot be parsed."""
