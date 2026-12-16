class LLMRuntimeError(RuntimeError):
    def __init__(self, message, code="LLM_RUNTIME_ERROR", status_code=503):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
