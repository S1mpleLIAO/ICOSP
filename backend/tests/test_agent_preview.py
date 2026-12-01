"""Tool-choice and failure contracts between Agent preview and a compatible provider."""
import json

import pytest

from icosp.core.errors import ApiError
from icosp.modules.agents import preview, tools


def call(name, args, ident="call_1"):
    return {"type": "function", "id": ident, "function": {"name": name, "arguments": json.dumps(args)}}


def run_dialogue(monkeypatch, replies, enabled=(), invoke=None):
    messages = [{"role": "user", "content": "预览"}]
    bodies = []

    def post(model, path, body):
        assert path == "/chat/completions"
        bodies.append(json.loads(json.dumps(body)))
        reply = next(replies)
        if isinstance(reply, ApiError):
            raise reply
        return {"choices": [{"message": reply}]}

    def unexpected(name, args):
        pytest.fail(f"unexpected tool execution: {name}")

    monkeypatch.setattr(preview.model_registry, "post", post)
    result = preview.run({"provider_model": "fixture"}, messages, tools.descriptors(enabled, []), invoke or unexpected)
    return result, bodies


def test_unbound_or_plain_answer(monkeypatch):
    result, bodies = run_dialogue(monkeypatch, iter([{"content": "你好"}]))
    assert result == {"answer": "你好", "trace": []}
    assert "tools" not in bodies[0]
    replies = iter([{"tool_calls": [call("get_my_job", {"job_id": "private"})]}, {"content": "没有配置作业查询工具"}])
    result, bodies = run_dialogue(monkeypatch, replies, ["current_time"])
    assert not result["trace"][0]["ok"]
    assert result["trace"][0]["result"]["code"] == "TOOL_NOT_BOUND"
    assert bodies[1]["messages"][-1]["role"] == "tool"


def test_two_calls_then_provider_fails_preserves_evidence(monkeypatch):
    replies = iter([{"tool_calls": [call("current_time", {}), call("current_time", {}, "call_2")]},
                    ApiError(503, "MODEL_UNREACHABLE", "模型连接失败")])
    result, bodies = run_dialogue(monkeypatch, replies, ["current_time"], lambda name, args: {"timezone": "Asia/Shanghai"})
    assert result["answer"] == "" and result["error"] == "模型连接失败"
    assert all(entry["ok"] for entry in result["trace"]) and len(result["trace"]) == 2
    assert [m["tool_call_id"] for m in bodies[1]["messages"][-2:]] == ["call_1", "call_2"]


def test_call_limit_and_invalid_arguments(monkeypatch):
    invalid = call("current_time", {})
    invalid["function"]["arguments"] = "malformed"
    result, _ = run_dialogue(monkeypatch, iter([{"tool_calls": [invalid]}] * 9), ["current_time"])
    assert len(result["trace"]) == preview.MAX_CALLS
    assert all(row["result"]["code"] == "INVALID_TOOL_ARGUMENTS" for row in result["trace"])
    assert result["error"]
