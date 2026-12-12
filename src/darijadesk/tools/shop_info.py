"""Shop details and FAQ answers from the active pack."""

from __future__ import annotations

from pydantic import Field

from darijadesk.domain.models import Session
from darijadesk.domain.ports import FaqRepository
from darijadesk.security.redact import clean_text
from darijadesk.tools.base import Tool, ToolInput


class ShopInfoInput(ToolInput):
    """Arguments of get_shop_info."""

    query: str = Field(min_length=2, max_length=100)


def build_shop_info_tool(faq: FaqRepository) -> Tool[ShopInfoInput]:
    """Return the FAQ reader bound to the active pack."""

    def run(session: Session, arguments: ShopInfoInput) -> dict[str, object]:
        entries = faq.search(arguments.query, limit=3)
        items = [
            {
                "id": entry.id,
                "question": clean_text(entry.question),
                "answer": clean_text(entry.answer),
            }
            for entry in entries[:3]
        ]
        return {"items": items, "found": bool(items)}

    return Tool(
        name="get_shop_info",
        description=(
            "Answer shop questions (hours, contact, delivery areas, FAQ) from the active pack. "
            "Returns at most three entries. An empty result means the shop does not document it."
        ),
        input_model=ShopInfoInput,
        handler=run,
    )
