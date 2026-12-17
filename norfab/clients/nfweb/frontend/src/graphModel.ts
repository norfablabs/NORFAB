import type { ForceGraphMethods } from "react-force-graph-3d";
import type { Health, StatsMode, TopologyLink, TopologyNode, TopologyOrigin, TopologySnapshot } from "./types";

export type NodeSizeMode = "fixed" | "connections" | "traffic";
export type NodeCoordinates = { x: number; y: number; z: number };

export const LAYER_LABELS: Record<string, string> = {
  topology: "Topology",
  bgp: "BGP",
  interfaces: "Interfaces",
};

export const LAYER_COLORS: Record<string, string> = {
  topology: "#3b82f6",
  bgp: "#b67cff",
  interfaces: "#38d9c4",
};

export const HEALTH_COLORS: Record<Health, string> = {
  healthy: "#22c55e",
  warning: "#facc15",
  critical: "#ef4444",
  unknown: "#94a3b8",
};

export type GraphNode = TopologyNode & {
  x?: number;
  y?: number;
  z?: number;
  vx?: number;
  vy?: number;
  vz?: number;
  fx?: number;
  fy?: number;
  fz?: number;
  displaySize?: number;
  searchMatch?: boolean;
};

export const TRAFFIC_LANE_CURVATURE = 0.06;

const TRAFFIC_LINK_LAYERS = new Set(["topology"]);

export type RenderedTopologyLink = TopologyLink & {
  curvature: number;
  rotation: number;
  memberCount: number;
  memberLinks: TopologyLink[];
  searchMatch?: boolean;
  trafficLane?: "forward" | "reverse";
  trafficRateBps?: number;
  trafficUtilization?: number;
  trafficColor?: string;
  statsColor?: string;
  particleSpeed?: number;
  visualOnly?: boolean;
  selectionLink?: TopologyLink;
};

export type GraphData = { nodes: GraphNode[]; links: RenderedTopologyLink[] };
export type GraphHandle = ForceGraphMethods<GraphNode, RenderedTopologyLink>;

export function attractNodesToCenter(nodes: GraphNode[], alpha: number): void {
  for (const node of nodes) {
    node.vx = (node.vx ?? 0) - (node.x ?? 0) * alpha * 0.04;
    node.vy = (node.vy ?? 0) - (node.y ?? 0) * alpha * 0.04;
    node.vz = (node.vz ?? 0) - (node.z ?? 0) * alpha * 0.04;
  }
}

export function endpointId(value: string | TopologyNode): string {
  return typeof value === "string" ? value : value.id;
}

export function numericMetric(
  link: TopologyLink | RenderedTopologyLink,
): number {
  if ("memberLinks" in link && link.memberLinks.length > 1) {
    return link.memberLinks.reduce(
      (maximum, member) => Math.max(maximum, numericMetric(member)),
      0,
    );
  }
  const candidates = [
    "source_output_utilization",
    "target_output_utilization",
    "source_input_utilization",
    "target_input_utilization",
  ];
  return candidates.reduce((maximum, key) => {
    const rawValue = link.metrics[key];
    const value =
      typeof rawValue === "string"
        ? Number(rawValue.replaceAll(",", "").match(/-?\d+(?:\.\d+)?/)?.[0])
        : Number(rawValue);
    return Number.isFinite(value) ? Math.max(maximum, value) : maximum;
  }, 0);
}

function includesSearch(value: unknown, query: string): boolean {
  return String(value ?? "").toLowerCase().includes(query);
}

export function nodeMatchesSearch(node: TopologyNode, query: string): boolean {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return false;
  return includesSearch(
    `${node.id} ${node.label} ${node.health} ${node.layers.join(" ")} ${node.origin.join(" ")} ${JSON.stringify(node.attributes)}`,
    normalized,
  );
}

export function linkMatchesSearch(link: TopologyLink, query: string): boolean {
  const normalized = query.trim().toLowerCase();
  if (!normalized) return false;
  return includesSearch(
    `${link.id} ${link.layer} ${LAYER_LABELS[link.layer] ?? ""} ${link.origin.join(" ")} ${link.layer === "bgp" ? "peerings" : "links"} ${link.health} ${JSON.stringify(link.attributes)} ${JSON.stringify(link.metrics)}`,
    normalized,
  );
}

const HEALTH_PRIORITY: Record<Health, number> = {
  unknown: 0,
  healthy: 1,
  warning: 2,
  critical: 3,
};

function linkPair(link: TopologyLink): [string, string] {
  return [endpointId(link.source), endpointId(link.target)].sort() as [
    string,
    string,
  ];
}

function bundleAttributes(
  links: TopologyLink[],
  source: string,
): Record<string, unknown> {
  const interfacePairs = links.map((link) => {
    const linkSource = endpointId(link.source);
    const sourceInterface = link.attributes.source_interface ?? "-";
    const targetInterface = link.attributes.target_interface ?? "-";
    return linkSource === source
      ? `${sourceInterface} ↔ ${targetInterface}`
      : `${targetInterface} ↔ ${sourceInterface}`;
  });
  return {
    combined_links: links.length,
    link_ids: links.map((link) => link.id),
    interface_pairs: interfacePairs,
  };
}

function bundleLinksByLayer(
  links: TopologyLink[],
): Array<Omit<RenderedTopologyLink, "curvature" | "rotation">> {
  const groups = new Map<string, TopologyLink[]>();
  links.forEach((link) => {
    const pair = linkPair(link);
    const key = JSON.stringify([link.layer, ...pair]);
    groups.set(key, [...(groups.get(key) ?? []), link]);
  });

  return [...groups.values()].map((members) => {
    const [source, target] = linkPair(members[0]);
    const health = members.reduce(
      (worst, member) =>
        HEALTH_PRIORITY[member.health] > HEALTH_PRIORITY[worst]
          ? member.health
          : worst,
      members[0].health,
    );
    if (members.length === 1) {
      return {
        ...members[0],
        memberCount: 1,
        memberLinks: members,
      };
    }
    return {
      id: `bundle:${members[0].layer}:${encodeURIComponent(source)}:${encodeURIComponent(target)}`,
      source,
      target,
      layer: members[0].layer,
      health,
      origin: [...new Set(members.flatMap((member) => member.origin))].sort(),
      metrics: {},
      attributes: bundleAttributes(members, source),
      memberCount: members.length,
      memberLinks: members,
    };
  });
}

export function trafficMetric(
  link: TopologyLink,
  side: "source" | "target",
): number {
  return ["rate_bps_in", "rate_bps_out"].reduce((total, metric) => {
    const value = Number(link.metrics[`${side}_${metric}`]);
    return Number.isFinite(value) ? total + Math.max(0, value) : total;
  }, 0);
}

function metricNumber(value: unknown): number | undefined {
  const parsed =
    typeof value === "string"
      ? Number(value.replaceAll(",", "").match(/-?\d+(?:\.\d+)?/)?.[0])
      : Number(value);
  return Number.isFinite(parsed) ? Math.max(0, parsed) : undefined;
}

function directionalMemberTraffic(
  link: TopologyLink,
  canonicalSource: string,
): {
  forwardRateBps: number;
  reverseRateBps: number;
  forwardUtilization: number;
  reverseUtilization: number;
  hasTelemetry: boolean;
} {
  const sourceIsCanonical = endpointId(link.source) === canonicalSource;
  const rate = (key: string) => metricNumber(link.metrics[key]);
  const maximum = (...values: Array<number | undefined>) =>
    Math.max(0, ...values.filter((value): value is number => value !== undefined));
  const sourceToTargetRate = maximum(
    rate("source_rate_bps_out"),
    rate("target_rate_bps_in"),
  );
  const targetToSourceRate = maximum(
    rate("target_rate_bps_out"),
    rate("source_rate_bps_in"),
  );
  const sourceToTargetUtilization = maximum(
    rate("source_output_utilization"),
    rate("target_input_utilization"),
  );
  const targetToSourceUtilization = maximum(
    rate("target_output_utilization"),
    rate("source_input_utilization"),
  );
  const hasTelemetry = Object.keys(link.metrics).some((key) =>
    /_(?:rate_bps_(?:in|out)|(?:input|output)_utilization)$/.test(key),
  );
  return sourceIsCanonical
    ? {
        forwardRateBps: sourceToTargetRate,
        reverseRateBps: targetToSourceRate,
        forwardUtilization: sourceToTargetUtilization,
        reverseUtilization: targetToSourceUtilization,
        hasTelemetry,
      }
    : {
        forwardRateBps: targetToSourceRate,
        reverseRateBps: sourceToTargetRate,
        forwardUtilization: targetToSourceUtilization,
        reverseUtilization: sourceToTargetUtilization,
        hasTelemetry,
      };
}

export function directionalTraffic(link: RenderedTopologyLink) {
  const canonicalSource = endpointId(link.source);
  return link.memberLinks.reduce(
    (traffic, member) => {
      const memberTraffic = directionalMemberTraffic(member, canonicalSource);
      traffic.forwardRateBps += memberTraffic.forwardRateBps;
      traffic.reverseRateBps += memberTraffic.reverseRateBps;
      traffic.forwardUtilization = Math.max(
        traffic.forwardUtilization,
        memberTraffic.forwardUtilization,
      );
      traffic.reverseUtilization = Math.max(
        traffic.reverseUtilization,
        memberTraffic.reverseUtilization,
      );
      traffic.hasTelemetry ||= memberTraffic.hasTelemetry;
      return traffic;
    },
    {
      forwardRateBps: 0,
      reverseRateBps: 0,
      forwardUtilization: 0,
      reverseUtilization: 0,
      hasTelemetry: false,
    },
  );
}

function trafficColor(utilization: number): string {
  if (utilization >= 80) return "#ff5c7a";
  if (utilization >= 50) return "#f6c453";
  return "#38d9c4";
}

function trafficParticleSpeed(rateBps: number, utilization: number): number {
  const normalized = rateBps
    ? Math.min(1, Math.log10(rateBps + 1) / 11)
    : Math.min(1, utilization / 100);
  return 0.002 + normalized * 0.018;
}

export function addTrafficLanes(
  links: RenderedTopologyLink[],
): RenderedTopologyLink[] {
  return links.flatMap((link) => {
    const traffic = directionalTraffic(link);
    if (!TRAFFIC_LINK_LAYERS.has(link.layer)) {
      return [{ ...link, statsColor: "#475569" }];
    }
    if (!traffic.hasTelemetry) {
      return [{ ...link, statsColor: "#475569" }];
    }
    const selectionLink: TopologyLink = link;
    const lane = (
      direction: "forward" | "reverse",
      rateBps: number,
      utilization: number,
    ): RenderedTopologyLink => ({
      ...link,
      id: `${link.id}:traffic:${direction}`,
      curvature: TRAFFIC_LANE_CURVATURE,
      rotation:
        link.rotation + (direction === "reverse" ? Math.PI : 0),
      trafficLane: direction,
      trafficRateBps: rateBps,
      trafficUtilization: utilization,
      trafficColor: trafficColor(utilization),
      particleSpeed:
        trafficParticleSpeed(rateBps, utilization) *
        (direction === "reverse" ? -1 : 1),
      visualOnly: direction === "reverse",
      selectionLink,
    });
    return [
      lane(
        "forward",
        traffic.forwardRateBps,
        traffic.forwardUtilization,
      ),
      lane(
        "reverse",
        traffic.reverseRateBps,
        traffic.reverseUtilization,
      ),
    ];
  });
}

export function addParallelCurves(links: TopologyLink[]): RenderedTopologyLink[] {
  const bundledLinks = bundleLinksByLayer(links);
  const groups = new Map<string, typeof bundledLinks>();
  bundledLinks.forEach((link) => {
    const pair = JSON.stringify(linkPair(link));
    groups.set(pair, [...(groups.get(pair) ?? []), link]);
  });
  return bundledLinks.map((link) => {
    const pair = JSON.stringify(linkPair(link));
    const peers = groups.get(pair) ?? [link];
    const index = peers.findIndex((candidate) => candidate.id === link.id);
    return {
      ...link,
      curvature: peers.length === 1 ? 0 : 0.35 + peers.length * 0.08,
      rotation: peers.length === 1 ? 0 : (Math.PI * 2 * index) / peers.length,
    };
  });
}

interface GraphOptions {
  topologySources: ReadonlySet<TopologyOrigin | "circuits">;
  protocols: ReadonlySet<string>;
  activeSearch: string;
  health: Health | "all";
  layoutRunning: boolean;
  nodeSizeMode: NodeSizeMode;
  statsMode: StatsMode;
  positions: ReadonlyMap<string, NodeCoordinates>;
}

export function buildGraphData(
  snapshot: TopologySnapshot | null,
  options: GraphOptions,
): { nodes: GraphNode[]; links: RenderedTopologyLink[] } {
  const {
    topologySources, protocols, activeSearch, health,
    layoutRunning, nodeSizeMode, statsMode, positions,
  } = options;
  if (!snapshot) return { nodes: [], links: [] };
  const query = activeSearch.trim().toLowerCase();
  const allowedNodeIds = new Set(
    snapshot.nodes.filter((node) => health === "all" || node.health === health).map((node) => node.id),
  );
  const links = snapshot.links.filter((link) => {
    const isCircuit = Boolean(
      link.attributes.cid ?? link.attributes.circuit_id ?? link.attributes.circuit_type,
    );
    const sourceVisible = link.origin.some((origin) => topologySources.has(origin));
    const linkVisible =
      link.layer === "bgp"
        ? protocols.has("bgp")
        : link.layer === "topology" &&
          (sourceVisible || (isCircuit && topologySources.has("circuits")));
    return (
      linkVisible &&
      allowedNodeIds.has(endpointId(link.source)) &&
      allowedNodeIds.has(endpointId(link.target)) &&
      (health === "all" || link.health === health)
    );
  });
  const nodeStats = new Map<string, { connections: number; traffic: number }>();
  links.forEach((link) => {
    (["source", "target"] as const).forEach((side) => {
      const nodeId = endpointId(link[side]);
      const current = nodeStats.get(nodeId) ?? { connections: 0, traffic: 0 };
      current.connections += 1;
      current.traffic += trafficMetric(link, side) || numericMetric(link) * 1_000_000;
      nodeStats.set(nodeId, current);
    });
  });
  const nodes = snapshot.nodes
    .filter((node) => allowedNodeIds.has(node.id))
    .filter(
      (node) =>
        nodeStats.has(node.id) ||
        (node.layers.includes("topology") &&
          node.origin.some((origin) => topologySources.has(origin))) ||
        (node.layers.includes("bgp") && protocols.has("bgp")),
    )
    .map((node) => {
      const coordinates = positions.get(node.id);
      const stats = nodeStats.get(node.id) ?? { connections: 0, traffic: 0 };
      const displaySize =
        nodeSizeMode === "connections"
          ? 3 + Math.min(stats.connections, 15) * 1.5
          : nodeSizeMode === "traffic"
            ? 3 + Math.min(18, Math.log10(stats.traffic + 1) * 2)
            : 5;
      return {
        ...node,
        ...(coordinates ?? {}),
        ...(!layoutRunning && coordinates
          ? {
              fx: coordinates.x,
              fy: coordinates.y,
              fz: coordinates.z,
            }
          : {}),
        displaySize,
        searchMatch: Boolean(query) && nodeMatchesSearch(node, query),
      };
    });
  const renderedLinks: RenderedTopologyLink[] = addParallelCurves(links).map((link) => ({
    ...link,
    searchMatch: Boolean(query) && link.memberLinks.some((member) => linkMatchesSearch(member, query)),
  }));
  if (statsMode === "traffic") return { nodes, links: addTrafficLanes(renderedLinks) };
  if (statsMode === "errors" || statsMode === "flaps") {
    const metricNames =
      statsMode === "errors" ? ["errors_in", "errors_out", "crc_errors"] : ["transitions"];
    for (const link of renderedLinks) {
      let maximum = -Infinity;
      for (const member of link.memberLinks) {
        for (const [key, value] of Object.entries(member.metrics)) {
          if (!metricNames.some((name) => key.endsWith(name))) continue;
          const number = Number(value);
          if (Number.isFinite(number)) maximum = Math.max(maximum, number);
        }
      }
      if (maximum === -Infinity) link.statsColor = "#475569";
      else if (statsMode === "errors") link.statsColor = maximum > 0 ? "#ef4444" : "#22c55e";
      else if (maximum > 100) link.statsColor = "#ef4444";
      else if (maximum > 10) link.statsColor = "#facc15";
      else link.statsColor = "#22c55e";
    }
  }
  return { nodes, links: renderedLinks };
}
