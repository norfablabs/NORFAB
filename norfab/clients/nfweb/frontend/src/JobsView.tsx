import { useEffect, useState } from "react";
import {
  Alert,
  Anchor,
  Button,
  CopyButton,
  Group,
  Loader,
  MultiSelect,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
} from "@mantine/core";
import { request } from "./api";

interface Job {
  uuid: string;
  worker: string;
  service: string;
  task: string;
  client_address: string;
  status: string;
  received_timestamp: string;
  started_timestamp: string | null;
  completed_timestamp: string | null;
}

type Results = { rows: Job[]; missing: string[] };
type Detail = Omit<Job, "worker" | "service"> & { result_data: unknown };

export default function JobsView({ route }: { route: string }) {
  const [tab, setTab] = useState<string | null>("results");
  const [choices, setChoices] = useState<string[]>([]);
  const [services, setServices] = useState<string[]>([]);
  const [statuses, setStatuses] = useState(["Pending", "Completed"]);
  const [task, setTask] = useState("");
  const [uuid, setUuid] = useState("");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Results>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function load(filters: string) {
    setLoading(true);
    setError("");
    setResults(undefined);
    setQuery(filters);
    setTab("results");
    try {
      setResults(await request<Results>(`/api/v1/jobs?${filters}`));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (route === "jobs" && !results && !error && !loading) void load(query);
  }, [route]);

  useEffect(() => {
    if (tab === "filters") {
      request<string[]>("/api/v1/jobs/services")
        .then(setChoices)
        .catch((err) => setError(err.message));
    }
  }, [tab]);

  if (route !== "jobs") return <JobDetail key={route} route={route} />;

  return (
    <section className="monitoring-dashboard jobs">
      <Tabs value={tab} onChange={setTab}>
        <Tabs.List>
          <Tabs.Tab value="results">Results</Tabs.Tab>
          <Tabs.Tab value="filters" disabled={loading}>
            Filters
          </Tabs.Tab>
        </Tabs.List>
        {error && (
          <Alert color="red" mt="md">
            {error}
          </Alert>
        )}
        <Tabs.Panel value="filters" pt="md">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const params = new URLSearchParams();
              for (const service of services) params.append("service", service);
              if (uuid.trim()) params.set("uuid", uuid.trim());
              else {
                for (const status of statuses) params.append("status", status);
                if (task.trim()) params.set("task", task.trim());
              }
              void load(params.toString());
            }}
          >
            <Stack maw={560}>
              <MultiSelect
                label="Services"
                searchable
                clearable
                placeholder="All services"
                data={choices}
                value={services}
                onChange={setServices}
              />
              <MultiSelect
                label="Status"
                data={["Pending", "Completed"]}
                value={statuses}
                disabled={!!uuid.trim()}
                onChange={setStatuses}
              />
              <TextInput
                label="Task"
                value={task}
                disabled={!!uuid.trim()}
                onChange={(event) => setTask(event.currentTarget.value)}
              />
              <TextInput
                label="Job UUID"
                value={uuid}
                onChange={(event) => setUuid(event.currentTarget.value)}
              />
              <Button type="submit" w="fit-content" disabled={!uuid.trim() && !statuses.length}>
                Submit
              </Button>
            </Stack>
          </form>
        </Tabs.Panel>
        <Tabs.Panel value="results">
          <Group justify="space-between" my="md">
            <Text size="sm">{results && `${results.rows.length} jobs shown`}</Text>
            <Button variant="light" loading={loading} onClick={() => load(query)}>
              Refresh
            </Button>
          </Group>
          {!!results?.missing.length && (
            <Alert color="yellow">Missing replies from {results.missing.join(", ")}</Alert>
          )}
          {results?.rows.length === 0 && <Text>No matching jobs</Text>}
          {!!results?.rows.length && (
            <div style={{ overflowX: "auto" }}>
              <Table highlightOnHover withRowBorders>
                <Table.Thead>
                  <Table.Tr>
                    {[
                      "Job UUID",
                      "Received \u2193",
                      "Service",
                      "Worker",
                      "Task",
                      "Status",
                      "Client",
                      "Completed",
                    ].map((label) => (
                      <Table.Th key={label}>{label}</Table.Th>
                    ))}
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {results.rows.map((row) => {
                    const path = [row.service, row.worker, row.uuid].map(encodeURIComponent).join("/");
                    return (
                      <Table.Tr key={path}>
                        <Table.Td>
                          <Anchor href={`#jobs/${path}`} ff="monospace" size="sm">
                            {row.uuid}
                          </Anchor>
                        </Table.Td>
                        <Table.Td>{row.received_timestamp}</Table.Td>
                        <Table.Td>{row.service}</Table.Td>
                        <Table.Td>{row.worker}</Table.Td>
                        <Table.Td>{row.task}</Table.Td>
                        <Table.Td>{row.status}</Table.Td>
                        <Table.Td>{row.client_address}</Table.Td>
                        <Table.Td>{row.completed_timestamp ?? "-"}</Table.Td>
                      </Table.Tr>
                    );
                  })}
                </Table.Tbody>
              </Table>
            </div>
          )}
        </Tabs.Panel>
      </Tabs>
    </section>
  );
}

function JobDetail({ route }: { route: string }) {
  const [, service, worker, uuid] = route.split("/").map(decodeURIComponent);
  const [job, setJob] = useState<Detail>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const params = new URLSearchParams({ service, worker, uuid });
    request<Detail>(`/api/v1/jobs/detail?${params}`)
      .then(setJob)
      .catch((err) => setError(err.message));
  }, [service, worker, uuid, revision]);

  const json = JSON.stringify(job?.result_data, null, 2);
  const pending = job && !job.completed_timestamp && job.result_data === null;
  return (
    <section className="monitoring-dashboard jobs">
      <Stack>
        <Group justify="space-between">
          <Anchor href="#jobs">Back to jobs</Anchor>
          {pending && (
            <Button
              onClick={() => {
                setJob(undefined);
                setRevision(revision + 1);
              }}
            >
              Refresh
            </Button>
          )}
        </Group>
        {error ? (
          <Alert color="red">{error}</Alert>
        ) : !job ? (
          <Loader />
        ) : (
          <>
            <Text fw={600} ff="monospace">
              {uuid}
            </Text>
            <Group>
              <Text>Service {service}</Text>
              <Text>Worker {worker}</Text>
              <Text>Task {job.task}</Text>
              <Text>Client {job.client_address}</Text>
              <Text>{job.status}</Text>
            </Group>
            <Group>
              <Text size="sm">Received {job.received_timestamp}</Text>
              <Text size="sm">Started {job.started_timestamp ?? "-"}</Text>
              <Text size="sm">Completed {job.completed_timestamp ?? "-"}</Text>
            </Group>
            {pending ? (
              <Text>Waiting for the result</Text>
            ) : (
              <>
                <Group justify="space-between">
                  <Text fw={600}>Result</Text>
                  <CopyButton value={json}>
                    {({ copy, copied }) => (
                      <Button size="xs" variant="light" onClick={copy}>
                        {copied ? "Copied" : "Copy JSON"}
                      </Button>
                    )}
                  </CopyButton>
                </Group>
                <pre className="job-json">
                  <span aria-hidden="true">
                    {json
                      .split("\n")
                      .map((_, i) => i + 1)
                      .join("\n")}
                  </span>
                  <code>{json}</code>
                </pre>
              </>
            )}
          </>
        )}
      </Stack>
    </section>
  );
}
