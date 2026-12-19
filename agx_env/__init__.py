"""AGX 4.0 Cross-Platform AI Operating Environment core package."""

VERSION = "4.2.0"

__all__ = ["VERSION"]


def _install_offline_guard() -> None:
    """Every AGX entry point imports agx_env, so the offline socket backstop is always in place.

    It is a no-op unless AGX_OFFLINE=1 / settings.offline_mode is active (see agx_env.core.net)."""
    try:
        from agx_env.core.net import install_offline_network_guard

        install_offline_network_guard()
    except Exception:
        pass


_install_offline_guard()
