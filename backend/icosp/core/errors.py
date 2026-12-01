from fastapi import Request


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.field = field


def success(request: Request, data: dict) -> dict:
    return {"request_id": request.state.request_id, "data": data}
