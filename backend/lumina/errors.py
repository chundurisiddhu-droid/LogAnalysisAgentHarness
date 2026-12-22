"""Errors raised by services. The API turns them into HTTP responses."""


class LuminaError(Exception):
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class Invalid(LuminaError):
    status_code = 422


class NotFound(LuminaError):
    status_code = 404


class Conflict(LuminaError):
    status_code = 409


class Forbidden(LuminaError):
    status_code = 403
