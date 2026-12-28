"""Allowlisted scientific adapters. No caller-supplied paths, URLs or function names."""

import json
import re
import sqlite3
import threading
import multiprocessing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Literal
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from .contracts import Strict, ToolResult, ResearchReport, Finding
from .store import InvestigationStore
from ..models import resolved_data_dir
from ..registry import list_datasets
from ..analysis_inputs import load_input, InputUnavailable
from ..analysis_models import AnalysisConfig, AnalysisRequest
from ..analysis_service import AnalysisStore, run_analysis
from ..fetch_demo import digest
from ..evidence_repository import Graph, stable, GraphError
from ..evidence_schema import N, EvidenceInput
from ..evidence_provenance import sync, ref
from ..evidence_knowledge import register_evidence
from ..evidence_routes import trace_data

ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_:.\-]{0,159}$")
BAD_STATES = {"STALE", "INVALIDATED", "SUPERSEDED", "WITHDRAWN"}
GRAPH_TYPES = {
    N.DATASET,
    N.COHORT,
    N.PARTICIPANT,
    N.SESSION,
    N.OBSERVATION,
    N.OBSERVATION_VERSION,
    N.QUALITY_ASSESSMENT,
    N.PROCESSING_OPERATION,
    N.ANALYSIS_RUN,
    N.ANALYSIS_RESULT,
    N.UNCERTAINTY_REPORT,
    N.EVIDENCE,
    N.HYPOTHESIS,
    N.HYPOTHESIS_VERSION,
    N.CLAIM,
    N.CLAIM_VERSION,
}
GRAPH_FIELDS = ("node_id", "node_type", "status")
EVIDENCE_LOCK = threading.RLock()
OUTPUT_FIELDS = {
    "reason_investigation": ("set_id", "outcome"),
    "list_datasets": ("items",),
    "list_cohorts": ("items",),
    "list_participants": ("items",),
    "list_sessions": ("items",),
    "list_observations": ("items",),
    "get_dataset_metadata": ("dataset_id",),
    "get_participant_metadata": ("participant_id",),
    "get_session_manifest": ("session_id",),
    "get_observation_metadata": ("observation_id",),
    "fetch_observation": ("observation_id", "shape", "valid_fraction"),
    "inspect_quality": ("observation_id", "valid_fraction", "node_ids"),
    "inspect_observation_lineage": ("observation_id", "checksum"),
    "get_analysis_capabilities": ("modality", "functional"),
    "request_signal_analysis": ("id", "status"),
    "request_connectivity_analysis": ("id", "status"),
    "request_state_reconstruction": ("id", "status"),
    "get_analysis_status": ("analysis_run_id", "status"),
    "get_analysis_result": ("analysis_run_id", "status", "artifacts"),
    "inspect_uncertainty": ("analysis_run_id", "uncertainty"),
    "query_evidence_graph": ("items",),
    "trace_provenance": ("root", "nodes", "paths"),
    "inspect_evidence": ("node_id", "node_type", "status"),
    "register_evidence": ("evidence_id", "source_node_id"),
    "retrieve_historical_findings": ("investigation_id", "findings"),
    "record_investigation_note": ("record_id",),
    "persist_decision_record": ("record_id",),
    "checkpoint_investigation": ("record_id",),
    "submit_research_report": ("record_id",),
}


class PublicData(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)


@lru_cache(maxsize=None)
def output_model(tool_id):
    types = {
        "items": list[dict[str, Any]],
        "nodes": list[dict[str, Any]],
        "findings": list[dict[str, Any]],
        "shape": list[int],
        "node_ids": list[str],
        "valid_fraction": float,
        "paths": dict[str, Any],
        "artifacts": dict[str, str],
        "uncertainty": dict[str, Any],
        "functional": list[str],
    }
    return create_model(
        tool_id + "_data",
        __base__=PublicData,
        **{key: (types.get(key, str), ...) for key in OUTPUT_FIELDS[tool_id]},
    )


@lru_cache(maxsize=None)
def result_model(tool_id):
    return create_model(tool_id + "_result", __base__=ToolResult, data=(output_model(tool_id), ...))


class Empty(Strict):
    pass


class ById(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_:.\-]{0,159}$")


class Filter(Strict):
    dataset_id: str | None = None
    cohort_id: str | None = None
    participant_id: str | None = None
    session_id: str | None = None
    modality: str | None = None


class AnalysisArgs(ById):
    config: AnalysisConfig


class EvidenceArgs(ById):
    description: str = Field(min_length=1, max_length=1000)
    artifact: Literal["functional.npz", "signals.npz", "latent.npz", "effective.npz"] | None = None


class NoteArgs(Strict):
    text: str = Field(min_length=1, max_length=4000)


class DecisionArgs(Strict):
    task_id: str
    policy: str
    observed_facts: dict
    alternatives: list[str]
    selected_action: str
    reason: str
    expected_output: str


class ReportArgs(Strict):
    report: ResearchReport


class RecordArgs(Strict):
    record_id: str = Field(pattern=r"^[A-Za-z0-9-]{1,100}$")


class GraphFilter(Strict):
    node_type: str
    status: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    description: str
    schema: type
    handler: Callable
    permission: str = "OBSERVATION_ACCESS"
    modalities: tuple = ("fMRI", "EEG")
    preconditions: str = "Validated identifiers and observation access"
    idempotent: bool = True
    timeout: int = 60

    def describe(self):
        return {
            "tool_id": self.tool_id,
            "description": self.description,
            "input_schema": self.schema.model_json_schema(),
            "output_schema": result_model(self.tool_id).model_json_schema(),
            "permissions": [self.permission],
            "modalities": self.modalities,
            "preconditions": self.preconditions,
            "idempotent": self.idempotent,
            "timeout_seconds": self.timeout,
            "errors": list(ToolResult.model_fields["status"].annotation.__args__),
        }


def analysis_worker(root, payload, pipe):
    try:
        doc = run_analysis(AnalysisRequest.model_validate(payload), AnalysisStore(Path(root)))
        pipe.send({"id": doc["analysis_run_id"], "status": doc["status"]})
    except Exception as exc:
        pipe.send({"error": type(exc).__name__})
    finally:
        pipe.close()


class Gateway:
    """A policy can invoke only registered tools with validated arguments."""

    def __init__(self, root=None, permissions=("OBSERVATION_ACCESS",)):
        self.root = Path(root) if root else resolved_data_dir()
        self.permissions = frozenset(permissions)
        self.registry = {}
        self.evidence_lock = EVIDENCE_LOCK
        self._register()

    def _register(self):
        def add(name, schema, handler, description, **kw):
            self.registry[name] = ToolSpec(name, description, schema, handler, **kw)

        for name in ("list_datasets", "list_cohorts"):
            add(
                name,
                Empty,
                lambda a, c, n=name: {"items": self.catalog()[n[5:]]},
                "Discover public " + name[5:],
            )
        for name, collection, key in (
            ("get_dataset_metadata", "datasets", "dataset_id"),
            ("get_participant_metadata", "participants", "participant_id"),
            ("get_session_manifest", "sessions", "session_id"),
            ("get_observation_metadata", "observations", "observation_id"),
        ):
            add(
                name,
                ById,
                lambda a, c, col=collection, k=key: self.lookup(col, k, a.id),
                "Read public " + collection + " metadata",
            )
        add(
            "list_participants",
            Filter,
            lambda a, c: self.filtered("participants", a),
            "List scoped participants",
        )
        add("list_sessions", Filter, lambda a, c: self.filtered("sessions", a), "List scoped sessions")
        add(
            "list_observations",
            Filter,
            lambda a, c: self.filtered("observations", a),
            "List permitted observations",
        )
        add("fetch_observation", ById, self.fetch, "Verify observation artifact and return axis summary")
        add("inspect_quality", ById, self.quality, "Inspect source quality and coverage")
        add("inspect_observation_lineage", ById, self.lineage, "Read observation version and checksums")
        add("get_analysis_capabilities", ById, self.capabilities, "Inspect supported modality methods")
        for name in (
            "request_signal_analysis",
            "request_connectivity_analysis",
            "request_state_reconstruction",
        ):
            add(
                name,
                AnalysisArgs,
                lambda a, c, n=name: self.analyse(a, n, c),
                "Run the scientific analysis service",
                timeout=300,
            )
        for name in ("get_analysis_status", "get_analysis_result", "inspect_uncertainty"):
            add(name, ById, lambda a, c, n=name: self.analysis_read(a.id, n), "Inspect persisted analysis")
        add("query_evidence_graph", GraphFilter, self.graph_query, "Query permitted graph node types")
        add("trace_provenance", ById, self.trace, "Trace permitted scientific provenance")
        add("inspect_evidence", ById, self.evidence, "Inspect current evidence status")
        add("register_evidence", EvidenceArgs, self.register, "Register or reuse derived evidence")
        add(
            "reason_investigation",
            ById,
            self.reason_investigation,
            "Assess persisted findings against competing explanations",
            timeout=180,
        )
        add(
            "retrieve_historical_findings", RecordArgs, self.history, "Retrieve scoped investigation findings"
        )
        for name, schema in (
            ("record_investigation_note", NoteArgs),
            ("persist_decision_record", DecisionArgs),
            ("checkpoint_investigation", Empty),
            ("submit_research_report", ReportArgs),
        ):
            add(
                name,
                schema,
                lambda a, c, n=name: self.persist(n, a, c),
                "Persist a runtime record",
                idempotent=name == "submit_research_report",
            )

    def invoke(self, name, payload, context=None):
        spec = self.registry.get(name)
        if not spec or spec.permission not in self.permissions:
            return ToolResult(status="INVALID_INPUT", error="Tool is unregistered or permission denied")
        try:
            args = spec.schema.model_validate(payload)
            for field, value in args.model_dump().items():
                if isinstance(value, str) and field in ("id", "record_id"):
                    if not ID.fullmatch(value):
                        raise ValueError("Invalid identifier")
            data = spec.handler(args, context or {})
            if isinstance(data, ToolResult):
                if data.status in ("SUCCESS", "SUCCESS_WITH_WARNINGS", "PARTIAL"):
                    # Some adapters include additional public metadata.
                    required = {k: data.data[k] for k in OUTPUT_FIELDS[name]}
                    output_model(name).model_validate(required)
                return data
            required = {k: data[k] for k in OUTPUT_FIELDS[name]}
            output_model(name).model_validate(required)
            return ToolResult(status="SUCCESS", data=data)
        except (ValidationError, ValueError) as exc:
            return ToolResult(status="INVALID_INPUT", error=str(exc)[:300])
        except (KeyError, InputUnavailable, FileNotFoundError, GraphError) as exc:
            return ToolResult(status="NOT_AVAILABLE", error=str(exc)[:300])
        except (TimeoutError, multiprocessing.TimeoutError):
            return ToolResult(status="TIMEOUT", error="Scientific tool exceeded its time limit")
        except Exception as exc:
            return ToolResult(status="RETRYABLE_FAILURE", error=type(exc).__name__)

    def reason_investigation(self, args, context):
        if context.get("investigation_id") != args.id:
            raise ValueError("Reasoning must be scoped to the current investigation")
        from .store import InvestigationStore
        from ..reasoning.service import generate

        run = InvestigationStore(self.root).get(args.id)
        if not run:
            return ToolResult(status="NOT_AVAILABLE", error="Investigation not found")
        result = generate(run, self.root)
        comparison = next(r for r in result["records"] if r["kind"] == "comparison")
        return {"set_id": result["set_id"], "outcome": comparison["outcome"]}

    def catalog(self):
        datasets = {
            d.dataset_id: {
                "dataset_id": d.dataset_id,
                "name": d.dataset_name,
                "modalities": d.modalities,
                "origin": d.dataset_origin.value,
            }
            for d in list_datasets()
        }
        cohorts, participants, sessions, observations = {}, {}, {}, {}
        path = self.root / "metadata.sqlite3"
        if not path.exists():
            return dict(
                datasets=list(datasets.values()), cohorts=[], participants=[], sessions=[], observations=[]
            )
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:

            def rows(table):
                try:
                    return [
                        json.loads(r[0]) for r in db.execute("SELECT document FROM " + table + " ORDER BY id")
                    ]
                except sqlite3.OperationalError:
                    return []

            observed = rows("observed_sessions")
            has_observed_table = bool(
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observed_sessions'"
                ).fetchone()
            )
            current_by_session = {s["session_id"]: set(s["observation_ids"]) for s in observed}
            for session in observed:
                sid, pid, ds = session["session_id"], session["participant_id"], session["dataset_id"]
                sessions[sid] = session
                participants.setdefault(
                    pid, {"participant_id": pid, "dataset_id": ds, "cohort_id": ds, "origin": "SYNTHETIC"}
                )
                datasets.setdefault(
                    ds,
                    {
                        "dataset_id": ds,
                        "name": "Synthetic longitudinal observations",
                        "modalities": ["fMRI", "EEG"],
                        "origin": "SYNTHETIC",
                    },
                )
                cohort = cohorts.setdefault(ds, {"cohort_id": ds, "dataset_id": ds, "participant_ids": []})
                if pid not in cohort["participant_ids"]:
                    cohort["participant_ids"].append(pid)

            for imp in rows("imports"):
                d, co = imp["dataset"], imp["cohort"]
                datasets[d["dataset_id"]] = {
                    "dataset_id": d["dataset_id"],
                    "name": d["dataset_name"],
                    "modalities": d.get("modalities", []),
                    "origin": d.get("dataset_origin"),
                }
                cohorts[co["cohort_id"]] = {
                    "cohort_id": co["cohort_id"],
                    "dataset_id": co.get("dataset_id"),
                    "participant_ids": co["participant_ids"],
                }
                for p in imp["participants"]:
                    participants[p["participant_id"]] = {
                        k: p.get(k) for k in ("participant_id", "dataset_id", "cohort_id", "origin")
                    }
                    for s in p.get("sessions", []):
                        sessions[s["session_id"]] = {
                            k: s.get(k) for k in ("session_id", "participant_id", "session_number")
                        }
                        sessions[s["session_id"]].update(
                            dataset_id=d["dataset_id"], cohort_id=co["cohort_id"]
                        )
            for raw in rows("observations") + rows("sim_observations"):
                # Legacy simulator inspection records lack an agent-facing session contract.
                if not all(
                    raw.get(k) for k in ("observation_id", "participant_id", "session_id", "dataset_id")
                ):
                    continue
                oid = raw["observation_id"]
                simulated = raw.get("origin") == "SIMULATED_OBSERVATION"
                ds, pid, sid = raw.get("dataset_id"), raw["participant_id"], raw["session_id"]
                if simulated and has_observed_table and oid not in current_by_session.get(sid, set()):
                    continue
                cohort = raw.get("cohort_id") or ds
                if simulated:
                    datasets.setdefault(
                        ds,
                        {
                            "dataset_id": ds,
                            "name": "Synthetic longitudinal observations",
                            "modalities": ["fMRI", "EEG"],
                            "origin": "SYNTHETIC",
                        },
                    )
                    cohorts.setdefault(cohort, {"cohort_id": cohort, "dataset_id": ds, "participant_ids": []})
                    if pid not in cohorts[cohort]["participant_ids"]:
                        cohorts[cohort]["participant_ids"].append(pid)
                participants.setdefault(
                    pid,
                    {
                        "participant_id": pid,
                        "dataset_id": ds,
                        "cohort_id": cohort,
                        "origin": raw.get("origin"),
                    },
                )
                sessions.setdefault(
                    sid,
                    {
                        "session_id": sid,
                        "participant_id": pid,
                        "session_number": raw.get("session_index"),
                        "dataset_id": ds,
                        "cohort_id": cohort,
                    },
                )
                nodes = raw.get("region_ids") or raw.get("channel_ids") or []
                miss = raw.get("missingness_summary") or {}
                version_id = stable("eg", N.OBSERVATION_VERSION, ref("observation_version", oid))
                try:
                    state = db.execute("SELECT status FROM eg_states WHERE id=?", (version_id,)).fetchone()
                except sqlite3.OperationalError:
                    state = None
                observations[oid] = {
                    "observation_id": oid,
                    "dataset_id": ds,
                    "cohort_id": cohort,
                    "participant_id": pid,
                    "session_id": sid,
                    "modality": raw["modality"],
                    "origin": "SYNTHETIC" if simulated else "REAL_SOURCE",
                    "task": raw.get("task"),
                    "acquisition": {
                        k: (
                            raw.get("acquisition_configuration") or raw.get("acquisition_metadata") or {}
                        ).get(k)
                        for k in (
                            "protocol",
                            "interval",
                            "spatial_resolution_mm",
                            "gain",
                            "offset",
                            "noise",
                            "drift",
                            "repetition_time",
                            "sampling_frequency",
                        )
                        if (
                            raw.get("acquisition_configuration") or raw.get("acquisition_metadata") or {}
                        ).get(k)
                        is not None
                    }
                    | {
                        k: raw[k] for k in ("repetition_time", "sampling_frequency") if raw.get(k) is not None
                    },
                    "status": raw.get("status") or raw.get("processing_status", "complete"),
                    "checksum": raw.get("checksum"),
                    "node_ids": nodes,
                    "shape": raw.get("data_shape") or raw.get("shape"),
                    "missing_regions": miss.get("missing_regions", []),
                    "invalid_cells": miss.get("invalid_cells", 0),
                    "version_status": state[0] if state else "UNREGISTERED",
                }
            for sid, session in sessions.items():
                session["observation_ids"] = [
                    o["observation_id"] for o in observations.values() if o["session_id"] == sid
                ]
        return {
            "datasets": list(datasets.values()),
            "cohorts": list(cohorts.values()),
            "participants": list(participants.values()),
            "sessions": list(sessions.values()),
            "observations": list(observations.values()),
        }

    def lookup(self, collection, key, value):
        for item in self.catalog()[collection]:
            if item.get(key) == value:
                return item
        raise KeyError("Resource not found")

    def filtered(self, collection, args):
        filters = args.model_dump(exclude_none=True)
        for value in filters.values():
            if not ID.fullmatch(value):
                raise ValueError("Invalid filter identifier")
        return {
            "items": [r for r in self.catalog()[collection] if all(r.get(k) == v for k, v in filters.items())]
        }

    def fetch(self, args, context):
        data = load_input(args.id, self.root)
        info = data["info"]
        values = data["values"]
        coverage = []
        for j, node in enumerate(info["node_ids"]):
            finite = values[:, j][np.isfinite(values[:, j])]
            usable = len(finite) >= 10 and float(finite.std()) >= 1e-12
            coverage.append({"id": node, "coverage": len(finite) / len(values), "usable": usable})
        return {
            "observation_id": args.id,
            "checksum": info["checksum"],
            "shape": list(data["values"].shape),
            "valid_fraction": float(np.isfinite(data["values"]).mean()),
            "node_ids": info["node_ids"],
            "time_unit": info["time_unit"],
            "step": info["step"],
            "simulated": info["simulated"],
            "node_coverage": coverage,
        }

    def quality(self, args, context):
        meta = self.lookup("observations", "observation_id", args.id)
        if meta["version_status"] in BAD_STATES:
            return ToolResult(status="NOT_AVAILABLE", error="Observation version is obsolete")
        fetched = self.fetch(args, context)
        warnings = []
        if meta["missing_regions"]:
            warnings.append("Missing atlas parcels: " + ", ".join(meta["missing_regions"]))
        if fetched["valid_fraction"] < 1:
            warnings.append("Recording contains missing samples")
        unusable = [n["id"] for n in fetched["node_coverage"] if not n["usable"]]
        if unusable:
            warnings.append("Unusable nodes: " + ", ".join(unusable))
        if meta["status"] in ("failed_qc", "corrupted_metadata", "channel_order_mismatch"):
            return ToolResult(status="NOT_AVAILABLE", error="Source integrity assessment failed")
        return ToolResult(
            status="SUCCESS_WITH_WARNINGS" if warnings else "SUCCESS",
            data={
                **meta,
                "valid_fraction": fetched["valid_fraction"],
                "node_coverage": fetched["node_coverage"],
                "unusable_nodes": unusable,
            },
            warnings=warnings,
        )

    def lineage(self, args, context):
        meta = self.lookup("observations", "observation_id", args.id)
        data = load_input(args.id, self.root)["info"]
        return {
            "observation_id": args.id,
            "checksum": meta["checksum"],
            "artifact_checksums": data["input_files"],
            "origin": meta["origin"],
        }

    def capabilities(self, args, context):
        if args.id not in ("fMRI", "EEG"):
            raise ValueError("Unsupported modality")
        return {
            "modality": args.id,
            "signal": True,
            "functional": ["pearson", "spearman", "partial"] if args.id == "fMRI" else ["imag_coherence"],
            "effective": args.id == "fMRI",
            "latent": "synthetic regional only",
        }

    def analyse(self, args, name, context):
        meta = self.lookup("observations", "observation_id", args.id)
        cfg = args.config
        if meta["modality"] == "EEG" and (
            cfg.functional not in ("auto", "imag_coherence", "none") or cfg.effective or cfg.latent
        ):
            return ToolResult(status="NOT_ESTIMABLE", error="EEG supports sensor-space analysis only")
        if name == "request_state_reconstruction" and (
            meta["origin"] != "SYNTHETIC" or meta["modality"] != "fMRI"
        ):
            return ToolResult(
                status="NOT_ESTIMABLE", error="State reconstruction requires synthetic regional measurements"
            )
        if name == "request_signal_analysis":
            cfg = cfg.model_copy(update={"functional": "none", "effective": False, "latent": False})
        if name == "request_state_reconstruction":
            cfg = cfg.model_copy(update={"functional": "none", "effective": False, "latent": True})
        request = AnalysisRequest(observation_id=args.id, config=cfg)
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=analysis_worker, args=(str(self.root), request.model_dump(), child))
        proc.start()
        child.close()
        try:
            timeout = min(300, context.get("timeout", 300))
            if not parent.poll(timeout):
                proc.terminate()
                raise TimeoutError()
            try:
                result = parent.recv()
            except EOFError as exc:
                raise RuntimeError("Analysis worker exited") from exc
        finally:
            parent.close()
            proc.join(5)
            if proc.is_alive():
                proc.terminate()
                proc.join()
        if "error" in result:
            return ToolResult(status="RETRYABLE_FAILURE", error=result["error"])
        if result["status"] == "FAILED":
            return ToolResult(status="NON_RETRYABLE_FAILURE", data=result, error="Analysis failed")
        if result["status"] not in ("COMPLETED", "COMPLETED_WITH_WARNINGS"):
            return ToolResult(status="RETRYABLE_FAILURE", data=result, error="Analysis incomplete")
        return result

    def analysis_read(self, rid, name):
        store = AnalysisStore(self.root)
        doc = store.get(rid)
        if not doc:
            raise KeyError("Analysis not found")
        if name == "get_analysis_status":
            return {"analysis_run_id": rid, "status": doc["status"]}
        if name == "inspect_uncertainty":
            return {"analysis_run_id": rid, "uncertainty": doc.get("uncertainty", {})}
        for filename, expected in doc.get("artifacts", {}).items():
            if filename not in (
                "signals.npz",
                "functional.npz",
                "effective.npz",
                "latent.npz",
                "quality.npz",
            ):
                return ToolResult(status="INVALID_INPUT", error="Unrecognized artifact")
            path = store.folder / rid / filename
            if not path.is_file() or digest(path) != expected:
                return ToolResult(status="NOT_AVAILABLE", error="Analysis artifact checksum mismatch")
        result = {
            k: doc.get(k)
            for k in (
                "analysis_run_id",
                "input_observation_ids",
                "participant_id",
                "session_id",
                "dataset_id",
                "modality",
                "simulated",
                "task",
                "time_unit",
                "input_step",
                "status",
                "node_ids",
                "functional",
                "effective",
                "latent",
                "structural",
                "configuration",
                "method_version",
                "source_checksum",
                "artifacts",
            )
        }
        arrays = store.arrays(rid, "functional") if doc.get("artifacts", {}).get("functional.npz") else {}
        weights = arrays.get("w0_weights")
        if weights is not None and weights.ndim == 2:
            mask = np.triu(np.isfinite(weights), 1)
            if mask.any():
                i, j = np.unravel_index(np.argmax(np.where(mask, np.abs(weights), -np.inf)), weights.shape)
                result["strongest_pair"] = {
                    "nodes": [doc["node_ids"][i], doc["node_ids"][j]],
                    "value": float(weights[i, j]),
                    "finite_pairs": int(mask.sum()),
                }
                result["pairs"] = [
                    {
                        "nodes": [doc["node_ids"][i], doc["node_ids"][j]],
                        "value": float(weights[i, j]),
                        **{
                            key: float(arrays["w0_" + key][i, j])
                            if np.isfinite(arrays["w0_" + key][i, j])
                            else None
                            for key in ("low", "high", "se", "support")
                            if "w0_" + key in arrays
                        },
                    }
                    for i, j in list(zip(*np.where(mask)))[:512]
                ]
        result["quality"] = {
            "warnings": doc.get("quality", {}).get("warnings", []),
            "missingness": doc.get("quality", {}).get("missingness", {}),
            "nodes": [
                {k: n.get(k) for k in ("id", "coverage", "flat", "valid_samples")}
                for n in doc.get("quality", {}).get("nodes", [])
            ],
        }
        return result

    def graph_node(self, args, context):
        g = Graph(self.root)
        with g.transaction() as db:
            node = g.node(db, args.id)
        if node["node_type"] not in GRAPH_TYPES:
            raise ValueError("Graph node type is privileged")
        return {k: node.get(k) for k in GRAPH_FIELDS} | {
            "reference": {
                k: v
                for k, v in node.get("canonical_reference", {}).items()
                if k in ("kind", "id", "artifact")
            }
        }

    def graph_query(self, args, context):
        if args.node_type not in GRAPH_TYPES:
            raise ValueError("Graph node type is privileged or unsupported")
        g = Graph(self.root)
        with g.transaction() as db:
            rows = db.execute(
                "SELECT n.id,n.type,s.status FROM eg_nodes n JOIN eg_states s ON n.id=s.id "
                "WHERE n.type=? AND (? IS NULL OR s.status=?) ORDER BY n.id LIMIT ?",
                (args.node_type, args.status, args.status, args.limit),
            ).fetchall()
            items = []
            for r in rows:
                item = {"node_id": r[0], "node_type": r[1], "status": r[2]}
                if args.node_type in (N.HYPOTHESIS_VERSION, N.CLAIM_VERSION):
                    node = g.node(db, r[0])
                    item["knowledge"] = {
                        k: node["metadata"].get(k)
                        for k in (
                            "label",
                            "text",
                            "claim_type",
                            "participant_ids",
                            "cohort_id",
                            "regions",
                            "modality",
                            "temporal_scope",
                            "assumptions",
                            "limitations",
                        )
                    }
                items.append(item)
        return {"items": items}

    def trace(self, args, context):
        self.graph_node(args, context)
        raw = trace_data(Graph(self.root), args.id)
        nodes = {
            n["node_id"]: {k: n.get(k) for k in GRAPH_FIELDS}
            for n in raw["nodes"]
            if n["node_type"] in GRAPH_TYPES
        }
        paths = {
            k: v
            for k, v in raw["paths"].items()
            if k in nodes and all(e["from"] in nodes and e["to"] in nodes for e in v)
        }
        return {"root": args.id, "nodes": list(nodes.values()), "paths": paths}

    def evidence(self, args, context):
        node = self.graph_node(args, context)
        if node["node_type"] != N.EVIDENCE:
            raise ValueError("Expected evidence")
        return node

    def register(self, args, context):
        store = AnalysisStore(self.root)
        doc = store.get(args.id)
        artifacts = (doc or {}).get("artifacts", {})
        artifact = args.artifact or next(
            (a for a in ("functional.npz", "signals.npz", "latent.npz", "effective.npz") if a in artifacts),
            None,
        )
        if not artifact or artifact not in artifacts:
            return ToolResult(status="NOT_ESTIMABLE", error="No analysis artifact to register")
        path = store.folder / args.id / artifact
        if not path.is_file() or digest(path) != artifacts[artifact]:
            return ToolResult(status="NOT_AVAILABLE", error="Analysis artifact checksum mismatch")
        source = stable("eg", N.ANALYSIS_RESULT, ref("analysis_artifact", args.id, artifact=artifact))
        with self.evidence_lock:
            g = Graph(self.root)
            sync(g)
            with g.transaction() as db:
                row = db.execute(
                    "SELECT n.id FROM eg_edges e JOIN eg_nodes n ON n.id=e.src "
                    "JOIN eg_states s ON s.id=n.id WHERE e.dst=? AND e.rel='DERIVED_FROM' "
                    "AND n.type='EVIDENCE' AND s.status IN ('VALID','QUALITY_LIMITED') ORDER BY n.id LIMIT 1",
                    (source,),
                ).fetchone()
            if row:
                return {"evidence_id": row[0], "source_node_id": source}
            node = register_evidence(
                g,
                EvidenceInput(
                    source_node_id=source,
                    evidence_type="DERIVED",
                    description=args.description,
                    actor="FUTURE_AGENT",
                ),
            )
            return {"evidence_id": node["node_id"], "source_node_id": source}

    def history(self, args, context):
        store = InvestigationStore(self.root)
        run = store.get(args.record_id)
        if not run:
            raise KeyError("Investigation not found")
        permitted = set(context.get("participant_ids", []))
        findings = []
        for f in run.get("findings", []):
            if not f.get("participant_id") or f["participant_id"] not in permitted:
                continue
            current = False
            if f.get("evidence_id"):
                try:
                    current = self.evidence(ById(id=f["evidence_id"]), context)["status"] not in BAD_STATES
                except (ValueError, GraphError):
                    pass
            findings.append({**f, "reference_status": "CURRENT" if current else "STALE"})
        return {"investigation_id": args.record_id, "findings": findings}

    def persist(self, name, args, context):
        if not context.get("investigation_id"):
            raise ValueError("Investigation context required")
        store = InvestigationStore(self.root)
        rid = context["investigation_id"]
        run = store.get(rid)
        if not run:
            raise KeyError("Investigation not found")
        if name == "checkpoint_investigation":
            record = store.checkpoint(run)
        elif name == "submit_research_report":
            from ..analysis_service import checksum

            report = args.report.model_dump()
            if report["investigation_id"] != rid or report["checksum"] != checksum(
                {k: v for k, v in report.items() if k != "checksum"}
            ):
                raise ValueError("Report scope or checksum mismatch")
            recorded = run.get("findings", [])
            expected = [{k: v for k, v in f.items() if k in Finding.model_fields} for f in recorded]
            if report["findings"] != expected:
                raise ValueError("Report findings must match recorded scientific results")
            record = store.record(rid, "report", report, key=report["report_id"])
        elif name == "persist_decision_record":
            record = store.record(rid, "decision", args.model_dump() | {"actual_result": "PENDING"})
        else:
            record = store.record(rid, "note", {"text": args.text})
        return {"record_id": record["record_id"]}
