"""Evidence graph: sources -> claims -> factors -> decision.

Built with networkx from a DecisionTrace alone. Edge kinds: derived_from
(a claim was read from a source), supports and contradicts. graph_payload
turns the graph into plain JSON, which the web interface draws.
"""
from __future__ import annotations

import networkx as nx

from trustchain.config import CONFLICT_GAP_PCT
from trustchain.conflicts import gap_pct, usable
from trustchain.schemas import DecisionTrace
from trustchain.scoring import lean


def _number(value: float | str) -> str:
    return f"{value:,.0f}" if isinstance(value, (int, float)) else str(value)


def build_graph(trace: DecisionTrace) -> nx.DiGraph:
    """Every node carries: kind, label, sublabel, detail (shown on hover) and verified."""
    graph = nx.DiGraph()

    for s in trace.sources:
        graph.add_node(
            s.source_id,
            kind="source",
            label=f"{s.source_id} {s.type}",
            sublabel=f"reliability {s.reliability:.2f}" + (", stale" if s.stale else ""),
            detail=f"{s.type}, issued {s.timestamp}, read by the {s.extracted_by} extractor.",
            verified=True,
        )

    for c in trace.claims:
        graph.add_node(
            c.claim_id,
            kind="claim",
            label=f"{c.claim_id} {c.field}",
            sublabel=_number(c.value),
            detail=f'Quote: "{c.quote}"' + ("" if c.quote_verified else " Not found in the source, so this claim is ignored."),
            verified=c.quote_verified,
        )
        graph.add_edge(c.claim_id, c.source_id, kind="derived_from")

    # A claim contradicts the trusted claim when it is more than the allowed gap away from it.
    claims = {c.claim_id: c for c in trace.claims}
    for conflict in trace.conflicts:
        trusted = claims[conflict.trusted_claim_id]
        for claim_id in conflict.claim_ids:
            other = claims[claim_id]
            if other is not trusted and usable(other) and gap_pct(float(other.value), float(trusted.value)) > CONFLICT_GAP_PCT:
                graph.add_edge(claim_id, trusted.claim_id, kind="contradicts")

    verdict = "decision"
    graph.add_node(
        verdict,
        kind="decision",
        label=trace.decision,
        sublabel=f"score {trace.p_approve:.2f}, confidence {trace.calibrated_confidence:.2f}",
        detail=trace.explanation,
        verified=True,
    )
    direction = 1 if lean(trace.p_approve) == "approve" else -1
    for f in trace.factors:
        node = f"factor:{f.name}"
        graph.add_node(
            node,
            kind="factor",
            label=f.name,
            sublabel=f"{f.contribution:+.2f}",
            detail=f"Weight {f.weight} x signal {f.signal} = {f.contribution:+.4f}." + (f" {f.note}." if f.note else ""),
            verified=True,
        )
        for claim_id in f.based_on:
            graph.add_edge(claim_id, node, kind="supports")
        if f.contribution != 0:  # a factor backs the side the score leans to, or pulls against it
            kind = "supports" if f.contribution * direction > 0 else "contradicts"
            graph.add_edge(node, verdict, kind=kind)
    return graph


def graph_payload(trace: DecisionTrace) -> dict:
    """The graph as JSON: a list of nodes and a list of edges."""
    graph = build_graph(trace)
    return {
        "nodes": [{"id": node, **data} for node, data in graph.nodes(data=True)],
        "edges": [{"source": start, "target": end, "kind": data["kind"]} for start, end, data in graph.edges(data=True)],
    }
