"""Product and FAQ full-text search."""

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import SqlFaqRepository, SqlProductRepository


@pytest.mark.integration
def test_search_finds_french_name_with_accents(seeded: Database) -> None:
    products = SqlProductRepository(seeded)
    results = products.search("Téléphone Saphir")
    assert any(product.id == "P001" for product in results)


@pytest.mark.integration
def test_search_finds_arabic_name(seeded: Database) -> None:
    results = SqlProductRepository(seeded).search("هاتف سفير")
    assert any(product.id == "P001" for product in results)


@pytest.mark.integration
def test_darija_synonym_maps_to_category(seeded: Database) -> None:
    results = SqlProductRepository(seeded).search("telefoun")
    assert results
    assert all(product.category == "phones" for product in results)


@pytest.mark.integration
def test_category_and_price_filters(seeded: Database) -> None:
    products = SqlProductRepository(seeded)
    home = products.search("lampe", category="home")
    assert home and all(product.category == "home" for product in home)
    cheap = products.search("usb", max_price_dzd=2000)
    assert cheap and all(product.price_dzd <= 2000 for product in cheap)
    assert any(product.id == "P013" for product in cheap)
    assert products.search("telephone", category="home") == []


@pytest.mark.integration
def test_french_category_word_maps_to_its_category(seeded: Database) -> None:
    results = SqlProductRepository(seeded).search("accessoires")
    assert any(product.category == "accessories" for product in results)


@pytest.mark.integration
def test_search_is_limited_to_five(seeded: Database) -> None:
    results = SqlProductRepository(seeded).search("telephone")
    assert 0 < len(results) <= 5


@pytest.mark.integration
def test_fts_operators_in_user_text_do_not_crash(seeded: Database) -> None:
    products = SqlProductRepository(seeded)
    assert isinstance(products.search('NEAR( OR " * -'), list)
    assert isinstance(products.search("' OR '1'='1"), list)
    assert isinstance(products.search("* NEAR("), list)


@pytest.mark.integration
def test_faq_search(seeded: Database) -> None:
    faq = SqlFaqRepository(seeded)
    returns = faq.search("retour")
    assert any(entry.id == "faq-returns" for entry in returns)
    hours = faq.search("horaires ouverture")
    assert any(entry.id == "shop:hours" for entry in hours)
    assert len(faq.search("retour", limit=2)) <= 2
