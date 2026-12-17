import { useCallback, useEffect, useRef, useState } from "react";
import { api, openMonitoringStream } from "../api";
import type { MonitoringSnapshot } from "../types";
import { mergeMonitoringHistory, newerMonitoringSnapshot } from "./monitoringModel";

export default function useMonitoring() {
  const [workerDatabaseVersion, setWorkerDatabaseVersion] = useState(0);
  const [history, setHistory] = useState<MonitoringSnapshot[]>([]);
  const [latest, setLatest] = useState<MonitoringSnapshot | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [connection, setConnection] = useState<"connecting" | "connected" | "disconnected">(
    "connecting",
  );
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshInterval, setRefreshInterval] = useState(5);
  const [error, setError] = useState<string | null>(null);
  const refreshInFlight = useRef(false);

  const acceptSnapshot = useCallback((snapshot: MonitoringSnapshot) => {
    setLatest((current) => newerMonitoringSnapshot(current, snapshot));
    setHistory((current) => mergeMonitoringHistory(current, [snapshot]));
    setError(null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    api
      .monitoringHistory()
      .then((samples) => {
        if (cancelled) return;
        setHistory((current) => mergeMonitoringHistory(current, samples));
        setLatest((current) => newerMonitoringSnapshot(current, samples.at(-1) ?? null));
      })
      .catch((reason: Error) => {
        if (!cancelled) setError(reason.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    const closeStream = openMonitoringStream(acceptSnapshot, setConnection);
    return () => {
      cancelled = true;
      closeStream();
    };
  }, [acceptSnapshot]);

  const refresh = useCallback(async () => {
    if (refreshInFlight.current) return;
    refreshInFlight.current = true;
    setRefreshing(true);
    setError(null);
    try {
      acceptSnapshot(await api.refreshMonitoring());
      setWorkerDatabaseVersion((version) => version + 1);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      refreshInFlight.current = false;
      setRefreshing(false);
    }
  }, [acceptSnapshot]);

  const readLatestSnapshot = useCallback(async () => {
    if (refreshInFlight.current) return;
    refreshInFlight.current = true;
    try {
      acceptSnapshot(await api.monitoringSnapshot());
      setError(null);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      refreshInFlight.current = false;
    }
  }, [acceptSnapshot]);

  useEffect(() => {
    const timer = window.setInterval(() => void readLatestSnapshot(), refreshInterval * 1000);
    return () => window.clearInterval(timer);
  }, [readLatestSnapshot, refreshInterval]);

  return {
    latest,
    history,
    connection,
    loading,
    error,
    setError,
    refreshing,
    refresh,
    refreshInterval,
    setRefreshInterval,
    selectedId,
    setSelectedId,
    workerDatabaseVersion,
  };
}
