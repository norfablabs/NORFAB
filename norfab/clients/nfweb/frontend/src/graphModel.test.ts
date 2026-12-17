import { describe, expect, it } from "vitest";
import type { TopologyLink, TopologyNode } from "./types";
import {
  attractNodesToCenter,
  addParallelCurves,
  addTrafficLanes,
  buildGraphData,
  directionalTraffic,
  endpointId,
  HEALTH_COLORS,
  linkMatchesSearch,
  nodeMatchesSearch,
  numericMetric,
  TRAFFIC_LANE_CURVATURE,
} from "./graphModel";

function link(
  id: string,
  source: string | TopologyNode,
  target: string | TopologyNode,
  metrics: Record<string, unknown> = {},
): TopologyLink {
  return {
    id,
    source,
    target,
    layer: "topology",
    health: "healthy",
    origin: ["live-lldp"],
    metrics,
    attributes: {},
  };
}

describe("topology graph helpers", () => {
  it.each([
    ["errors", {}, "#475569"],
    ["errors", { target_errors_in: 0 }, "#22c55e"],
    ["errors", { source_crc_errors: 1 }, "#ef4444"],
    ["flaps", { target_transitions: 10 }, "#22c55e"],
    ["flaps", { target_transitions: 11 }, "#facc15"],
    ["flaps", { source_transitions: 100 }, "#facc15"],
    ["flaps", { source_transitions: 101 }, "#ef4444"],
  ] as const)("colors bundled %s metrics %j", (statsMode, metrics, color) => {
    const graph = buildGraphData({
      snapshot_id: "sample",
      collected_at: "2026-08-31T10:00:00Z",
      duration_ms: 1,
      status: "complete",
      devices: ["a", "b"],
      layers: ["topology"],
      nodes: ["a", "b"].map((id) => ({
        id, label: id, layers: ["topology"], origin: ["live-lldp"],
        health: "healthy", attributes: {},
      })),
      links: [link("one", "a", "b", metrics), link("two", "b", "a", { source_transitions: 0 })],
      errors: [],
      events: [],
    }, {
      topologySources: new Set(["live-lldp"]),
      protocols: new Set(),
      activeSearch: "",
      health: "all",
      layoutRunning: false,
      nodeSizeMode: "fixed",
      statsMode,
      positions: new Map(),
    });

    expect(graph.links).toMatchObject([{ memberCount: 2, statsColor: color }]);
  });

  it("gently pulls disconnected nodes toward the center in all three dimensions", () => {
    const nodes = [
      { id: "a", label: "A", health: "healthy" as const, layers: [], origin: [], attributes: {}, x: 1000, y: -500, z: 250, vx: 1, vy: 2, vz: 3 },
      { id: "b", label: "B", health: "healthy" as const, layers: [], origin: [], attributes: {} },
    ];
    attractNodesToCenter(nodes, 0.5);
    expect(nodes[0]).toMatchObject({ vx: -19, vy: 12, vz: -2 });
    expect(nodes[1]).toMatchObject({ vx: 0, vy: 0, vz: 0 });
    expect(nodes[0].x).toBe(1000);
  });

  it("uses the node-state colors shown by the health selector", () => {
    expect(HEALTH_COLORS).toEqual({
      healthy: "#22c55e",
      warning: "#facc15",
      critical: "#ef4444",
      unknown: "#94a3b8",
    });
  });

  it("reads endpoints after ForceGraph replaces IDs with node objects", () => {
    const node: TopologyNode = {
      id: "spine-1",
      label: "Spine 1",
      health: "healthy",
      layers: ["lldp"],
      origin: ["live-lldp"],
      attributes: {},
    };

    expect(endpointId("spine-1")).toBe("spine-1");
    expect(endpointId(node)).toBe("spine-1");
  });

  it("groups reverse and multi-layer links into stable parallel curves", () => {
    const links = addParallelCurves([
      link("topology:1", "spine-1", "spine-2"),
      { ...link("bgp:1", "spine-2", "spine-1"), layer: "bgp" },
    ]);

    expect(links).toHaveLength(2);
    expect(links.every((item) => item.curvature && item.curvature > 0)).toBe(
      true,
    );
    expect(links[0].rotation).not.toBe(links[1].rotation);
  });

  it("matches topology elements across labels, layers, and attributes", () => {
    const node: TopologyNode = {
      id: "leaf-1",
      label: "Brisbane leaf",
      health: "healthy",
      layers: ["lldp"],
      origin: ["live-lldp"],
      attributes: { site: "BNE" },
    };
    const peering = {
      ...link("bgp:1", "leaf-1", "spine-1"),
      layer: "bgp",
      attributes: { peer_asn: 65100 },
    };

    expect(nodeMatchesSearch(node, "brisbane")).toBe(true);
    expect(nodeMatchesSearch(node, "bne")).toBe(true);
    expect(linkMatchesSearch(peering, "leaf-1")).toBe(false);
    expect(linkMatchesSearch(peering, "peerings")).toBe(true);
    expect(linkMatchesSearch(peering, "BGP")).toBe(true);
    expect(linkMatchesSearch(peering, "65100")).toBe(true);
  });

  it("bundles same-layer links by node pair without combining layers", () => {
    const links = addParallelCurves([
      {
        ...link("lldp:1", "spine-1", "spine-2", {
          source_output_utilization: 22,
        }),
        attributes: {
          source_interface: "Ethernet1",
          target_interface: "Ethernet2",
        },
      },
      {
        ...link("lldp:2", "spine-2", "spine-1", {
          source_output_utilization: 67,
        }),
        health: "warning",
        attributes: {
          source_interface: "Ethernet4",
          target_interface: "Ethernet3",
        },
      },
      { ...link("bgp:1", "spine-1", "spine-2"), layer: "bgp" },
    ]);

    expect(links).toHaveLength(2);
    const topology = links.find((item) => item.layer === "topology");
    expect(topology).toMatchObject({
      source: "spine-1",
      target: "spine-2",
      health: "warning",
      memberCount: 2,
      attributes: {
        combined_links: 2,
        interface_pairs: ["Ethernet1 ↔ Ethernet2", "Ethernet3 ↔ Ethernet4"],
      },
    });
    expect(numericMetric(topology!)).toBe(67);
    expect(links.map((item) => item.layer).sort()).toEqual(["bgp", "topology"]);
  });

  it("uses the largest reported utilization without inventing missing values", () => {
    expect(
      numericMetric(
        link("lldp:1", "spine-1", "spine-2", {
          source_output_utilization: "27.5%",
          target_input_utilization: 31,
        }),
      ),
    ).toBe(31);
    expect(numericMetric(link("lldp:2", "spine-1", "spine-2"))).toBe(0);
  });

  it("renders directional telemetry as two independently animated lanes", () => {
    const [bundled] = addParallelCurves([
      link("lldp:1", "spine-1", "spine-2", {
        source_rate_bps_out: 10_000_000,
        target_rate_bps_out: 4_000_000,
        source_output_utilization: 40,
        target_output_utilization: 12,
      }),
      link("lldp:2", "spine-2", "spine-1", {
        source_rate_bps_out: 6_000_000,
        target_rate_bps_out: 8_000_000,
        source_output_utilization: 22,
        target_output_utilization: 55,
      }),
    ]);

    expect(directionalTraffic(bundled)).toMatchObject({
      forwardRateBps: 18_000_000,
      reverseRateBps: 10_000_000,
      forwardUtilization: 55,
      reverseUtilization: 22,
      hasTelemetry: true,
    });
    const lanes = addTrafficLanes([bundled]);
    expect(lanes).toHaveLength(2);
    expect(lanes.map((lane) => lane.trafficLane)).toEqual([
      "forward",
      "reverse",
    ]);
    expect(lanes[0].particleSpeed).toBeGreaterThan(0);
    expect(lanes[1].particleSpeed).toBeLessThan(0);
    expect(lanes[1].visualOnly).toBe(true);
    expect(lanes.every((lane) => lane.curvature === TRAFFIC_LANE_CURVATURE)).toBe(
      true,
    );
    expect(lanes[1].rotation - lanes[0].rotation).toBeCloseTo(Math.PI);
  });

  it("does not place the traffic overlay over BGP peerings", () => {
    const [bgp] = addParallelCurves([
      {
        ...link("bgp:1", "spine-1", "spine-2", {
          source_rate_bps_out: 10_000_000,
        }),
        layer: "bgp",
      },
    ]);

    expect(addTrafficLanes([bgp])).toEqual([
      { ...bgp, statsColor: "#475569" },
    ]);
  });

  it("keeps a topology link neutral when it has no traffic metrics", () => {
    const [topologyLink] = addParallelCurves([
      link("lldp:1", "spine-1", "spine-2", { source_errors_in: 12 }),
    ]);

    expect(addTrafficLanes([topologyLink])).toEqual([
      { ...topologyLink, statsColor: "#475569" },
    ]);
  });

  it.each([
    [49, "#38d9c4"],
    [50, "#f6c453"],
    [79, "#f6c453"],
    [80, "#ff5c7a"],
  ])("uses the traffic color for %i percent utilization", (utilization, color) => {
    const [topologyLink] = addParallelCurves([
      link("lldp:1", "spine-1", "spine-2", {
        source_output_utilization: utilization,
      }),
    ]);

    const [forward, reverse] = addTrafficLanes([topologyLink]);
    expect(forward).toMatchObject({
      trafficLane: "forward",
      trafficRateBps: 0,
      trafficUtilization: utilization,
      trafficColor: color,
    });
    expect(reverse).toMatchObject({
      trafficLane: "reverse",
      trafficUtilization: 0,
      visualOnly: true,
    });
    expect(forward.selectionLink).toBe(topologyLink);
    expect(reverse.selectionLink).toBe(topologyLink);
  });
});
