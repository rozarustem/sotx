class BusinessError(Exception):
    """Rule violation raised by a service. `code` is an i18n key shown to the user."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail
