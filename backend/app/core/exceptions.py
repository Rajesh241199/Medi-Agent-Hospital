class AppException(Exception):

    def __init__(
        self,
        message: str,
        error_code: str,
        status_code: int = 500,
    ):

        super().__init__(message)

        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class DatabaseException(AppException):

    def __init__(self):

        super().__init__(
            message="The database is temporarily unavailable.",
            error_code="DATABASE_UNAVAILABLE",
            status_code=503,
        )


class LLMException(AppException):

    def __init__(self):

        super().__init__(
            message="The local AI service is temporarily unavailable.",
            error_code="LLM_SERVICE_ERROR",
            status_code=503,
        )


class InvalidModelResponseException(AppException):

    def __init__(self):

        super().__init__(
            message="The AI service returned an invalid response.",
            error_code="INVALID_MODEL_RESPONSE",
            status_code=502,
        )


class AuthenticationException(AppException):

    def __init__(self):

        super().__init__(
            message="Authentication is required.",
            error_code="AUTHENTICATION_REQUIRED",
            status_code=401,
        )


class AuthorizationException(AppException):

    def __init__(self):

        super().__init__(
            message="Permission denied.",
            error_code="PERMISSION_DENIED",
            status_code=403,
        )


class ResourceNotFoundException(AppException):

    def __init__(self):

        super().__init__(
            message="The requested resource was not found.",
            error_code="RESOURCE_NOT_FOUND",
            status_code=404,
        )


class ConflictException(AppException):

    def __init__(self):

        super().__init__(
            message="The operation conflicts with an existing record.",
            error_code="RESOURCE_CONFLICT",
            status_code=409,
        )