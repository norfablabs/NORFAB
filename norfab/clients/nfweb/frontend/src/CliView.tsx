import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Alert, Button, Group, Tabs } from "@mantine/core";
import { IconPlus, IconX } from "@tabler/icons-react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import { webSocketUrl } from "./api";

function CliSession({ onClose }: { onClose: (reason: string) => void }) {
  const container = useRef<HTMLDivElement>(null);
  const closed = useEffectEvent(onClose);

  useEffect(() => {
    const element = container.current!;
    const terminal = new Terminal({
      cursorBlink: true,
      scrollback: 3000,
      fontSize: 14,
      fontFamily: "Consolas, monospace",
      theme: { background: "#111111" },
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(element);
    fit.fit();
    terminal.writeln("Connecting to NFCLI...");

    const ws = new WebSocket(webSocketUrl("/api/v1/terminal/session"));
    ws.onopen = () => {
      ws.send(JSON.stringify({ rows: terminal.rows, cols: terminal.cols }));
      terminal.onResize(({ rows, cols }) => {
        if (ws.readyState === WebSocket.OPEN)
          ws.send(new TextEncoder().encode(JSON.stringify({ rows, cols })));
      });
      terminal.onData((data) => {
        if (ws.readyState === WebSocket.OPEN) ws.send(data);
      });
    };
    ws.onmessage = (event) => terminal.write(event.data);
    ws.onclose = (event) =>
      closed(event.reason || "Connection closed. Check the NFWeb server and proxy.");

    const observer = new ResizeObserver(() => {
      if (!element.clientWidth || !element.clientHeight) return;
      fit.fit();
      terminal.focus();
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
      ws.onclose = null;
      ws.close();
      terminal.dispose();
    };
  }, []);

  return <div ref={container} className="cli-terminal" />;
}

export default function CliView() {
  const [tabs, setTabs] = useState<string[]>([]);
  const [active, setActive] = useState("");
  const [message, setMessage] = useState("");
  const nextId = useRef(1);
  const { protocol, hostname, port } = window.location;
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(hostname);

  function openTab() {
    const id = String(nextId.current++);
    setTabs([...tabs, id]);
    setActive(id);
    setMessage("");
  }

  function closeTab(id: string, reason = "") {
    const remaining = tabs.filter((tab) => tab !== id);
    setTabs(remaining);
    if (active === id) setActive(remaining.at(-1) ?? "");
    setMessage(reason && `CLI ${id}: ${reason}`);
  }

  return (
    <section className="monitoring-dashboard cli-view" aria-label="NFCLI">
      {message && (
        <Alert color="yellow" withCloseButton onClose={() => setMessage("")}>
          {message}
        </Alert>
      )}
      {protocol !== "http:" || !local ? (
        <Alert color="yellow">
          On the NFWeb host, <a href={`http://localhost${port && `:${port}`}/#cli`}>open the local CLI</a>.
          From another computer, use an SSH tunnel to localhost.
        </Alert>
      ) : tabs.length === 0 ? (
        <Button onClick={openTab}>Connect</Button>
      ) : (
        <Tabs value={active} onChange={(id) => id && setActive(id)} keepMountedMode="display-none" className="cli-tabs">
          <Group justify="space-between" gap="xs">
            <Tabs.List aria-label="NFCLI sessions">
              {tabs.map((id) => (
                <Tabs.Tab key={id} value={id}>
                  CLI {id}
                </Tabs.Tab>
              ))}
            </Tabs.List>
            <Group gap="xs">
              <Button
                size="xs"
                variant="light"
                leftSection={<IconPlus size={14} />}
                disabled={tabs.length >= 4}
                onClick={openTab}
              >
                New tab
              </Button>
              <Button
                size="xs"
                color="gray"
                variant="subtle"
                leftSection={<IconX size={14} />}
                onClick={() => closeTab(active)}
              >
                Close tab
              </Button>
            </Group>
          </Group>
          {tabs.map((id) => (
            <Tabs.Panel key={id} value={id} className="cli-panel">
              <CliSession onClose={(reason) => closeTab(id, reason)} />
            </Tabs.Panel>
          ))}
        </Tabs>
      )}
    </section>
  );
}
