import os
import time


class JobTimeout(Exception):
    pass


class Deadline:
    """Cooperative wall-clock deadline for pipeline jobs."""

    def __init__(self, seconds: float | None = None):
        limit = seconds if seconds is not None else float(os.getenv("JOB_TIMEOUT_S", "90"))
        self.t_end = time.monotonic() + limit

    def check(self) -> None:
        if time.monotonic() > self.t_end:
            raise JobTimeout("Analysis exceeded the time limit.")
