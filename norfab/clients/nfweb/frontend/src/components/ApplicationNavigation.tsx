import { NavLink, Stack } from "@mantine/core";
import { IconMessage, IconListDetails, IconHeartbeat, IconTerminal2, IconTopologyStar3 } from "@tabler/icons-react";

export const pages = [
  { id: "chat", label: "Agents", icon: IconMessage, group: "AI" },
  { id: "topology", label: "Topology", icon: IconTopologyStar3, group: "Network" },
  { id: "monitoring", label: "Fabric Monitoring", icon: IconHeartbeat, group: "NorFab" },
  { id: "jobs", label: "Jobs", icon: IconListDetails, group: "NorFab" },
  { id: "cli", label: "NFCLI", icon: IconTerminal2, group: "NorFab" },
];

export default function ApplicationNavigation({
  active,
  onNavigate,
}: {
  active: string;
  onNavigate: () => void;
}) {
  return (
    <aside id="application-navigation" className="control-panel" aria-label="NFWeb applications">
      <Stack gap="sm">
        {["AI", "Network", "NorFab"].map((group) => (
          <NavLink
            key={group}
            component="button"
            label={group}
            defaultOpened
            className="navigation-link"
          >
            {pages
              .filter((page) => page.group === group)
              .map(({ id, label, icon: Icon }) => (
                <NavLink
                  key={id}
                  href={`#${id}`}
                  label={label}
                  leftSection={<Icon size={17} />}
                  active={id === active}
                  aria-current={id === active ? "page" : undefined}
                  onClick={onNavigate}
                  variant="light"
                />
              ))}
          </NavLink>
        ))}
      </Stack>
    </aside>
  );
}
