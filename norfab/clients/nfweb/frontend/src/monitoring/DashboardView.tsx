import { lazy } from "react";
import { Alert, Badge, Button, Group, Loader, Text } from "@mantine/core";
import { IconRefresh } from "@tabler/icons-react";
import Dashboard from "./Dashboard";
import useMonitoring from "./useMonitoring";
import "./dashboard.css";

const MonitoringView = lazy(() => import("./MonitoringView"));

export default function DashboardView({ page }: { page: string }) {
  const monitoring = useMonitoring();
  if (page === "monitoring") return <MonitoringView {...monitoring} />;

  const { latest, error, loading, refreshing, refresh, connection } = monitoring;
  return (
    <section
      className="monitoring-dashboard dashboard"
      aria-label="NorFab dashboard"
    >
      <Group justify="space-between" mb="md">
        <Group gap="sm">
          <Badge color={connection === "connected" ? "fabric" : "yellow"}>{connection}</Badge>
          <Text size="sm" c="dimmed">
            {latest
              ? `Sample · ${new Date(latest.collected_at).toLocaleString()} · ${latest.status}`
              : "Waiting for a sample"}
          </Text>
        </Group>
        <Button
          size="xs"
          variant="light"
          leftSection={<IconRefresh size={15} />}
          loading={refreshing}
          onClick={refresh}
        >
          Refresh
        </Button>
      </Group>
      {error && <Alert color="red">{error}</Alert>}
      {loading && !latest && <Loader size="sm" />}
      {latest && (
        <>
          {latest.errors.length > 0 && (
            <Alert color="yellow" title="Collection issues">
              {latest.errors.join(" · ")}
            </Alert>
          )}
          <Dashboard snapshot={latest} />
        </>
      )}
    </section>
  );
}
