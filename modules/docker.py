"""backupmanager module: docker — turns on the Docker page (screens from container_common)."""
MODULE_VERSION = 1


def register(app, view_id: str) -> None:
    app.loaded_modules["container_common"].attach(app, view_id, "docker")


def on_show(app, view_id: str) -> None:
    app.loaded_modules["container_common"].show(app, view_id)
