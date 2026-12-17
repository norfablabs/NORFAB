import { Anchor, Badge, Progress, Table } from "@mantine/core";
import { IconActivity, IconBriefcase, IconChartBar, IconNetwork, IconServer } from "@tabler/icons-react";
import type { MonitoringSnapshot } from "../types";

export default function Dashboard({ snapshot }: { snapshot: MonitoringSnapshot }) {
  const { broker, workers, database } = snapshot;
  const services = new Map<string, { observed: number; alive: number }>();
  for (const worker of workers) {
    const name = worker.service ?? "Unassigned";
    const counts = services.get(name) ?? { observed: 0, alive: 0 };
    counts.observed++;
    if (worker.status === "alive") counts.alive++;
    services.set(name, counts);
  }
  const statuses = Object.entries(database.jobs_by_status).sort((a, b) => b[1] - a[1]);

  return (
    <div className="widget-grid">
      <section>
        <h2>
          <IconNetwork /> Fabric
        </h2>
        <dl>
          <div>
            <dt>Broker</dt>
            <dd>
              <Badge variant="light" color={broker.status === "active" ? "fabric" : "yellow"}>
                {broker.status}
              </Badge>
            </dd>
          </div>
          <div>
            <dt>Registered workers</dt>
            <dd>{broker.worker_count ?? "—"}</dd>
          </div>
          <div>
            <dt>Services</dt>
            <dd>{broker.service_count ?? "—"}</dd>
          </div>
        </dl>
      </section>
      <section>
        <h2>
          <IconActivity /> Broker resources <Anchor href="#monitoring">Fabric Monitoring</Anchor>
        </h2>
        <dl>
          <div>
            <dt>CPU</dt>
            <dd>{broker.cpu_percent === null ? "—" : `${broker.cpu_percent.toFixed(1)}%`}</dd>
          </div>
          <div>
            <dt>Memory</dt>
            <dd>{broker.memory_mbyte === null ? "—" : `${broker.memory_mbyte.toFixed(1)} MB`}</dd>
          </div>
          <div>
            <dt>Uptime</dt>
            <dd>
              {broker.uptime_seconds === null
                ? "—"
                : `${Math.floor(broker.uptime_seconds / 3600)}h ${Math.floor(broker.uptime_seconds / 60) % 60}m`}
            </dd>
          </div>
        </dl>
      </section>
      <section>
        <h2>
          <IconBriefcase /> Local client jobs
        </h2>
        <dl>
          <div>
            <dt>Last 24 hours</dt>
            <dd>{database.jobs_last_24h.toLocaleString()}</dd>
          </div>
          <div>
            <dt>Total retained</dt>
            <dd>{database.total_jobs.toLocaleString()}</dd>
          </div>
          <div>
            <dt>Average completion</dt>
            <dd>
              {database.avg_completion_seconds === null
                ? "—"
                : `${database.avg_completion_seconds.toFixed(2)} s`}
            </dd>
          </div>
        </dl>
      </section>
      <section className="service-widget">
        <h2>
          <IconServer /> Workers by service
        </h2>
        {services.size ? (
          <Table horizontalSpacing="md" verticalSpacing="sm" highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Service</Table.Th>
                <Table.Th>Observed</Table.Th>
                <Table.Th>Alive</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {[...services]
                .sort(([a], [b]) => a.localeCompare(b))
                .map(([name, counts]) => (
                  <Table.Tr key={name}>
                    <Table.Td>{name}</Table.Td>
                    <Table.Td>{counts.observed}</Table.Td>
                    <Table.Td>{broker.status === "unreachable" ? "—" : counts.alive}</Table.Td>
                  </Table.Tr>
                ))}
            </Table.Tbody>
          </Table>
        ) : (
          <p>
            {broker.status === "unreachable"
              ? "Worker registrations unavailable"
              : "No workers observed"}
          </p>
        )}
      </section>
      <section>
        <h2>
          <IconChartBar /> Local job status
        </h2>
        {database.total_jobs > 0 && statuses.length ? (
          <dl>
            {statuses.map(([status, count]) => (
              <div key={status}>
                <dt>{status}</dt>
                <dd>{count.toLocaleString()}</dd>
                <Progress
                  aria-label={status}
                  size="sm"
                  value={(100 * count) / database.total_jobs}
                  color={status === "COMPLETED" ? "fabric" : status === "FAILED" ? "red" : "blue"}
                />
              </div>
            ))}
          </dl>
        ) : (
          <p>No local jobs recorded</p>
        )}
      </section>
    </div>
  );
}
