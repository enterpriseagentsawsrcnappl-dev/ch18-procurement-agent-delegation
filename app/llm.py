"""Buyer reasoning adapter. The buyer's decisions are rule-based; the model only writes the recommendation text.

OfflineModel is deterministic and is used for tests and the local demo.
BedrockModel writes the recommendation sentence with a Bedrock model when PROCURE_MODEL_PROVIDER=bedrock.
It needs AWS credentials and is not used in tests. Ranking is never delegated to the model.
"""

from __future__ import annotations

from typing import Any, Protocol

from app.config import Settings


class BuyerModel(Protocol):
    name: str

    def explain(self, item: str, chosen: dict[str, Any], alternatives: int) -> str: ...


class OfflineModel:
    name = "offline-template-v1"

    def explain(self, item: str, chosen: dict[str, Any], alternatives: int) -> str:
        return (f"Recommend {chosen['supplier_id']} for {item}: total {chosen['total']:.2f}, "
                f"lead time {chosen['lead_days']} days, terms {chosen['terms']}. "
                f"{alternatives} other quote(s) were compared.")


class BedrockModel:
    """Writes the explanation with a Bedrock model. Needs AWS credentials; not used in tests."""

    name = "bedrock"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("bedrock-runtime", region_name=settings.aws_region)
        self._model_id = settings.bedrock_model_id

    def explain(self, item: str, chosen: dict[str, Any], alternatives: int) -> str:
        resp = self._client.converse(
            modelId=self._model_id,
            messages=[{"role": "user", "content": [{"text":
                f"In one sentence, explain why this supplier quote is recommended for {item}: {chosen}. "
                f"{alternatives} other quotes were compared."}]}],
            inferenceConfig={"maxTokens": 120, "temperature": 0},
        )
        return resp["output"]["message"]["content"][0]["text"].strip()


def build_model(settings: Settings) -> BuyerModel:
    if settings.model_provider == "bedrock":
        return BedrockModel(settings)
    return OfflineModel()
