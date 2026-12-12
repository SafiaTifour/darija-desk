"""Product catalogue search."""

from __future__ import annotations

from pydantic import Field, field_validator

from darijadesk.domain.models import Category, Session
from darijadesk.domain.ports import ProductRepository
from darijadesk.domain.text import normalize_text
from darijadesk.security.redact import clean_text
from darijadesk.tools.base import Tool, ToolInput

CATEGORY_ALIASES = {
    "accessoire": "accessories",
    "accessoires": "accessories",
    "accessory": "accessories",
    "اكسسوارات": "accessories",
    "telephone": "phones",
    "telephones": "phones",
    "portable": "phones",
    "vetement": "clothing",
    "vetements": "clothing",
    "habit": "clothing",
    "habits": "clothing",
    "maison": "home",
}


class SearchProductsInput(ToolInput):
    """Arguments of search_products."""

    query: str = Field(min_length=2, max_length=100)
    category: Category | None = None
    max_price_dzd: int | None = Field(default=None, ge=0, le=1_000_000)

    @field_validator("category", mode="before")
    @classmethod
    def _accept_category_aliases(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        return CATEGORY_ALIASES.get(normalize_text(value), value)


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
