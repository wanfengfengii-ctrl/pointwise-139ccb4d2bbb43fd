"""双席信用办理的错误类型与响应标记。"""


class CreditError(Exception):
    """新办理的业务错误基类，携带 HTTP 状态与 error 码。"""

    status = 409

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class CreditFormat(CreditError):
    """请求格式错误：400。"""

    status = 400


class CreditNotFound(CreditError):
    """未知引用：404。"""

    status = 404


class CreditConflict(CreditError):
    """业务冲突（改参、串组串席、改判、失格等）：409。"""

    status = 409


class CreditAccepted:
    """非 200 的成功响应标记（当前仅 /close 欠席返回 202）。"""

    def __init__(self, status, payload):
        self.status = status
        self.payload = payload
