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


class NoAccess(Forbidden):
    """The caller may not open this project, because nobody gave them access to it yet
    (services/access.py). The web app shows them the page where they ask for it."""

    def __init__(self, key: str, name: str) -> None:
        super().__init__(f"You don't have access to {name} yet. Open LUMINA and ask for it.")
        self.project = {"key": key, "name": name}
