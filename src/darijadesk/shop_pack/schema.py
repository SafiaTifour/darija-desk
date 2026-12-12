"""Pydantic schema of a shop pack (section 4.1 limits)."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CONTROL = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u2060\ufeff]")
POLICY_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2060\ufeff]")
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9:_-]{0,39}$")
CATEGORY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,29}$")

Name = Annotated[str, Field(min_length=1, max_length=1000)]
ShortText = Annotated[str, Field(min_length=1, max_length=40)]


class PackModel(BaseModel):
    """Closed pack model that rejects control characters in every text field."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    @field_validator("*")
    @classmethod
    def reject_control(cls, value: object) -> object:
        """Reject control and zero-width characters in scalar text fields."""
        if isinstance(value, str) and CONTROL.search(value):
            raise ValueError("control or zero-width characters are not allowed")
        return value


class DefaultDelivery(PackModel):
    """Fallback delivery for wilayas absent from the table."""

    zone: Literal["A", "B", "C"] = "C"
    fee_dzd: int = Field(default=1200, ge=0, le=100_000)
    eta_days: int = Field(default=6, ge=0, le=60)


class ShopYaml(PackModel):
    """shop.yaml: identity and tone of the shop."""

    name: str = Field(min_length=1, max_length=80)
    hours: str = Field(min_length=1, max_length=200)
    contact: str = Field(min_length=1, max_length=200)
    tone_notes: str = Field(min_length=1, max_length=300)
    wilayas_served: list[ShortText] = Field(min_length=1, max_length=100)
    categories: list[str] = Field(min_length=1, max_length=10)
    default_delivery: DefaultDelivery = DefaultDelivery()

    @field_validator("categories")
    @classmethod
    def valid_categories(cls, value: list[str]) -> list[str]:
        """Allow only lowercase category slugs, unique within the pack."""
        if len(set(value)) != len(value):
            raise ValueError("categories must be unique")
        for category in value:
            if not CATEGORY_PATTERN.fullmatch(category):
                raise ValueError(f"invalid category: {category!r}")
        return value


class FaqItem(PackModel):
    """One FAQ entry from faq.yaml."""

    id: str = Field(min_length=1, max_length=40)
    question: str = Field(min_length=1, max_length=1000)
    answer: str = Field(min_length=1, max_length=1000)
    tags: list[ShortText] = Field(default_factory=list, max_length=10)

    @field_validator("id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        """Keep ids predictable and reserve the shop: prefix."""
        if not ID_PATTERN.fullmatch(value) or value.startswith("shop:"):
            raise ValueError("invalid or reserved id")
        return value


class ProductRow(PackModel):
    """One row of products.csv."""

    id: str = Field(min_length=1, max_length=40)
    name_fr: Name
    name_ar: Name
    category: str
    price_dzd: int = Field(ge=0, le=1_000_000)
    stock: int = Field(ge=0, le=1_000_000)
    description: str = Field(default="", max_length=600)


class DeliveryRow(PackModel):
    """One row of deliveries.csv."""

    wilaya: str = Field(min_length=1, max_length=40)
    zone: Literal["A", "B", "C"]
    fee_dzd: int = Field(ge=0, le=100_000)
    eta_days: int = Field(ge=0, le=60)
