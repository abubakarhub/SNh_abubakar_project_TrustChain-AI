// Evidence graph: sources -> claims -> factors -> decision, drawn as SVG in four columns.
// The server sends nodes and edges (trustchain/graph.py); this file only places and draws them.
import { useMemo, useState, type KeyboardEvent } from "react";
import { motion } from "motion/react";

import type { Decision, EvidenceGraph, GraphEdge, GraphNode } from "../api";
import { words } from "../format";

const WIDTH = 1000;
const ROW = 58;
const PAD = 22;
const HEAD = 34; // room for the column headings
const COLUMNS = [
  { kind: "source", title: "Sources" },
  { kind: "claim", title: "Claims" },
  { kind: "factor", title: "Factors" },
  { kind: "decision", title: "Decision" },
] as const;
const BOX = {
  source: { x: 14, w: 196, h: 46 },
  claim: { x: 286, w: 226, h: 44 },
  factor: { x: 592, w: 196, h: 46 },
  decision: { x: 836, w: 150, h: 84 },
} as const;
const LEVEL = { source: 0, claim: 1, factor: 2, decision: 3 } as const;
const EASE_OUT = [0.23, 1, 0.32, 1] as const;

interface Placed extends GraphNode {
  x: number;
  y: number;
  w: number;
  h: number;
  cx: number;
  cy: number;
}

function layout(graph: EvidenceGraph): { nodes: Map<string, Placed>; height: number } {
  const ofKind = (kind: GraphNode["kind"]) => graph.nodes.filter((node) => node.kind === kind);
  const claims = ofKind("claim");
  const sources = ofKind("source");
  const factors = ofKind("factor");
  const rows = Math.max(claims.length, sources.length, factors.length + 1, 4);
  const body = rows * ROW;
  const height = HEAD + PAD * 2 + body;
  const nodes = new Map<string, Placed>();

  const put = (node: GraphNode, cy: number) => {
    const box = BOX[node.kind];
    nodes.set(node.id, { ...node, x: box.x, y: cy - box.h / 2, w: box.w, h: box.h, cx: box.x + box.w / 2, cy });
  };
  const spread = (list: GraphNode[]) =>
    list.forEach((node, index) => put(node, HEAD + PAD + ((index + 0.5) * body) / list.length));

  spread(claims);
  spread(factors);
  ofKind("decision").forEach((node) => put(node, HEAD + PAD + body / 2));

  // A source sits level with the middle of the claims read from it.
  const centres = sources.map((source) => {
    const ys = graph.edges
      .filter((edge) => edge.kind === "derived_from" && edge.target === source.id)
      .map((edge) => nodes.get(edge.source)?.cy)
      .filter((y): y is number => y !== undefined);
    return ys.length ? ys.reduce((sum, y) => sum + y, 0) / ys.length : null;
  });
  if (centres.every((cy) => cy !== null)) sources.forEach((source, index) => put(source, centres[index] as number));
  else spread(sources); // a document with no claims: fall back to even spacing

  return { nodes, height };
}

function pathBetween(a: Placed, b: Placed): string {
  if (a.kind === "claim" && b.kind === "claim") {
    // Two claims that contradict each other: an arc on the right-hand side of the claims column.
    const x = a.x + a.w;
    const out = x + 42;
    return `M ${x} ${a.cy} C ${out} ${a.cy}, ${out} ${b.cy}, ${x} ${b.cy}`;
  }
  const [left, right] = a.x < b.x ? [a, b] : [b, a];
  const x1 = left.x + left.w;
  const x2 = right.x;
  const mid = (x1 + x2) / 2;
  return `M ${x1} ${left.cy} C ${mid} ${left.cy}, ${mid} ${right.cy}, ${x2} ${right.cy}`;
}

function Legend() {
  return (
    <ul className="legend" aria-label="What the lines mean">
      <li className="tone-approve">
        <span className="swatch" aria-hidden="true" />
        supports
      </li>
      <li className="tone-reject">
        <span className="swatch" aria-hidden="true" />
        contradicts
      </li>
      <li className="tone-muted">
        <span className="swatch swatch--dashed" aria-hidden="true" />
        read from
      </li>
    </ul>
  );
}

export default function GraphTab({ graph, decision }: { graph: EvidenceGraph; decision: Decision }) {
  const { nodes, height } = useMemo(() => layout(graph), [graph]);
  const [hovered, setHovered] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const active = hovered ?? pinned;
  const activeNode = active ? nodes.get(active) : undefined;

  const touches = (edge: GraphEdge) => edge.source === active || edge.target === active;
  const linked = new Set<string>(active ? [active] : []);
  if (active) graph.edges.filter(touches).forEach((edge) => linked.add(edge.source).add(edge.target));

  return (
    <div>
      <Legend />
      <p className="hint" style={{ marginBottom: "0.8rem" }}>
        Point at a box, or tab to it, to see what it is connected to and where it came from. Click to keep it
        selected.
      </p>

      <div className="graph">
        <svg viewBox={`0 0 ${WIDTH} ${height}`} role="group" aria-label="Evidence graph">
          {COLUMNS.map((column) => (
            <text key={column.kind} className="gcol" x={BOX[column.kind].x} y={22}>
              {column.title}
            </text>
          ))}
          <line className="gcol-rule" x1={0} x2={WIDTH} y1={HEAD} y2={HEAD} />
          {graph.edges.map((edge) => {
            const a = nodes.get(edge.source);
            const b = nodes.get(edge.target);
            if (!a || !b) return null;
            const delay = 0.12 + Math.max(LEVEL[a.kind], LEVEL[b.kind]) * 0.09;
            const dim = active !== null && !touches(edge);
            return (
              <g key={`${edge.source}>${edge.target}`} className={dim ? "gdim is-dim" : "gdim"}>
                {edge.kind === "derived_from" ? (
                  <motion.path
                    d={pathBetween(a, b)}
                    className="gedge gedge--derived_from"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ duration: 0.3, delay }}
                  />
                ) : (
                  <motion.path
                    d={pathBetween(a, b)}
                    className={`gedge gedge--${edge.kind}`}
                    initial={{ pathLength: 0, opacity: 0 }}
                    animate={{ pathLength: 1, opacity: 1 }}
                    transition={{ duration: 0.5, delay, ease: EASE_OUT }}
                  />
                )}
              </g>
            );
          })}

          {[...nodes.values()].map((node) => {
            const dim = active !== null && !linked.has(node.id);
            const classes = ["gnode", `gnode--${node.kind}`];
            if (!node.verified) classes.push("gnode--unverified");
            if (node.kind === "decision") classes.push(`tone-${decision}`);
            if (node.id === active) classes.push("is-active");
            const lines = node.kind === "decision" ? node.sublabel.split(", ") : [node.sublabel];
            const subClass =
              node.kind !== "factor" ? "gnode__sub" : node.sublabel.startsWith("-") ? "gnode__sub gnode__sub--neg" : "gnode__sub gnode__sub--pos";
            const top = node.cy - (lines.length - 1) * 7.5;
            return (
              <g key={node.id} className={dim ? "gdim is-dim" : "gdim"}>
                <motion.g
                  className={classes.join(" ")}
                  role="button"
                  tabIndex={0}
                  aria-pressed={pinned === node.id}
                  aria-label={`${words(node.label)}, ${node.sublabel}`}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ duration: 0.25, delay: LEVEL[node.kind] * 0.09 }}
                  onPointerEnter={() => setHovered(node.id)}
                  onPointerLeave={() => setHovered(null)}
                  onFocus={() => setHovered(node.id)}
                  onBlur={() => setHovered(null)}
                  onClick={() => setPinned(pinned === node.id ? null : node.id)}
                  onKeyDown={(event: KeyboardEvent) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      setPinned(pinned === node.id ? null : node.id);
                    }
                  }}
                >
                  <rect x={node.x} y={node.y} width={node.w} height={node.h} rx={2} />
                  <text x={node.cx} y={top - 3} textAnchor="middle" className="gnode__label">
                    {words(node.label)}
                  </text>
                  {lines.map((line, index) => (
                    <text key={line} x={node.cx} y={top + 13 + index * 14} textAnchor="middle" className={subClass}>
                      {line}
                    </text>
                  ))}
                </motion.g>
              </g>
            );
          })}
        </svg>
      </div>

      <p className="graph__detail" aria-live="polite">
        {activeNode ? (
          <>
            <strong>{words(activeNode.label)}</strong> {activeNode.detail}
          </>
        ) : (
          <span className="hint">Nothing selected. Point at a box to read its quote, source or formula here.</span>
        )}
      </p>
    </div>
  );
}
