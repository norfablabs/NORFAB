import { lazy, Suspense, useEffect, useState } from "react";
import { Burger, Group, Loader, Text } from "@mantine/core";
import { api } from "./api";
import AppFooter from "./components/AppFooter";
import ApplicationNavigation, { pages } from "./components/ApplicationNavigation";
import DashboardView from "./monitoring/DashboardView";
import type { NFWebFooterConfig } from "./types";

const JobsView = lazy(() => import("./JobsView"));
const ChatView = lazy(() => import("./ChatView"));
const CliView = lazy(() => import("./CliView"));
const TopologyView = lazy(() => import("./TopologyView"));

export default function App() {
  const [route, setPage] = useState(location.hash.slice(1) || "dashboard");
  const [mobileNavigationOpen, setMobileNavigationOpen] = useState(false);
  const [visitedTopology, setVisitedTopology] = useState(false);
  const [visitedChat, setVisitedChat] = useState(false);
  const [footerConfig, setFooterConfig] = useState<NFWebFooterConfig>({
    message: "",
    fastapi_url: null,
    docs_url: null,
    github_url: null,
  });

  const page = route.startsWith("jobs/") ? "jobs" : route;
  const network = page === "topology";
  const current = page === "dashboard" ? { label: "Dashboard" } : pages.find((item) => item.id === page);
  const title = current?.label ?? "Page not found";

  useEffect(() => {
    api
      .config()
      .then(({ footer }) => setFooterConfig(footer))
      .catch((error: Error) => setFooterConfig((config) => ({ ...config, message: error.message })));
    const navigate = () => {
      setPage(location.hash.slice(1) || "dashboard");
      setMobileNavigationOpen(false);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);

  useEffect(() => {
    document.title = `NORFAB NFWeb - ${title}`;
    if (network) setVisitedTopology(true);
    if (page === "chat") setVisitedChat(true);
  }, [title, network, page]);

  const brand = (
    <Group className="brand" gap="sm" wrap="nowrap">
      <Burger
        className="mobile-navigation-toggle"
        opened={mobileNavigationOpen}
        onClick={() => setMobileNavigationOpen((open) => !open)}
        aria-label="Toggle applications"
        aria-controls="application-navigation"
        aria-expanded={mobileNavigationOpen}
        size="sm"
      />
      <a
        href="#dashboard"
        aria-label="NorFab dashboard"
        className="brand-home"
        onClick={() => setMobileNavigationOpen(false)}
      >
        <img className="brand-logo" src="/norfab.jpg" alt="" width={56} height={40} />
        <div>
          <Text fw={800} size="sm">
            NORFAB
          </Text>
          <Text c="dimmed" size="xs">
            Network operations
          </Text>
        </div>
      </a>
    </Group>
  );

  return (
    <main
      id={page}
      className={`app-shell${page === "topology" ? "" : " monitoring-shell"}${mobileNavigationOpen ? " navigation-open" : ""}`}
    >
      <ApplicationNavigation active={page} onNavigate={() => setMobileNavigationOpen(false)} />
      {page !== "topology" && (
        <header className="topbar">
          {brand}
          <Group className="monitoring-topbar-title">
            <Text component="h1" fw={700}>
              {title}
            </Text>
          </Group>
        </header>
      )}
      <Suspense fallback={<Loader className="monitoring-loading" />}>
        {(network || visitedTopology) && <TopologyView page={page} brand={brand} />}
        {!current && (
          <Text className="monitoring-dashboard" component="a" href="#dashboard">
            Return to Dashboard
          </Text>
        )}
        {page === "jobs" && <JobsView route={route} />}
        {(page === "chat" || visitedChat) && <ChatView active={page === "chat"} />}
        {page === "cli" && <CliView />}
        {(page === "dashboard" || page === "monitoring") && <DashboardView page={page} />}
      </Suspense>
      <AppFooter config={footerConfig} />
    </main>
  );
}
