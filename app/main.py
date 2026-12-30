import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import install_auth
from app.cloud import SupabaseCloud, TenantPipelines, request_identity
from app.config import Settings
from app.document_view import PRIVATE_HEADERS, describe_document, original_document
from app.models import Models
from app.pipeline import Pipeline
from app.providers import ModelProviderError, ModelSelectionError
from app.store import Store
from app.streaming import question_events

logger = logging.getLogger(__name__)
IDENTITY_DEPENDENCY = Depends(request_identity)


class WebAssets(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if not path.startswith("pdfjs/"):
            response.headers["Cache-Control"] = "no-store"
        return response


def create_app(settings=None, models=None):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        if settings.auth_mode not in {"local", "supabase"}:
            raise ValueError("Unknown authentication mode")
        provider = models or Models(settings)
        app.state.cloud = (
            SupabaseCloud(settings) if settings.auth_mode == "supabase" else None
        )
        app.state.tenants = (
            TenantPipelines(settings, provider, app.state.cloud)
            if app.state.cloud
            else None
        )
        app.state.provider = provider
        store = None if app.state.cloud else Store(settings)
        app.state.pipeline = Pipeline(settings, store, provider) if store else None
        try:
            yield
        finally:
            if store:
                store.db.close()
            if app.state.tenants:
                app.state.tenants.close()
            if models is None:
                provider.close()

    application = FastAPI(
        title="DOC.ai — Document Intelligence",
        version="0.1.0",
        lifespan=lifespan,
    )

    install_auth(application, settings)

    @application.middleware("http")
    async def cloud_security(request, call_next):
        if settings.auth_mode == "supabase" and request.url.path.startswith("/v1/"):
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                origin = request.headers.get("origin")
                expected = (settings.public_origin or str(request.base_url)).rstrip("/")
                if (origin and origin.rstrip("/") != expected) or request.headers.get(
                    "sec-fetch-site"
                ) == "cross-site":
                    return JSONResponse(
                        {"detail": "Cross-site request rejected"}, status_code=403
                    )
            response = await call_next(request)
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
        return await call_next(request)

    def scoped_pipeline(identity):
        return (
            application.state.tenants.get(identity)
            if identity
            else application.state.pipeline
        )

    web_dir = Path(__file__).parent / "web"
    application.mount("/assets", WebAssets(directory=web_dir), name="assets")

    @application.get("/", include_in_schema=False)
    def website():
        return FileResponse(
            web_dir / "index.html", headers={"Cache-Control": "no-store"}
        )

    @application.post("/v1/ingest")
    def ingest(
        file: Annotated[UploadFile, File()],
        identity=IDENTITY_DEPENDENCY,
        strategy: Literal["fixed", "recursive", "semantic"] = Form("recursive"),
        chunk_size: int = Form(800, ge=64, le=4000),
        overlap: int = Form(100, ge=0),
        chunk_unit: Literal["characters", "words"] = Form("characters"),
    ):
        raw = file.file.read(settings.max_upload_bytes + 1)
        if len(raw) > settings.max_upload_bytes:
            raise HTTPException(413, "Upload limit: 20 MiB")
        name = Path((file.filename or "document.txt").replace("\\", "/")).name
        try:
            pipeline = scoped_pipeline(identity)
            if identity:
                return application.state.tenants.ingest(
                    identity,
                    pipeline,
                    name,
                    raw,
                    strategy,
                    chunk_size,
                    overlap,
                    chunk_unit,
                )
            return pipeline.ingest(name, raw, strategy, chunk_size, overlap, chunk_unit)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            logger.exception("Ingestion failed")
            raise HTTPException(
                503, "Ingestion failed; check storage and model services"
            ) from exc

    @application.get("/v1/documents")
    def documents(identity=IDENTITY_DEPENDENCY):
        pipeline = scoped_pipeline(identity)
        with pipeline.lock:
            return {"documents": pipeline.store.documents()}

    @application.get("/v1/benchmark", include_in_schema=False)
    def benchmark_report(identity=IDENTITY_DEPENDENCY):
        if identity:
            return JSONResponse(
                {"status": "not_run", "records": []}, headers=PRIVATE_HEADERS
            )
        path = Path(settings.benchmark_report)
        if not path.exists():
            return JSONResponse(
                {"status": "not_run", "records": []}, headers=PRIVATE_HEADERS
            )
        try:
            if path.stat().st_size > 4 * 1024 * 1024:
                raise ValueError("Benchmark report exceeds size limit")
            report = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            raise HTTPException(503, "Benchmark report is unavailable") from exc
        return JSONResponse(report, headers=PRIVATE_HEADERS)

    @application.get("/v1/models", include_in_schema=False)
    def answer_models(refresh: bool = False, identity=IDENTITY_DEPENDENCY):
        provider = application.state.provider
        if hasattr(provider, "available_models"):
            try:
                return JSONResponse(
                    provider.available_models(refresh), headers=PRIVATE_HEADERS
                )
            except ModelProviderError as exc:
                raise HTTPException(503, str(exc)) from None
        return JSONResponse(
            {
                "models": [
                    {
                        "provider": "local",
                        "id": settings.generation_model,
                        "label": settings.generation_model,
                    }
                ],
                "default": {"provider": "local", "model": settings.generation_model},
                "navigator": {"configured": False, "available": False},
                "notices": [],
            },
            headers=PRIVATE_HEADERS,
        )

    @application.get("/v1/documents/{document_id}", include_in_schema=False)
    def document_detail(document_id: str, identity=IDENTITY_DEPENDENCY):
        pipeline = scoped_pipeline(identity)
        with pipeline.lock:
            data = describe_document(pipeline.store, document_id)
        return JSONResponse(data, headers=PRIVATE_HEADERS)

    @application.get("/v1/documents/{document_id}/original", include_in_schema=False)
    def document_original(document_id: str, identity=IDENTITY_DEPENDENCY):
        pipeline = scoped_pipeline(identity)
        with pipeline.lock:
            return original_document(pipeline.store, document_id)

    @application.post("/v1/ask")
    def ask(request: Question, http_request: Request, identity=IDENTITY_DEPENDENCY):
        pipeline = scoped_pipeline(identity)
        if identity:
            application.state.tenants.rate_limit(("ask", identity.user_id), limit=12)
        if "text/event-stream" in http_request.headers.get("accept", ""):
            return StreamingResponse(
                question_events(pipeline, request),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
            )
        try:
            return pipeline.ask(
                request.question,
                request.mode,
                request.dense_weight,
                document_id=request.document_id,
                provider=request.provider,
                model=request.model,
                detail=request.detail,
            )
        except ModelSelectionError as exc:
            raise HTTPException(422, str(exc)) from None
        except ModelProviderError as exc:
            raise HTTPException(503, str(exc)) from None
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except Exception as exc:
            logger.exception("Question answering failed")
            raise HTTPException(
                503, "Question answering failed; check storage and model services"
            ) from exc

    return application


class Question(BaseModel):
    detail: Literal["brief", "detailed", "comprehensive"] = "detailed"
    provider: Literal["local", "navigator"] = "local"
    model: str | None = Field(default=None, min_length=1, max_length=200, pattern=r"\S")
    question: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    mode: Literal["hybrid", "dense", "sparse"] = "hybrid"
    dense_weight: float = Field(default=0.7, ge=0, le=1)
    document_id: str | None = Field(default=None, min_length=1, max_length=128)


app = create_app()
