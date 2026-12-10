"""AGX 4.0 Layer 5 Automation Layer — job locking, idempotency, and promise guards."""

from agx_env.automation.job_runner import IdempotentJobRunner, detect_unbacked_promise

__all__ = ["IdempotentJobRunner", "detect_unbacked_promise"]
