"""Ensure ingest_batch publishes SSE events only after transaction commit (#275)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from mutiny_api.db import connect
from mutiny_api.ingest import IngestService
from mutiny_api.ingest_schemas import IngestBatchRequest, IngestCampaignOpenRequest
from mutiny_api.repository import Repository
from mutiny_api.supervisor import EventHub


def test_rolled_back_ingest_batch_publishes_zero_sse_events(tmp_path: Path) -> None:
    async def scenario() -> None:
        conn = connect(tmp_path / "sse_rollback.sqlite")
        try:
            repo = Repository(conn)
            hub = EventHub()
            service = IngestService(repo, hub)
            service.set_loop(asyncio.get_running_loop())

            cid = "camp-sse-rollback"
            service.open_campaign(
                IngestCampaignOpenRequest(
                    schema_version=1,
                    redaction={"applied": True},
                    campaign_id=cid,
                    local_project_key="proj-sse",
                    attestation=True,
                )
            )
            queue = await hub.subscribe(cid)

            # Seed one event so a subsequent conflicting event with same event_id triggers LookupError (409).
            first_batch = IngestBatchRequest(
                schema_version=1,
                redaction={"applied": True},
                campaign_id=cid,
                events=[
                    {
                        "event_id": "ev-1",
                        "type": "campaign.started",
                        "payload": {"step": 1},
                    }
                ],
            )
            await asyncio.to_thread(service.ingest_batch, cid, first_batch)
            await asyncio.sleep(0.05)
            assert queue.qsize() == 1
            first_published = queue.get_nowait()
            assert first_published["type"] == "campaign.started"

            # Second batch has one brand-new valid event followed by a conflicting duplicate event_id -> 409 rollback.
            conflicting_batch = IngestBatchRequest(
                schema_version=1,
                redaction={"applied": True},
                campaign_id=cid,
                events=[
                    {
                        "event_id": "ev-should-rollback",
                        "type": "generation.started",
                        "payload": {"generation": 1},
                    },
                    {
                        "event_id": "ev-1",
                        "type": "campaign.started",
                        "payload": {"step": 999},
                    },
                ],
            )
            from fastapi import HTTPException

            try:
                await asyncio.to_thread(service.ingest_batch, cid, conflicting_batch)
            except HTTPException as exc:
                assert exc.status_code == 409
            else:
                raise AssertionError("expected 409 conflict")

            await asyncio.sleep(0.05)
            assert queue.empty(), "rolled-back event leaked to SSE subscriber queue"
            persisted = repo.list_events(cid)
            assert [e["type"] for e in persisted] == ["campaign.started"]
        finally:
            conn.close()

    asyncio.run(scenario())
