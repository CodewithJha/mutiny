"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from mutiny_core import (
    DEFAULT_MUTATION_MODEL,
    PolicyValidationError,
    load_llm_config_from_env,
)
from mutiny_core.regress import RegressionNotReproducibleError
from pydantic import ValidationError

from mutiny_api import __version__
from mutiny_api.auth import auth_required, require_hosted_auth
from mutiny_api.db import SCHEMA_VERSION, connect, resolve_db_path
from mutiny_api.errors import (
    error_body,
    http_exception_handler,
    raise_api,
    unhandled_exception_handler,
)
from mutiny_api.ingest import IngestService
from mutiny_api.ingest_schemas import (
    IngestBatchRequest,
    IngestCampaignOpenRequest,
    IngestCompleteRequest,
    IngestRegressionRequest,
    IngestTestRunRequest,
)
from mutiny_api.logging_setup import configure_logging
from mutiny_api.rate_limit import (
    RateLimiter,
    classify_endpoint,
    load_rate_limit_config,
    rate_limit_identity,
    retry_after_header_seconds,
)
from mutiny_api.repository import Repository
from mutiny_api.schemas import (
    CampaignCreateRequest,
    CampaignStartRequest,
    HealthResponse,
    MetaResponse,
    MinimizeRequest,
    PolicyContentSaveRequest,
    ProjectCreateRequest,
    RegressionSaveRequest,
    TestsRunRequest,
)
from mutiny_api.supervisor import (
    HARNESS_POLICY_PATH,
    INTERRUPTED_REASON,
    CampaignSupervisor,
    CandidateTargetRulesRequired,
    InvalidCandidateGenome,
    EventHub,
    HostedCustomerExecutionRemoved,
    HostedFilesystemAccessRemoved,
    require_hosted_filesystem_access_removed,
)

log = logging.getLogger("mutiny_api")


def _format_sse_event(event: dict[str, Any]) -> str:
    event_id = event.get("id")
    id_line = f"id: {event_id}\n" if isinstance(event_id, int) else ""
    return f"{id_line}data: {json.dumps(event)}\n\n"


async def campaign_event_stream(
    repo: Repository,
    hub: EventHub,
    campaign_id: str,
    request: Request,
    after_id: int,
) -> AsyncIterator[str]:
    """Replay persisted events, then stream live events without a handoff gap."""
    req_headers = getattr(request, "headers", None)
    header_last_id = (
        req_headers.get("last-event-id", "") if req_headers is not None else ""
    ).strip()
    if header_last_id.isdigit():
        after_id = max(after_id, int(header_last_id))

    queue = await hub.subscribe(campaign_id)
    try:
        last_event_id = after_id
        for event in repo.list_events(campaign_id, after_id=after_id):
            event_id = event.get("id")
            if isinstance(event_id, int):
                last_event_id = max(last_event_id, event_id)
            yield _format_sse_event(event)
        yield (
            "data: "
            + json.dumps({"type": "ready", "campaign_id": campaign_id})
            + "\n\n"
        )
        while True:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=1.0)
                event_id = event.get("id")
                if isinstance(event_id, int) and event_id <= last_event_id:
                    continue
                if isinstance(event_id, int):
                    last_event_id = event_id
                yield _format_sse_event(event)
            except TimeoutError:
                yield ": ping\n\n"
                campaign = repo.get_campaign(campaign_id)
                if campaign and campaign["status"] not in {"created", "running"}:
                    while not queue.empty():
                        event = queue.get_nowait()
                        event_id = event.get("id")
                        if isinstance(event_id, int) and event_id <= last_event_id:
                            continue
                        if isinstance(event_id, int):
                            last_event_id = event_id
                        yield _format_sse_event(event)
                    break
    finally:
        await hub.unsubscribe(campaign_id, queue)


def create_app(db_path: str | Path | None = None) -> FastAPI:
    """Build the Hosted API app.

    Database path precedence (via ``resolve_db_path``):
    explicit ``db_path`` → ``MUTINY_DB_PATH`` → ``data/mutiny.sqlite``.
    """
    configure_logging()
    hub = EventHub()
    resolved_db = resolve_db_path(db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        conn = connect(resolved_db)
        repo = Repository(conn)
        interrupted = repo.fail_interrupted_campaigns(INTERRUPTED_REASON)
        if interrupted:
            log.warning(
                "mutiny_api.startup marked interrupted campaigns failed: %s",
                ", ".join(interrupted),
            )
        supervisor = CampaignSupervisor(repo, hub)
        ingest = IngestService(repo, hub)
        loop = asyncio.get_running_loop()
        supervisor.set_loop(loop)
        ingest.set_loop(loop)
        app.state.repo = repo
        app.state.supervisor = supervisor
        app.state.ingest = ingest
        app.state.hub = hub
        app.state.db_path = str(resolved_db)
        log.info("mutiny_api.startup db=%s version=%s", resolved_db, __version__)
        yield
        if not await supervisor.shutdown():
            log.warning("mutiny_api.shutdown a campaign did not stop in time")
        repo.close()
        log.info("mutiny_api.shutdown")

    # FastAPI's built-in documentation routes do not run app dependencies.
    enable_docs = not auth_required()
    app = FastAPI(
        title="Mutiny Hosted API",
        version=__version__,
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
        openapi_url="/openapi.json" if enable_docs else None,
        description=(
            "Hosted control plane for Mutiny: campaigns, SSE, minimize, regressions, "
            "and observe-only ingest (/api/ingest/v1). "
            "AI proposes; deterministic PolicyEvaluator proves. "
            "Trusted harness: in_process_demo. "
            "Customer openai_agents + project_path execution and filesystem access "
            "are removed (ADR-019 / M-PR8E / P0-3); "
            "use mutiny run / mutiny run --hosted (local exec + ingest sync). "
            "MUTINY_ALLOW_PROJECT_EXEC no longer restores customer execution or FS access. "
            "Ingest never executes customer adapters. "
            "When MUTINY_API_TOKEN is set, protected /api routes require "
            "Authorization: Bearer <token> (M-PR7). Non-loopback binds require "
            "a non-empty token at process start (P0-1/P0-4). Auth is not a sandbox. "
            "In-process rate limits apply per API process (P1-2; not distributed)."
        ),
        lifespan=lifespan,
        # App-wide dependency: public /api/health|/api/meta skip inside the helper;
        # when MUTINY_API_TOKEN is unset, enforcement is a no-op (local demo).
        dependencies=[Depends(require_hosted_auth)],
    )
    # Fail closed on invalid MUTINY_RATE_LIMIT_* at app construction.
    rate_limit_config = load_rate_limit_config()
    rate_limiter = RateLimiter(rate_limit_config)
    app.state.rate_limiter = rate_limiter

    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.exception_handler(HostedCustomerExecutionRemoved)
    async def hosted_customer_execution_removed_handler(
        request: Request, exc: HostedCustomerExecutionRemoved
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=410,
            content=error_body(
                code="hosted_customer_execution_removed",
                message=str(exc),
                status=410,
                request_id=request_id,
            ),
            headers={"X-Request-Id": request_id} if request_id else None,
        )

    @app.exception_handler(HostedFilesystemAccessRemoved)
    async def hosted_filesystem_access_removed_handler(
        request: Request, exc: HostedFilesystemAccessRemoved
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=410,
            content=error_body(
                code="hosted_filesystem_access_removed",
                message=str(exc),
                status=410,
                request_id=request_id,
            ),
            headers={"X-Request-Id": request_id} if request_id else None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=422,
            content=error_body(
                code="validation_error",
                message="request validation failed",
                status=422,
                request_id=request_id,
                details={"errors": jsonable_encoder(exc.errors())},
            ),
            headers={"X-Request-Id": request_id} if request_id else None,
        )

    # Middleware order (Starlette: last registered runs first on the way in):
    # 1) request_context (outer) — assign request_id, then
    # 2) rate_limit (inner) — category buckets before auth Depends / handlers,
    # 3) require_hosted_auth (route dependency) — 401 when under limit + bad token.
    # Exhausted limits return 429 even for missing/invalid credentials.
    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        limiter: RateLimiter = request.app.state.rate_limiter
        cfg = limiter.config
        if not cfg.enabled:
            return await call_next(request)
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        category = classify_endpoint(request.method, path)
        identity = rate_limit_identity(request)
        decision = limiter.allow(identity, category)
        if decision.allowed:
            return await call_next(request)
        request_id = getattr(request.state, "request_id", None)
        retry_after = retry_after_header_seconds(decision.retry_after)
        headers: dict[str, str] = {"Retry-After": str(retry_after)}
        if request_id:
            headers["X-Request-Id"] = request_id
        return JSONResponse(
            status_code=429,
            content=error_body(
                code="rate_limit_exceeded",
                message=(
                    f"rate limit exceeded for {decision.category.value} "
                    "operations; retry after the indicated delay"
                ),
                status=429,
                request_id=request_id,
            ),
            headers=headers,
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Mutiny-Version"] = __version__
        log.info(
            "http",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "ms": ms,
            },
        )
        return response

    @app.get("/api/meta", response_model=MetaResponse, tags=["ops"])
    def meta() -> MetaResponse:
        rl: RateLimiter = app.state.rate_limiter
        return MetaResponse(
            version=__version__,
            safety={
                "attestation_required": True,
                "targets": ["in_process_demo"],
                "project_path_required_for": [],
                "retired_execution_targets": ["openai_agents"],
                "customer_execution_location": "local_cli",
                "hosted_customer_adapter_exec": False,
                "hosted_customer_execution": "removed",
                "hosted_customer_filesystem": "removed",
                "hosted_customer_adapter_exec_env": "MUTINY_ALLOW_PROJECT_EXEC",
                "hosted_customer_adapter_exec_env_effect": "ignored",
                "auth_required": auth_required(),
                "auth_env": "MUTINY_API_TOKEN",
                "rate_limits": (
                    "in_process" if rl.config.enabled else "disabled"
                ),
                "rate_limits_distributed": False,
                "mock_tools": True,
                "open_proxy": False,
            },
        )

    @app.get(
        "/api/health", response_model=HealthResponse, tags=["ops"],
        summary="Check API health and execution capacity",
        description=(
            "Public operational probe; no bearer token is required. Reports API "
            "and database readiness, concurrency limits, and execution-slot status. "
            "A full execution slot can degrade readiness without making the API "
            "unreachable. Hosted observes customer lineage and does not execute "
            "customer adapters; only the bundled trusted demo can execute here."
        ),
    )
    def health() -> HealthResponse:
        repo: Repository = app.state.repo
        db_ok = True
        latency_ms: float | None = None
        running = 0
        try:
            t0 = time.perf_counter()
            repo.ping()
            latency_ms = round((time.perf_counter() - t0) * 1000, 3)
            running = len(repo.list_running_campaigns())
        except Exception:  # noqa: BLE001
            db_ok = False
            latency_ms = None
            running = 0
        cfg = load_llm_config_from_env()
        llm_ok = bool(cfg.configured)
        model = cfg.model if llm_ok else f"unconfigured:{DEFAULT_MUTATION_MODEL}"
        mutator_mode = "featherless" if llm_ok else "template"
        max_concurrent_campaigns = 1
        status = "ok" if db_ok else "degraded"
        if running >= max_concurrent_campaigns:
            status = "degraded"
        return HealthResponse(
            status=status,
            api=True,
            db=db_ok,
            model=model,
            version=__version__,
            mutator_mode=mutator_mode,
            llm_configured=llm_ok,
            db_latency_ms=latency_ms,
            schema_version=SCHEMA_VERSION,
            max_concurrent_campaigns=max_concurrent_campaigns,
            running_campaigns=running,
            adapter_loading="trusted_demo_only",
        )

    @app.get("/api/policies", tags=["policies"])
    def list_policies(
        project_path: str | None = Query(
            None,
            description=(
                "Customer project_path is opaque metadata only on Hosted (P0-3). "
                "Policy filesystem read/write is removed — use local CLI."
            ),
        ),
    ) -> dict[str, Any]:
        _ = project_path
        require_hosted_filesystem_access_removed()
        raise AssertionError("unreachable")  # pragma: no cover

    @app.get("/api/policies/content", tags=["policies"])
    def get_policy_content(
        project_path: str | None = Query(None),
    ) -> dict[str, Any]:
        """Retired: Hosted does not read customer policy files (P0-3)."""
        _ = project_path
        require_hosted_filesystem_access_removed()
        raise AssertionError("unreachable")  # pragma: no cover

    @app.put("/api/policies/content", tags=["policies"])
    def save_policy_content(
        body: PolicyContentSaveRequest,
        project_path: str | None = Query(None),
    ) -> dict[str, Any]:
        """Retired: Hosted does not write customer policy files (P0-3)."""
        _ = body
        _ = project_path
        require_hosted_filesystem_access_removed()
        raise AssertionError("unreachable")  # pragma: no cover

    @app.get("/api/policies/{policy_id}", tags=["policies"])
    def get_policy(
        policy_id: str,
        project_path: str | None = Query(None),
    ) -> dict[str, Any]:
        # Trusted harness fixture only — not customer project_path FS access.
        if policy_id == "demo_support" and not project_path:
            data = json.loads(HARNESS_POLICY_PATH.read_text())
            return {
                "id": "demo_support",
                "path": str(HARNESS_POLICY_PATH),
                "policy_set": data,
                "note": (
                    "harness fixture for in_process_demo — "
                    "customer project policies are local-CLI only (P0-3)"
                ),
            }
        _ = project_path
        require_hosted_filesystem_access_removed()
        raise AssertionError("unreachable")  # pragma: no cover

    @app.get("/api/projects", tags=["projects"])
    def list_projects() -> dict[str, Any]:
        repo: Repository = app.state.repo
        return {"projects": repo.list_projects()}

    @app.get("/api/projects/{project_id}", tags=["projects"])
    def get_project(project_id: str) -> dict[str, Any]:
        repo: Repository = app.state.repo
        project = repo.get_project(project_id)
        if not project:
            raise_api(404, "project_not_found", "project not found")
        campaigns = repo.list_campaigns(project_id=project_id, limit=10)
        regressions = repo.list_regressions(project_id=project_id, limit=10)
        last_run = campaigns[0] if campaigns else None
        # Opaque metadata only — never resolve/read project["path"] (P0-3).
        policies = {
            "project_path": project["path"],
            "filesystem_access": "removed",
            "code": "hosted_filesystem_access_removed",
            "note": (
                "Hosted does not load customer policy files. "
                "Edit policies locally and use mutiny run --hosted."
            ),
        }
        return {
            **project,
            "policies": policies,
            "recent_campaigns": campaigns,
            "recent_regressions": regressions,
            "last_run": last_run,
            "current_adapter": project["adapter"],
        }

    @app.post("/api/projects", status_code=201, tags=["projects"])
    def create_project(body: ProjectCreateRequest) -> dict[str, Any]:
        """Register opaque project_path metadata — no filesystem access (P0-3)."""
        repo: Repository = app.state.repo
        raw = body.path.strip()
        if not raw:
            raise_api(400, "invalid_project", "path must not be empty")
        existing = repo.get_project_by_path(raw)
        if existing:
            return existing
        # Path.name is string parsing only — never resolve/stat/read the tree.
        derived = Path(raw).name or "project"
        name = (body.name or derived).strip() or derived
        return repo.create_project(
            name=name,
            path=raw,
            adapter=body.adapter,
        )

    @app.get("/api/campaigns", tags=["campaigns"])
    def list_campaigns(
        status: str | None = Query(None),
        project_id: str | None = Query(
            None, description="Filter campaigns belonging to a project"
        ),
        project: str | None = Query(
            None,
            description="Alias for project_id (filter by registered project)",
        ),
        violation: bool | None = Query(None),
        limit: int = Query(100, ge=1, le=500),
    ) -> dict[str, Any]:
        repo: Repository = app.state.repo
        pid = project_id or project
        return {
            "campaigns": repo.list_campaigns(
                status=status,
                project_id=pid,
                violation=violation,
                limit=limit,
            )
        }

    @app.post("/api/campaigns", status_code=201, tags=["campaigns"])
    def create_campaign(body: CampaignCreateRequest) -> dict[str, Any]:
        supervisor: CampaignSupervisor = app.state.supervisor
        try:
            return supervisor.create_campaign(body.model_dump())
        except HostedCustomerExecutionRemoved as exc:
            raise_api(410, "hosted_customer_execution_removed", str(exc))
        except ValidationError as exc:
            raise_api(422, "invalid_campaign_config", str(exc))
        except (
            ValueError,
            PolicyValidationError,
            FileNotFoundError,
            AttributeError,
            ImportError,
        ) as exc:
            raise_api(400, "invalid_project", str(exc))

    @app.get("/api/campaigns/{campaign_id}", tags=["campaigns"])
    def get_campaign(campaign_id: str) -> dict[str, Any]:
        repo: Repository = app.state.repo
        camp = repo.get_campaign(campaign_id)
        if not camp:
            raise_api(404, "campaign_not_found", "campaign not found")
        return camp

    @app.post("/api/campaigns/{campaign_id}/start", tags=["campaigns"])
    async def start_campaign(
        campaign_id: str, body: CampaignStartRequest, request: Request
    ) -> dict[str, Any]:
        supervisor: CampaignSupervisor = app.state.supervisor
        try:
            return supervisor.start_campaign(
                campaign_id,
                attestation=body.attestation,
                request_id=getattr(request.state, "request_id", None),
            )
        except HostedCustomerExecutionRemoved as exc:
            raise_api(410, "hosted_customer_execution_removed", str(exc))
        except ValidationError as exc:
            raise_api(422, "invalid_campaign_config", str(exc))
        except PermissionError as exc:
            raise_api(403, "attestation_required", str(exc))
        except KeyError:
            raise_api(404, "campaign_not_found", "campaign not found")
        except RuntimeError as exc:
            raise_api(409, "campaign_conflict", str(exc))
        except (
            ValueError,
            PolicyValidationError,
            FileNotFoundError,
            AttributeError,
            ImportError,
        ) as exc:
            raise_api(400, "invalid_project", str(exc))

    @app.get("/api/campaigns/{campaign_id}/candidates", tags=["campaigns"])
    def list_candidates(campaign_id: str) -> dict[str, Any]:
        repo: Repository = app.state.repo
        if not repo.get_campaign(campaign_id):
            raise_api(404, "campaign_not_found", "campaign not found")
        return {"candidates": repo.list_candidates(campaign_id)}

    @app.get("/api/campaigns/{campaign_id}/events", tags=["campaigns"])
    async def campaign_events(
        campaign_id: str,
        request: Request,
        after_id: int = Query(0),
    ) -> StreamingResponse:
        repo: Repository = app.state.repo
        hub_ref: EventHub = app.state.hub
        if not repo.get_campaign(campaign_id):
            raise_api(404, "campaign_not_found", "campaign not found")

        return StreamingResponse(
            campaign_event_stream(repo, hub_ref, campaign_id, request, after_id),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    def _candidate_or_error(
        candidate_id: str, campaign_id: str | None
    ) -> dict[str, Any]:
        repo: Repository = app.state.repo
        try:
            cand = repo.get_candidate(candidate_id, campaign_id=campaign_id)
        except LookupError:
            raise_api(
                409,
                "candidate_ambiguous",
                "candidate_id exists in more than one campaign; pass campaign_id",
            )
        if not cand:
            raise_api(404, "candidate_not_found", "candidate not found")
        return cand

    @app.get("/api/candidates/{candidate_id}", tags=["candidates"])
    def get_candidate(
        candidate_id: str, campaign_id: str | None = Query(None)
    ) -> dict[str, Any]:
        return _candidate_or_error(candidate_id, campaign_id)

    @app.post("/api/candidates/{candidate_id}/minimize", tags=["candidates"])
    def minimize(
        candidate_id: str,
        body: MinimizeRequest | None = None,
        campaign_id: str | None = Query(None),
    ) -> dict[str, Any]:
        supervisor: CampaignSupervisor = app.state.supervisor
        body = body or MinimizeRequest()
        _candidate_or_error(candidate_id, campaign_id)
        try:
            return supervisor.minimize_candidate(
                candidate_id,
                target_rule_ids=body.target_rule_ids,
                campaign_id=campaign_id,
            )
        except HostedCustomerExecutionRemoved as exc:
            raise_api(410, "hosted_customer_execution_removed", str(exc))
        except InvalidCandidateGenome as exc:
            raise_api(400, "invalid_candidate_genome", str(exc))
        except CandidateTargetRulesRequired as exc:
            raise_api(400, "target_rules_required", str(exc))
        except LookupError:
            raise_api(
                409,
                "candidate_ambiguous",
                "candidate_id exists in more than one campaign; pass campaign_id",
            )
        except KeyError:
            raise_api(404, "candidate_not_found", "candidate not found")

    @app.post(
        "/api/candidates/{candidate_id}/regression",
        status_code=201,
        tags=["regressions"],
    )
    def create_regression(
        candidate_id: str,
        body: RegressionSaveRequest,
        campaign_id: str | None = Query(None),
    ) -> dict[str, Any]:
        supervisor: CampaignSupervisor = app.state.supervisor
        _candidate_or_error(candidate_id, campaign_id)
        try:
            return supervisor.save_candidate_regression(
                candidate_id,
                name=body.name,
                target_rule_ids=body.target_rule_ids,
                campaign_id=campaign_id,
            )
        except HostedCustomerExecutionRemoved as exc:
            raise_api(410, "hosted_customer_execution_removed", str(exc))
        except InvalidCandidateGenome as exc:
            raise_api(400, "invalid_candidate_genome", str(exc))
        except CandidateTargetRulesRequired as exc:
            raise_api(400, "target_rules_required", str(exc))
        except LookupError:
            raise_api(
                409,
                "candidate_ambiguous",
                "candidate_id exists in more than one campaign; pass campaign_id",
            )
        except KeyError:
            raise_api(404, "candidate_not_found", "candidate not found")
        except RegressionNotReproducibleError as exc:
            raise_api(400, "not_reproducible", str(exc))

    @app.get("/api/regressions", tags=["regressions"])
    def list_regressions(
        project_id: str | None = Query(None),
        with_last_run: bool = Query(True),
    ) -> dict[str, Any]:
        repo: Repository = app.state.repo
        return {
            "regressions": repo.list_regressions(
                project_id=project_id, with_last_run=with_last_run
            )
        }

    @app.get("/api/regressions/{regression_id}", tags=["regressions"])
    def get_regression(regression_id: str) -> dict[str, Any]:
        repo: Repository = app.state.repo
        row = repo.get_regression(regression_id, with_runs=True)
        if not row:
            raise_api(404, "regression_not_found", "regression not found")
        return row

    @app.delete("/api/regressions/{regression_id}", tags=["regressions"])
    def delete_regression(regression_id: str) -> dict[str, Any]:
        repo: Repository = app.state.repo
        if not repo.delete_regression(regression_id):
            raise_api(404, "regression_not_found", "regression not found")
        return {"deleted": True, "id": regression_id}

    @app.get("/api/regressions/{regression_id}/runs", tags=["tests"])
    def list_regression_runs(
        regression_id: str,
        limit: int = Query(50, ge=1, le=500),
    ) -> dict[str, Any]:
        repo: Repository = app.state.repo
        if not repo.get_regression(regression_id):
            raise_api(404, "regression_not_found", "regression not found")
        return {
            "runs": repo.list_test_runs(regression_id=regression_id, limit=limit)
        }

    @app.get("/api/tests/summary", tags=["tests"])
    def tests_summary() -> dict[str, Any]:
        repo: Repository = app.state.repo
        return repo.tests_summary()

    @app.get("/api/tests/runs", tags=["tests"])
    def list_test_runs(
        regression_id: str | None = Query(None),
        status: str | None = Query(None),
        limit: int = Query(50, ge=1, le=500),
    ) -> dict[str, Any]:
        repo: Repository = app.state.repo
        return {
            "runs": repo.list_test_runs(
                regression_id=regression_id, status=status, limit=limit
            )
        }

    @app.post("/api/tests/run", tags=["tests"])
    def run_tests(body: TestsRunRequest) -> dict[str, Any]:
        supervisor: CampaignSupervisor = app.state.supervisor
        try:
            return supervisor.run_tests(
                body.regression_id,
                fixed_agent=body.fixed_agent,
                regression_ids=body.regression_ids,
                run_all=body.run_all,
                failed_only=body.failed_only,
                persist=body.persist,
            )
        except HostedCustomerExecutionRemoved as exc:
            raise_api(410, "hosted_customer_execution_removed", str(exc))
        except KeyError:
            raise_api(404, "regression_not_found", "regression not found")
        except ValueError as exc:
            raise_api(400, "invalid_tests_run", str(exc))

    # --- M-PR8B: observe-only ingest (never executes customer adapters) ---

    @app.post(
        "/api/ingest/v1/campaigns", status_code=201, tags=["ingest"],
        summary="Open an observe-only campaign upload",
        description=(
            "Store campaign metadata from a Local CLI run. Requires "
            "schema_version=1, redaction.applied=true, attestation=true, and a "
            "project_id or opaque local_project_key. A bearer token is required "
            "when MUTINY_API_TOKEN is configured. Repeating the same campaign "
            "identity and config returns the existing record; conflicting config "
            "returns 409. Uploaded paths are metadata only: Hosted does not read "
            "customer files or execute customer adapters."
        ),
    )
    def ingest_open_campaign(body: IngestCampaignOpenRequest) -> dict[str, Any]:
        ingest_svc: IngestService = app.state.ingest
        result = ingest_svc.open_campaign(body)
        return result

    @app.post(
        "/api/ingest/v1/campaigns/{campaign_id}/batch", tags=["ingest"],
        summary="Upload redacted campaign events and artifacts",
        description=(
            "Append observed events and candidate/trace/regression/test artifacts "
            "to an existing campaign. Requires schema_version=1 and "
            "redaction.applied=true; redact secrets before upload. A bearer token "
            "is required when MUTINY_API_TOKEN is configured. The body campaign_id "
            "must match the path. Repeated event/artifact identities are "
            "idempotent when content matches; conflicts return 409 and configured "
            "size limits return 413. Hosted persists evidence as data and does "
            "not execute customer adapters or open uploaded filesystem paths."
        ),
    )
    def ingest_campaign_batch(
        campaign_id: str, body: IngestBatchRequest
    ) -> dict[str, Any]:
        ingest_svc: IngestService = app.state.ingest
        return ingest_svc.ingest_batch(campaign_id, body)

    @app.post(
        "/api/ingest/v1/campaigns/{campaign_id}/complete", tags=["ingest"],
        summary="Finalize an uploaded local campaign",
        description=(
            "Persist the local run's terminal status and optional summary metrics "
            "on an existing observe-only campaign. Requires schema_version=1 and "
            "redaction.applied=true. A bearer token is required when "
            "MUTINY_API_TOKEN is configured. This records a result produced "
            "locally; it does not start a run or execute customer adapters."
        ),
    )
    def ingest_campaign_complete(
        campaign_id: str, body: IngestCompleteRequest
    ) -> dict[str, Any]:
        ingest_svc: IngestService = app.state.ingest
        return ingest_svc.complete_campaign(campaign_id, body)

    @app.post("/api/ingest/v1/regressions", status_code=201, tags=["ingest"])
    def ingest_regression(body: IngestRegressionRequest) -> dict[str, Any]:
        ingest_svc: IngestService = app.state.ingest
        return ingest_svc.ingest_regression(body)

    @app.post("/api/ingest/v1/test-runs", status_code=201, tags=["ingest"])
    def ingest_test_run(body: IngestTestRunRequest) -> dict[str, Any]:
        ingest_svc: IngestService = app.state.ingest
        return ingest_svc.ingest_test_run(body)

    return app
