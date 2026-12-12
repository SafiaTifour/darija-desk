"""Product catalogue search."""

from __future__ import annotations

from pydantic import Field

from darijadesk.domain.models import Category, Session
from darijadesk.domain.ports import ProductRepository
from darijadesk.security.redact import clean_text
from darijadesk.tools.base import Tool, ToolInput


class SearchProductsInput(ToolInput):
    """Arguments of search_products."""

    query: str = Field(min_length=2, max_length=100)
    category: Category | None = None
    max_price_dzd: int | None = Field(default=None, ge=0, le=1_000_000)


def build_search_products_tool(products: ProductRepository) -> Tool[SearchProductsInput]:
    """Return the catalogue search tool bound to a product repository."""

    def run(session: Session, arguments: SearchProductsInput) -> dict[str, object]:
        found = products.search(
            arguments.query,
            category=arguments.category.value if arguments.category else None,
            max_price_dzd=arguments.max_price_dzd,
            limit=5,
        )
        items = [
            {
                "id": product.id,
                "name_fr": clean_text(product.name_fr),
                "name_ar": clean_text(product.name_ar),
                "price_dzd": product.price_dzd,
                "in_stock": product.stock > 0,
                "description": clean_text(product.description),
            }
            for product in found[:5]
        ]
        return {"items": items, "count": len(items)}

    return Tool(
        name="search_products",
        description=(
            "Search the shop catalogue by text, optional category and optional maximum price. "
            "Returns at most five products with price and stock availability."
        ),
        input_model=SearchProductsInput,
        handler=run,
    )
