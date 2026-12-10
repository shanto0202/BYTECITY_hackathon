import asyncio
import json
import logging
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .bank import PROCESSING_FAILED
from .sessions import Sessions
from .validation import EventError, validate_event


logger = logging.getLogger(__name__)
REQUEST_TIMEOUT = 6.75
PROCESSING_TIMEOUT = 6.5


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
        deadline = monotonic() + PROCESSING_TIMEOUT
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                try:
                    event = json.loads(await request.body(), parse_constant=reject_constant)
                except (ValueError, RecursionError):
                    raise EventError("MALFORMED_JSON") from None
                if not isinstance(event, dict):
                    raise EventError("MALFORMED_JSON")
                validate_event(event)
                status, body = await sessions.submit(event, deadline)
                return JSONResponse(body, status_code=status)
        except EventError as error:
            return JSONResponse({"error": error.code}, status_code=error.status)
        except TimeoutError:
            return JSONResponse(PROCESSING_FAILED.body, status_code=PROCESSING_FAILED.status)
        except Exception:
            logger.exception("Could not answer /decide")
            return JSONResponse(PROCESSING_FAILED.body, status_code=PROCESSING_FAILED.status)

    return app


app = create_app()
