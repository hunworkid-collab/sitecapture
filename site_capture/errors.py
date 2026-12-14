class CaptureError(Exception):
    pass


class ChromeNotFoundError(CaptureError):
    pass


class ChromeLaunchError(CaptureError):
    pass


class CdpError(CaptureError):
    def __init__(
        self,
        message: str,
        *,
        method: str | None = None,
        data: object = None,
    ) -> None:
        super().__init__(message)
        self.method = method
        self.data = data


class CdpTimeoutError(CdpError):
    pass


class BrowserDisconnectedError(CdpError):
    pass


class BrowserRecoveryError(CdpError):
    pass


class SearchBoxNotFoundError(CaptureError):
    pass


class CaptureAreaNotFoundError(CaptureError):
    pass


class UserActionRequiredError(CaptureError):
    pass


class RunCancelled(CaptureError):
    pass
