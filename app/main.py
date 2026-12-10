import json
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .sessions import Sessions
from .validation import EventError, validate_event


logger = logging.getLogger(__name__)


def reject_constant(value):
    raise ValueError(f"Invalid JSON constant {value}")


def create_app():
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    sessions = Sessions()

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.post("/decide")
    async def decide(request: Request):
        try:
            try:
                event = json.loads(await request.body(), parse_constant=reject_constant)
            except (ValueError, RecursionError):
                raise EventError("MALFORMED_JSON") from None
            if not isinstance(event, dict):
                raise EventError("MALFORMED_JSON")
            validate_event(event)
            status, body = await sessions.submit(event)
            return JSONResponse(body, status_code=status)
        except EventError as error:
            return JSONResponse({"error": error.code}, status_code=error.status)
        except Exception:
            logger.exception("Could not answer /decide")
            return JSONResponse({"error": "INVALID_FIELD"}, status_code=400)

    return app


app = create_app()
