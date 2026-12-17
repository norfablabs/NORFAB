"""Read retained job summaries and individual results from active workers."""

import asyncio
from datetime import datetime
from typing import Any

from norfab.clients.nfweb.server import NFWebJSONHandler


class JobsApplication:
    name = "jobs"

    def __init__(self, client: Any, timeout: int) -> None:
        self.client = client
        self.timeout = timeout

    def routes(self) -> list[Any]:
        dependencies = {"jobs": self}
        return [
            (r"/api/v1/jobs", JobListHandler, dependencies),
            (r"/api/v1/jobs/services", JobServicesHandler, dependencies),
            (r"/api/v1/jobs/detail", JobDetailHandler, dependencies),
        ]

    def health(self) -> dict[str, Any]:
        return {"status": "ok"}

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass


class JobsHandler(NFWebJSONHandler):
    def initialize(self, jobs: JobsApplication) -> None:
        self.jobs = jobs

    def prepare(self) -> None:
        if self.request.remote_ip not in (
            "127.0.0.1",
            "::1",
        ) or self.request.host_name not in ("localhost", "127.0.0.1", "[::1]"):
            self.write_json({"error": "Open Jobs on localhost."}, 403)

    async def discover_workers(self) -> dict[str, str] | None:
        registry = await asyncio.to_thread(
            self.jobs.client.mmi,
            "mmi.service.broker",
            "show_workers",
            kwargs={"service": "all"},
            timeout=self.jobs.timeout,
        )
        if registry.get("status") != "200":
            self.write_json({"error": "Worker discovery failed."}, 502)
            return None
        return {w["name"]: w["service"] for w in registry["results"] if w["service"]}


class JobServicesHandler(JobsHandler):
    async def get(self) -> None:
        workers = await self.discover_workers()
        if workers is not None:
            self.write_json(sorted(set(workers.values())))


class JobDetailHandler(JobsHandler):
    async def get(self) -> None:
        uuid = self.get_argument("uuid", "")
        worker = self.get_argument("worker")
        service = self.get_argument("service")
        if not uuid or not worker or not service:
            self.write_json({"error": "Specify a service, worker and UUID."}, 400)
            return
        reply = await asyncio.to_thread(
            self.jobs.client.run_job,
            service=service,
            workers=[worker],
            task="job_details",
            kwargs={"uuid": uuid, "result": True, "events": False},
            timeout=self.jobs.timeout,
        )
        response = (reply or {}).get(worker)
        if not response:
            self.write_json({"error": "Worker unavailable."}, 503)
            return
        if response.get("failed"):
            if "not found" in str(response.get("errors")):
                self.write_json({"error": "Job not found on this worker."}, 404)
            else:
                self.write_json({"error": "Worker could not retrieve this job."}, 502)
            return
        job = response["result"]
        self.write_json(
            {
                key: job.get(key)
                for key in (
                    "uuid",
                    "task",
                    "status",
                    "client_address",
                    "received_timestamp",
                    "started_timestamp",
                    "completed_timestamp",
                    "result_data",
                )
            }
        )


class JobListHandler(JobsHandler):
    async def get(self) -> None:
        workers = await self.discover_workers()
        if workers is None:
            return
        uuid = self.get_argument("uuid", "")
        services = set(self.get_arguments("service"))
        options: dict[str, Any] = {"last": 100}
        if uuid:
            options["uuid"] = uuid
        else:
            statuses = set(self.get_arguments("status")) or {"Pending", "Completed"}
            if not statuses <= {"Pending", "Completed"}:
                self.write_json({"error": "Invalid job status."}, 400)
                return
            options.update(
                pending="Pending" in statuses, completed="Completed" in statuses
            )
            task = self.get_argument("task", "")
            if task:
                options["task"] = task

        rows = []
        missing = []
        responded = False
        for service in sorted(services) or ["all"]:
            expected = [
                name
                for name, value in workers.items()
                if service == "all" or value == service
            ]
            if not expected:
                if services:
                    missing.append(service)
                continue
            reply = await asyncio.to_thread(
                self.jobs.client.run_job,
                service=service,
                workers="all",
                task="job_list",
                kwargs=options,
                timeout=self.jobs.timeout,
            )
            for name in expected:
                response = (reply or {}).get(name)
                if not response or response.get("failed"):
                    missing.append(name)
                    continue
                responded = True
                rows.extend(response["result"])

        if missing and not responded:
            self.write_json(
                {"error": "No job data returned by " + ", ".join(missing)}, 502
            )
            return
        rows.sort(
            key=lambda row: datetime.strptime(
                row["received_timestamp"], "%a %b %d %H:%M:%S %Y"
            ),
            reverse=True,
        )
        self.write_json({"rows": rows[:100], "missing": missing})
