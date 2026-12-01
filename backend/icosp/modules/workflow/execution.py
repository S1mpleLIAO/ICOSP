"""Shared, bounded evaluator for draft tests and immutable published workflows."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from time import monotonic

from icosp.core.errors import ApiError
from icosp.modules.agents.knowledge import search as kb_search, service as kb_service
from icosp.modules.agents.knowledge.schemas import Retrieve
from icosp.modules.assets import model_registry
from .graph import bounded, encoded, render


_chain = ContextVar("workflow_call_budget", default=None)


@contextmanager
def execution_scope(seconds=120):
    """An Agent turn or workflow run shares its deadline and node limit with all invoked tools."""
    if _chain.get() is not None:
        yield
        return
    token = _chain.set({"remaining": 128, "deadline": monotonic() + seconds})
    try:
        yield
    finally:
        _chain.reset(token)


def limited(value):
    try:
        return bounded(value, 64000)
    except ValueError:
        raise ApiError(413, "WORKFLOW_SIZE", "节点内容超过 64 KB 或含无效字符") from None


def display(value):
    return value if isinstance(value, str) else encoded(value)


def execute_node(conn, owner, node, c, inputs, invoke_tool):
    if node.type == "input":
        key = c["key"]
        value = inputs.get(key, c.get("default"))
        if c.get("required", True) and (value is None or (isinstance(value, str) and not value.strip())):
            raise ApiError(400, "WORKFLOW_INPUT_REQUIRED", "缺少必填输入 " + key)
        return value
    if node.type == "template":
        return display(c["template"])
    if node.type == "output":
        return c["value"]
    if node.type == "condition":
        left, right, op = c["left"], c.get("right"), c["operator"]
        if op == "truthy":
            return bool(left)
        if op == "equals":
            return type(left) is type(right) and left == right
        if isinstance(left, str) and isinstance(right, str):
            return right in left
        if isinstance(left, list):
            return right in left
        if isinstance(left, dict) and isinstance(right, str):
            return right in left
        raise ApiError(400, "WORKFLOW_CONDITION", "包含判断需要文本、数组或对象以及相应的查找值")
    if node.type == "tool":
        return invoke_tool(conn, owner, c["tool_id"], c.get("arguments", {}), [])
    if node.type == "knowledge":
        query = display(c["query"]).strip()
        if not 1 <= len(query) <= 2000:
            raise ApiError(400, "WORKFLOW_QUERY", "知识检索问题须为 1 至 2000 个字符")
        kb = kb_service.owned(conn, owner, c["base_id"])
        return kb_search.retrieve(conn, kb, Retrieve(query=query))
    model = model_registry.get_model(owner, c["model_id"], conn=conn)
    if model["kind"] != "llm":
        raise ApiError(400, "MODEL_KIND_INVALID", "请选择语言模型")
    prompt = display(c["prompt"]).strip()
    if not prompt:
        raise ApiError(400, "WORKFLOW_PROMPT", "模型提示词不能为空")
    result = model_registry.post(model, "/chat/completions", {"model": model["provider_model"], "stream": False,
                                "messages": [{"role": "user", "content": prompt}]})
    try:
        choice = result["choices"][0]
        answer = choice["message"]["content"]
        if not isinstance(answer, str) or not answer.strip() or choice.get("finish_reason") == "length":
            raise model_registry.invalid_response()
    except (KeyError, IndexError, TypeError):
        raise model_registry.invalid_response() from None
    return answer


def evaluate(nodes, incoming, steps, inputs, invoke, progress=None):
    values = {}
    outputs = {}
    used = 0
    budget = _chain.get()
    for step in steps:
        key = step["node_id"]
        node = nodes[key]
        parents = incoming[key]
        if parents and not any(e.source in values and (e.branch is None or values[e.source] is (e.branch == "true"))
                               for e in parents):
            step["status"] = "skipped"
            if progress:
                progress()
            continue
        started = monotonic()
        step.update(status="running", started_at=datetime.now(UTC).isoformat())
        try:
            if monotonic() >= budget["deadline"]:
                raise ApiError(504, "WORKFLOW_TIMEOUT", "工作流执行超时")
            if budget["remaining"] <= 0:
                raise ApiError(422, "WORKFLOW_CHAIN_LIMIT", "本次调用链已达到 128 个执行节点的上限")
            budget["remaining"] -= 1
            c = node.config if node.type == "input" else limited(render(node.config, values))
            step["input"] = {c["key"]: inputs.get(c["key"], c.get("default"))} if node.type == "input" else c
            if progress:
                progress()
            result = limited(invoke(node, c))
            used += len(encoded(step["input"]).encode()) + len(encoded(result).encode())
            if used > 1_500_000:
                raise ApiError(413, "WORKFLOW_TRACE_SIZE", "单次运行记录过长，请拆分工作流")
            if monotonic() >= budget["deadline"]:
                raise ApiError(504, "WORKFLOW_TIMEOUT", "工作流执行超时")
            values[key] = result
            if node.type == "output":
                outputs[key] = result
            step.update(status="succeeded", output=result)
        except ApiError as exc:
            step.update(status="failed", error=exc.message)
            raise
        except Exception:
            step.update(status="failed", error="节点执行失败，请检查配置。")
            raise
        finally:
            step["finished_at"] = datetime.now(UTC).isoformat()
            step["duration_ms"] = round((monotonic() - started) * 1000)
        if progress:
            progress()
    return next(iter(outputs.values())) if len(outputs) == 1 else outputs
