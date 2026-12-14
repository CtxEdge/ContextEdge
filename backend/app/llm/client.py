"""Swappable LLM client (EdgeProxy hosted runtime). Provider is chosen by LLM_PROVIDER:

- fake:      deterministic text, no network (tests, offline demos)
- anthropic: Claude API with ANTHROPIC_API_KEY (prototype only: inference runs outside India)
- bedrock:   Claude on Amazon Bedrock in AWS_REGION (ap-south-1 Mumbai) using AWS credentials

Only role-scoped context assembled by the core is sent; gates never run in the model.
"""

import json
import time

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import LlmTrace


class LlmRefused(Exception):
    pass


class FakeLlm:
    provider = "fake"
    model = "fake"

    def complete(self, system: str, prompt: str, *, schema: dict | None = None, effort: str = "low") -> tuple[str, dict]:
        if schema:
            props = schema.get("properties", {})
            out = {k: (["(fake) point"] if v.get("type") == "array" else "(fake)") for k, v in props.items()}
            return json.dumps(out), {"stop_reason": "end_turn", "input_tokens": 0, "output_tokens": 0}
        return "(fake) " + prompt[:120], {"stop_reason": "end_turn", "input_tokens": 0, "output_tokens": 0}


class ClaudeLlm:
    def __init__(self, provider: str) -> None:
        import anthropic

        s = get_settings()
        self.provider = provider
        if provider == "bedrock":
            self.client = anthropic.AnthropicBedrockMantle(aws_region=s.aws_region)
            self.model = s.llm_model if s.llm_model.startswith("anthropic.") else f"anthropic.{s.llm_model}"
        else:
            self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
            self.model = s.llm_model

    def complete(self, system: str, prompt: str, *, schema: dict | None = None, effort: str = "low") -> tuple[str, dict]:
        kwargs = dict(
            model=self.model, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": prompt}],
            thinking={"type": "adaptive"},
            output_config={"effort": effort, **({"format": {"type": "json_schema", "schema": schema}} if schema else {})},
        )
        if self.provider == "anthropic":
            # Server-side refusal fallback: routes a declined request to a fallback model in the same call.
            resp = self.client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        else:
            resp = self.client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise LlmRefused(getattr(resp.stop_details, "category", None) if resp.stop_details else None)
        text = "".join(b.text for b in resp.content if b.type == "text")
        return text, {"stop_reason": resp.stop_reason, "input_tokens": resp.usage.input_tokens,
                      "output_tokens": resp.usage.output_tokens}


_llm = None


def get_llm():
    global _llm
    if _llm is None:
        p = get_settings().llm_provider
        _llm = ClaudeLlm(p) if p in ("anthropic", "bedrock") else FakeLlm()
    return _llm


def run(db: Session, *, customer_id, task: str, system: str, prompt: str, schema: dict | None = None,
        effort: str = "low") -> str:
    llm = get_llm()
    t0 = time.monotonic()
    text, meta = llm.complete(system, prompt, schema=schema, effort=effort)
    db.add(LlmTrace(customer_id=customer_id, task=task, provider=llm.provider, model=llm.model,
                    input_tokens=meta["input_tokens"], output_tokens=meta["output_tokens"],
                    latency_ms=int((time.monotonic() - t0) * 1000), stop_reason=meta["stop_reason"],
                    response={"text": text[:4000]}))
    return text
