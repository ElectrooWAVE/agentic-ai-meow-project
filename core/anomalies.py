"""Anomaly detection and cross-investigation shared-entity analysis.

All outputs are analytical indicators, not proof of fraud or criminal activity.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from core.audit import list_events, log_event
from core.db import get_conn
from core.entities import list_entities
from core.graph import build_graph
from core.provenance import get_entity_provenance
from core.relationships import list_relationships

INDICATOR_DISCLAIMER = "Analytical indicators, not proof of fraud or criminal activity."


def _make_anomaly_id(category: str, entity_id: str, discriminator: str) -> str:
    raw = f"{category}:{entity_id}:{discriminator}"
    return "anom_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _severity_label(score: float) -> str:
    if score >= 75:
        return "high"
    if score >= 45:
        return "medium"
    return "low"


def _reviewed_anomaly_ids(project_id: str, *, db_path: str | Path | None = None) -> set[str]:
    events = list_events(project_id=project_id, event_type="anomaly_reviewed", limit=2000, db_path=db_path)
    return {e["entity_id"] for e in events if e.get("entity_id")}


def mark_anomaly_reviewed(
    project_id: str,
    anomaly_id: str,
    *,
    investigation_id: str | None = None,
    analyst_label: str = "analyst",
    note: str = "",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Mark an anomaly as reviewed in the audit trail without creating a Verified Finding."""
    return log_event(
        project_id=project_id,
        investigation_id=investigation_id,
        event_type="anomaly_reviewed",
        entity_id=anomaly_id,
        analyst_label=analyst_label,
        details={"anomaly_id": anomaly_id, "note": note.strip(), "verified_finding": False},
        db_path=db_path,
    )


def _load_transactions_df(project_id: str, *, db_path: str | Path | None = None) -> pd.DataFrame:
    """Build a DataFrame of transferred_to relationships for anomaly detectors."""
    rels = list_relationships(project_id, relationship_type="transferred_to", limit=50000, db_path=db_path)
    rows: list[dict[str, Any]] = []
    for r in rels:
        attrs = r.get("attributes") or {}
        raw_amt = attrs.get("amount")
        try:
            amount = float(str(raw_amt).replace(",", ""))
        except (TypeError, ValueError):
            continue
        ts = str(r.get("event_timestamp") or "").strip()
        day = ts[:10] if len(ts) >= 10 else ""
        rows.append(
            {
                "relationship_id": r["relationship_id"],
                "transaction_id": str(attrs.get("transaction_id") or r["relationship_id"]),
                "source_entity_id": r["source_entity_id"],
                "source_name": r.get("source_name", r["source_entity_id"]),
                "target_entity_id": r["target_entity_id"],
                "target_name": r.get("target_name", r["target_entity_id"]),
                "amount": amount,
                "timestamp": ts,
                "day": day,
                "source_record_id": r.get("source_record_id") or "",
            }
        )
    return pd.DataFrame(rows)


def _robust_z_scores(values: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Return (modified_z_scores, median, mad) using the 0.6745 MAD scaling factor."""
    med = float(np.median(values))
    mad = float(np.median(np.abs(values - med)))
    if mad == 0.0:
        return np.zeros_like(values, dtype=float), med, 0.0
    z = 0.6745 * (values - med) / mad
    return z, med, mad


def find_cross_investigation_links(
    entity_id: str,
    *,
    project_id: str | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Identify all investigations (formal IDs/names and source case_ref tags) referencing an entity."""
    with get_conn(db_path) as conn:
        ent_row = conn.execute(
            "SELECT entity_id, project_id, name, entity_type FROM entities WHERE entity_id = ?",
            (entity_id,),
        ).fetchone()
        if ent_row is None:
            return {"entity_id": entity_id, "found": False, "investigations": [], "source_record_ids": []}

        pid = project_id or ent_row["project_id"]
        inv_map = {
            r["investigation_id"]: r["name"]
            for r in conn.execute(
                "SELECT investigation_id, name FROM investigations WHERE project_id = ?",
                (pid,),
            ).fetchall()
        }

        formal_invs: set[str] = set()
        for row in conn.execute(
            "SELECT DISTINCT investigation_id FROM investigation_entity_merges WHERE member_entity_id = ?",
            (entity_id,),
        ).fetchall():
            if row["investigation_id"] in inv_map:
                formal_invs.add(inv_map[row["investigation_id"]])

        for row in conn.execute(
            "SELECT DISTINCT investigation_id FROM analyst_notes WHERE entity_id = ?",
            (entity_id,),
        ).fetchall():
            if row["investigation_id"] in inv_map:
                formal_invs.add(inv_map[row["investigation_id"]])

    prov = get_entity_provenance(entity_id, db_path=db_path)
    case_refs: set[str] = set()
    sr_ids: list[str] = []
    for p in prov:
        sr_ids.append(p["source_record_id"])
        raw = p.get("raw") or {}
        tag = str(raw.get("case_ref") or "").strip()
        if tag:
            case_refs.add(tag)

    investigations = sorted(formal_invs | case_refs)
    return {
        "entity_id": entity_id,
        "name": ent_row["name"],
        "entity_type": ent_row["entity_type"],
        "found": True,
        "investigations": investigations,
        "investigation_count": len(investigations),
        "is_shared": len(investigations) >= 2,
        "source_record_ids": list(dict.fromkeys(sr_ids)),
    }


def build_shared_entity_report(
    project_id: str,
    *,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Return a project-wide report of entities appearing in 2+ investigations."""
    entities = list_entities(project_id, limit=10000, db_path=db_path)
    shared: list[dict[str, Any]] = []
    for ent in entities:
        info = find_cross_investigation_links(ent["entity_id"], project_id=project_id, db_path=db_path)
        if info["is_shared"]:
            shared.append(info)
    shared.sort(key=lambda x: (-x["investigation_count"], x["entity_type"], x["name"]))
    return shared


def detect_anomalies(
    project_id: str,
    *,
    investigation_id: str | None = None,
    mad_threshold: float = 3.5,
    iforest_contamination: float = 0.05,
    iforest_random_state: int = 42,
    repeat_min_count: int = 3,
    burst_std_multiplier: float = 3.0,
    degree_percentile: float = 95.0,
    analyst_label: str = "analyst",
    log_audit: bool = True,
    db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """Run all configured anomaly detectors and return explainable indicator records.

    Safe on empty or tiny datasets. Outputs are always labeled as indicators, not proof.
    """
    reviewed_ids = _reviewed_anomaly_ids(project_id, db_path=db_path)
    anomalies: list[dict[str, Any]] = []

    def _add(
        *,
        category: str,
        entity_id: str,
        discriminator: str,
        reason: str,
        measurements: dict[str, Any],
        source_record_ids: list[str],
        severity: float,
        transaction_id: str = "",
    ) -> None:
        aid = _make_anomaly_id(category, entity_id, discriminator)
        sev = round(min(max(float(severity), 0.0), 100.0), 1)
        anomalies.append(
            {
                "anomaly_id": aid,
                "entity_id": entity_id,
                "transaction_id": transaction_id,
                "category": category,
                "reason": reason,
                "measurements": measurements,
                "supporting_source_record_ids": list(dict.fromkeys(s for s in source_record_ids if s)),
                "severity": sev,
                "severity_label": _severity_label(sev),
                "disclaimer": INDICATOR_DISCLAIMER,
                "reviewed": aid in reviewed_ids,
            }
        )

    df = _load_transactions_df(project_id, db_path=db_path)

    if not df.empty:
        # 1a. Robust z-score (MAD) per source account (when >=3 txns)
        for src_id, grp in df.groupby("source_entity_id"):
            if len(grp) < 3:
                continue
            vals = grp["amount"].to_numpy(dtype=float)
            z_scores, med, mad = _robust_z_scores(vals)
            for row, z in zip(grp.to_dict("records"), z_scores):
                if abs(z) > mad_threshold:
                    _add(
                        category="transaction",
                        entity_id=row["source_entity_id"],
                        transaction_id=row["transaction_id"],
                        discriminator=f"mad_acct:{row['transaction_id']}",
                        reason=(
                            f"Transaction {row['transaction_id']} amount ({row['amount']:,.2f}) "
                            f"has robust MAD z-score {z:.2f} (> {mad_threshold}) for account {row['source_name']}."
                        ),
                        measurements={"amount": row["amount"], "mad_z_score": round(float(z), 2), "median": round(med, 2), "mad": round(mad, 2)},
                        source_record_ids=[row["source_record_id"]],
                        severity=min(100.0, 55.0 + abs(float(z)) * 4.0),
                    )

        # 1b. Robust z-score (MAD) across all project transactions (when >=3 txns)
        if len(df) >= 3:
            vals = df["amount"].to_numpy(dtype=float)
            z_scores, med, mad = _robust_z_scores(vals)
            for row, z in zip(df.to_dict("records"), z_scores):
                if abs(z) > mad_threshold:
                    _add(
                        category="transaction",
                        entity_id=row["source_entity_id"],
                        transaction_id=row["transaction_id"],
                        discriminator=f"mad_global:{row['transaction_id']}",
                        reason=(
                            f"Transaction {row['transaction_id']} amount ({row['amount']:,.2f}) "
                            f"from {row['source_name']} to {row['target_name']} is an extreme outlier "
                            f"(global MAD z-score {z:.2f} > {mad_threshold}, median {med:,.2f})."
                        ),
                        measurements={"amount": row["amount"], "mad_z_score": round(float(z), 2), "median": round(med, 2), "mad": round(mad, 2)},
                        source_record_ids=[row["source_record_id"]],
                        severity=min(100.0, 60.0 + min(abs(float(z)), 40.0)),
                    )

        # 2. IsolationForest on amount and pair-frequency features (when >=5 txns)
        pair_counts = df.groupby(["source_entity_id", "target_entity_id"])["transaction_id"].transform("count")
        df["pair_frequency"] = pair_counts
        if len(df) >= 5:
            features = df[["amount", "pair_frequency"]].to_numpy(dtype=float)
            model = IsolationForest(
                contamination=iforest_contamination,
                random_state=iforest_random_state,
            )
            preds = model.fit_predict(features)
            scores = model.decision_function(features)
            for row, pred, score in zip(df.to_dict("records"), preds, scores):
                if pred == -1:
                    _add(
                        category="behavioural",
                        entity_id=row["source_entity_id"],
                        transaction_id=row["transaction_id"],
                        discriminator=f"iforest:{row['transaction_id']}",
                        reason=(
                            f"IsolationForest flagged transaction {row['transaction_id']} "
                            f"(amount {row['amount']:,.2f}, pair frequency {int(row['pair_frequency'])}) "
                            f"as behaviourally unusual (score {score:.3f})."
                        ),
                        measurements={"amount": row["amount"], "pair_frequency": int(row["pair_frequency"]), "iforest_score": round(float(score), 4)},
                        source_record_ids=[row["source_record_id"]],
                        severity=72.0,
                    )

        # 3. Repeated identical or round-amount transfers between the same pair (3+)
        for (src_id, tgt_id), grp in df.groupby(["source_entity_id", "target_entity_id"]):
            if len(grp) < repeat_min_count:
                continue
            # Check identical amounts first
            for amt, sub in grp.groupby("amount"):
                if len(sub) >= repeat_min_count:
                    is_round = float(amt) >= 1000.0 and (float(amt) % 1000.0 == 0.0)
                    kind = "identical round-amount" if is_round else "identical"
                    tx_ids = sub["transaction_id"].tolist()
                    sr_ids = sub["source_record_id"].tolist()
                    src_name = sub["source_name"].iloc[0]
                    tgt_name = sub["target_name"].iloc[0]
                    _add(
                        category="transaction",
                        entity_id=src_id,
                        transaction_id=",".join(tx_ids[:5]),
                        discriminator=f"repeat:{tgt_id}:{amt}",
                        reason=(
                            f"Detected {len(sub)} {kind} transfers of {float(amt):,.2f} "
                            f"from {src_name} to {tgt_name} (threshold >= {repeat_min_count})."
                        ),
                        measurements={"count": int(len(sub)), "amount": float(amt), "is_round_amount": bool(is_round)},
                        source_record_ids=sr_ids,
                        severity=min(95.0, 55.0 + len(sub) * 5.0),
                    )

        # 4. Temporal burst: 24h (daily) transaction count > mean + k * std
        daily_df = df[df["day"] != ""]
        if not daily_df.empty:
            daily_counts = daily_df.groupby("day").size()
            if len(daily_counts) >= 3:
                mean_cnt = float(daily_counts.mean())
                std_cnt = float(daily_counts.std(ddof=0))
                if std_cnt > 0.0:
                    threshold = mean_cnt + burst_std_multiplier * std_cnt
                    for day, cnt in daily_counts.items():
                        if float(cnt) > threshold:
                            sub = daily_df[daily_df["day"] == day]
                            _add(
                                category="temporal",
                                entity_id=f"day:{day}",
                                transaction_id=",".join(sub["transaction_id"].tolist()[:5]),
                                discriminator=f"burst:{day}",
                                reason=(
                                    f"Temporal burst on {day}: {int(cnt)} transactions "
                                    f"exceeds mean + {burst_std_multiplier}*std ({threshold:.2f})."
                                ),
                                measurements={"day": day, "count": int(cnt), "mean": round(mean_cnt, 2), "std": round(std_cnt, 2), "threshold": round(threshold, 2)},
                                source_record_ids=sub["source_record_id"].tolist(),
                                severity=78.0,
                            )

    # 5a. Network: degree above configured percentile (default 95th)
    G, _ = build_graph(project_id, project_wide=True, max_nodes=5000, max_edges=20000, db_path=db_path)
    if G.number_of_nodes() >= 3:
        degrees = np.array([G.degree(n) for n in G.nodes()], dtype=float)
        deg_cutoff = float(np.percentile(degrees, degree_percentile))
        for nid, deg in zip(G.nodes(), degrees):
            if deg > deg_cutoff and deg >= 2:
                ndata = G.nodes[nid]
                prov = get_entity_provenance(nid, db_path=db_path)
                _add(
                    category="network",
                    entity_id=nid,
                    discriminator=f"degree:{int(deg)}",
                    reason=(
                        f"Entity {ndata.get('name', nid)} ({ndata.get('entity_type', '')}) has degree "
                        f"{int(deg)}, above the {degree_percentile:g}th percentile ({deg_cutoff:.2f})."
                    ),
                    measurements={"degree": int(deg), "percentile_cutoff": round(deg_cutoff, 2), "percentile": degree_percentile},
                    source_record_ids=[p["source_record_id"] for p in prov],
                    severity=65.0,
                )

    # 5b. Network: entities appearing in multiple investigations
    for item in build_shared_entity_report(project_id, db_path=db_path):
        inv_list = ", ".join(item["investigations"])
        _add(
            category="network",
            entity_id=item["entity_id"],
            discriminator="cross_inv",
            reason=(
                f"Entity {item['name']} ({item['entity_type']}) appears across "
                f"{item['investigation_count']} investigations: {inv_list}."
            ),
            measurements={"investigation_count": item["investigation_count"], "investigations": item["investigations"]},
            source_record_ids=item["source_record_ids"],
            severity=80.0,
        )

    anomalies.sort(key=lambda a: (-a["severity"], a["category"], a["entity_id"]))

    if log_audit:
        log_event(
            project_id=project_id,
            investigation_id=investigation_id,
            event_type="anomaly_detection_run",
            entity_id=None,
            analyst_label=analyst_label,
            details={
                "anomaly_count": len(anomalies),
                "mad_threshold": mad_threshold,
                "iforest_contamination": iforest_contamination,
                "repeat_min_count": repeat_min_count,
                "burst_std_multiplier": burst_std_multiplier,
                "degree_percentile": degree_percentile,
            },
            db_path=db_path,
        )

    return anomalies
