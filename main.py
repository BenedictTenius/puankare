"""ASGI entry point and local launcher."""

from src.services.api import app

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8410, access_log=False)
