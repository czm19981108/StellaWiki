"""Safe error summaries shared by workers and lightweight tests."""


def failure_summary(exc: Exception) -> str:
    name = type(exc).__name__
    constraint = getattr(exc, "constraint_name", None)
    if constraint:
        return f"{name}: constraint={constraint}"
    if isinstance(exc, RuntimeError):
        return f"{name}: {exc}"
    return name
