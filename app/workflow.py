"""Bounded local retry. Preserve all alternatives and require manual approval."""

import time
from langgraph.graph import StateGraph, START, END
from . import layout, ocr, llm
from .extract import extract


def analyze(content, name, mode, retry=True):
    start = time.perf_counter()

    def read(state):
        attempt = len(state["history"])
        try:
            page = ocr.extract_text(content, name, [6, 4, 11][attempt])
        except Exception as exc:
            if attempt:
                return {**state, "stop": True}
            raise ValueError("Unreadable document") from exc
        try:
            result = extract(page.text, mode if attempt == 0 else "rules")
        except (llm.LLMError, ValueError):
            if mode != "hybrid":
                raise
            result = extract(page.text, "rules")
            result.method = "rules (local fallback)"
        rows, boxes = layout.items(page.lines)
        return {**state, "candidate": (page, result, rows, boxes)}

    def validate(state):
        if state.get("stop"):
            return state
        page, res, rows, boxes = state["candidate"]
        f = res.fields
        res.issues.extend(layout.check(rows, f.subtotal, f.tax))
        rank = (
            sum(x.level == "error" for x in res.issues),
            not bool(rows),
            len(res.issues),
            sum(v is None for v in f.model_dump().values()),
        )
        entry = dict(method=res.method, rank=rank, fields=f.model_dump(), items=rows)
        if not state["history"] or rank < state["rank"]:
            state.update(best=state["candidate"], rank=rank)
        state["history"].append(entry)
        return state

    def route(s):
        if s.get("stop"):
            return END
        page, res, rows, _ = s["best"]
        return (
            "retry"
            if retry
            and page.source != "text-layer"
            and len(s["history"]) < 3
            and (s["rank"][0] or not rows)
            else END
        )

    graph = StateGraph(dict)
    graph.add_node("extract", read)
    graph.add_node("validate", validate)
    graph.add_node("retry", lambda s: s)
    graph.add_edge(START, "extract")
    graph.add_edge("extract", "validate")
    graph.add_conditional_edges("validate", route)
    graph.add_edge("retry", "extract")
    state = graph.compile().invoke({"history": []})
    page, result, rows, boxes = state["best"]
    result.seconds = round(time.perf_counter() - start, 3)
    return (
        page,
        result,
        dict(
            items=rows,
            original_items=rows,
            regions=boxes,
            pages=page.pages,
            evidence=layout.evidence(result, page.lines),
            attempts=state["history"],
            revisions=[],
        ),
    )
