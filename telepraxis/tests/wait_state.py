"""Poll the same application predicate under the public no-eval CSP."""
import time

def wait_until(page, expression, timeout=10000):
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        if page.evaluate(expression):
            return
        page.wait_for_timeout(50)
    raise AssertionError("Timed out waiting for " + expression)
