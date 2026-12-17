"""A thin, ``gcloud run`` *command-shaped* wrapper around
``cloud_run_service.CloudRunService`` -- the same convention Milestone 10's
``s3_client.py`` and Milestone 26's ``sqs_client.py`` already established
in this repo: a small client class whose method names and keyword
arguments mirror the real tool's vocabulary (here, real ``gcloud run``
subcommands and flags), so swapping in the real ``gcloud`` CLI or
``google-cloud-run`` client later is a call-site-only change, not a
rewrite of calling code.

Real commands this mirrors:
    gcloud run deploy SERVICE --image=... --concurrency=... \
        --min-instances=... --max-instances=...
    gcloud run services update-traffic SERVICE --to-revisions=R1=80,R2=20
    gcloud run revisions list --service=SERVICE
    gcloud run services describe SERVICE
"""

from __future__ import annotations

from dataclasses import dataclass

from cloud_run_service import (
    AppFactory,
    CloudRunService,
    Revision,
    RevisionConfig,
    RouteResult,
)


@dataclass
class DeployResult:
    revision_id: str
    status: str
    traffic: dict[str, int]


class CloudRunClient:
    """One client per Cloud Run *project* in the emulator's sense: it can
    hold multiple named services, the way a real GCP project can run many
    Cloud Run services."""

    def __init__(self) -> None:
        self._services: dict[str, CloudRunService] = {}

    def _get_or_create_service(self, service_name: str) -> CloudRunService:
        if service_name not in self._services:
            self._services[service_name] = CloudRunService(service_name)
        return self._services[service_name]

    def deploy(
        self,
        service_name: str,
        app_factory: AppFactory,
        *,
        concurrency: int = 1,
        min_instances: int = 0,
        max_instances: int = 5,
        idle_timeout_seconds: float = 60.0,
        cold_start_seconds: float = 0.2,
        readiness_path: str = "/health",
        traffic_percent: int | None = 100,
    ) -> DeployResult:
        """``gcloud run deploy SERVICE_NAME``."""
        service = self._get_or_create_service(service_name)
        config = RevisionConfig(
            concurrency=concurrency,
            min_instances=min_instances,
            max_instances=max_instances,
            idle_timeout_seconds=idle_timeout_seconds,
            cold_start_seconds=cold_start_seconds,
            readiness_path=readiness_path,
        )
        revision = service.deploy(
            app_factory, config=config, traffic_percent=traffic_percent
        )
        return DeployResult(
            revision_id=revision.revision_id,
            status=revision.status,
            traffic=dict(service.traffic),
        )

    def update_traffic(self, service_name: str, to_revisions: dict[str, int]) -> None:
        """``gcloud run services update-traffic SERVICE
        --to-revisions=R1=80,R2=20``."""
        self._get_or_create_service(service_name).update_traffic(to_revisions)

    def rollback(self, service_name: str, revision_id: str) -> None:
        """``gcloud run services update-traffic SERVICE
        --to-revisions=REVISION=100`` -- exposed under its own name because
        that's the operational intent, matching how real teams talk about
        it even though it's the same underlying API call."""
        self._get_or_create_service(service_name).rollback(revision_id)

    def call(
        self,
        service_name: str,
        path: str,
        *,
        method: str = "GET",
        json: dict | None = None,
    ) -> RouteResult:
        """Sends one request through the service's current traffic split
        -- stands in for ``curl $(gcloud run services describe SERVICE
        --format='value(status.url)')/path``."""
        return self._get_or_create_service(service_name).route(
            path, method=method, json=json
        )

    def describe_service(self, service_name: str) -> dict:
        """``gcloud run services describe SERVICE``."""
        return self._get_or_create_service(service_name).describe()

    def list_revisions(self, service_name: str) -> list[Revision]:
        """``gcloud run revisions list --service=SERVICE``."""
        service = self._get_or_create_service(service_name)
        return [service.revisions[rid] for rid in service.deploy_history]

    def reconcile_now(self, service_name: str, revision_id: str) -> int:
        """Test/demo-only hook (see ``CloudRunService.reconcile_now``):
        forces an idle-instance sweep instead of waiting for real time to
        pass."""
        return self._get_or_create_service(service_name).reconcile_now(revision_id)
