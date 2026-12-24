"""Errors that end a step with a reason instead of a guess."""


class DoctorError(Exception):
    unsure = False                 # True: only the answer is missing, and SAP may have done it all the same

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Refused(DoctorError):
    """The request is outside what SAP Doctor may do. Nothing was sent to SAP."""


class ReadFailed(DoctorError):
    """SAP was asked but gave no trustworthy answer."""


# After these, every other read would fail in the same way, so a longer search stops at once.
NO_FURTHER = frozenset({
    "NOT_RUNNING", "NO_SAP_GUI", "SCRIPTING_OFF", "NOT_LOGGED_ON", "WHICH_SYSTEM", "TOO_MANY_WINDOWS", "NO_NEW_WINDOW", "WRONG_CODE",
    "OLD_WORKER", "NOT_SET_UP", "NO_POWERSHELL", "BUSY", "TIMEOUT", "FIX_IS_OPEN", "CLOSING", "READ_LIMIT", "LOOK_ONLY"})
