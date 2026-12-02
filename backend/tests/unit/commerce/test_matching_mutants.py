"""US-24, DECIDED 2: the edges of the exact-model rule that the main matching tests leave open (S6-6, mutation testing).

A store search names the product without a made-up brand; a name that is only a brand names nothing; an accessory or
another edition is refused by where its word stands; the fullest stated variant wins. Every product here is made up.
"""

from __future__ import annotations

from app.commerce.matching import _find, accepts, query_for, store_search_url, variant_for
from app.contracts import Product, Variant

IPHONE = Product(id="prd_apple_iphone_15", name="iPhone 15", brand="Apple")
NOVA_14 = Product(id="prd_nova_14", name="Nova 14", brand="Nova")
NOVA_BUDS = Product(id="prd_nova_buds_2", name="Nova Buds 2", brand="Nova")


def test_a_product_with_no_brand_is_searched_by_its_name_alone() -> None:
    plain = Product(id="prd_nova_book_14", name="Nova  Book 14", brand=None)
    assert query_for(plain) == "Nova Book 14"
    assert store_search_url(plain) == "https://www.google.com/search?tbm=shop&q=Nova+Book+14"


def test_a_name_that_is_only_its_brand_names_no_product() -> None:
    only_brand = Product(id="prd_zentro", name="Zentro", brand="Zentro")
    assert not accepts(only_brand, "Zentro Wireless Earbuds")


def test_a_listing_for_something_named_for_the_model_is_refused() -> None:
    assert not accepts(IPHONE, "Stand for Apple iPhone 15")  # no accessory word: only "for" gives it away


def test_a_product_with_no_brand_and_only_a_code_is_never_matched() -> None:
    code_only = Product(id="prd_x1504va", name="X1504VA", brand=None)
    assert not accepts(code_only, "ASUS Vivobook X1504VA")  # no brand and no model words to find in the title


def test_a_phrase_is_found_where_it_starts_or_never() -> None:
    assert _find(["asus", "vivobook", "15"], ["vivobook", "15"]) == 1
    assert _find(["asus", "vivobook", "15"], ["zenbook"]) == -1
    assert _find(["asus", "vivobook"], []) == -1  # an empty phrase is never found


def test_an_accessory_word_that_comes_with_the_product_is_part_of_it() -> None:
    assert accepts(NOVA_BUDS, "Charging Case Nova Buds 2 Earbuds")  # "charging case": the buds' own case


def test_an_edition_word_right_after_the_model_number_is_another_product() -> None:
    assert not accepts(NOVA_14, "Nova 14 Pro")
    assert not accepts(NOVA_14, "14 Pro Nova 14")  # "Pro" right after the model's number, even at the title's start


def test_an_edition_word_that_starts_the_title_follows_nothing_of_the_model() -> None:
    assert accepts(IPHONE, "Pro Audio Pick: Apple iPhone 15")


def test_the_fullest_variant_the_title_states_wins() -> None:
    nova = Product(
        id="prd_nova_book_14",
        name="Nova Book 14",
        brand="Nova",
        variants=[
            Variant(id="var_nova_16", label="16 GB RAM", attributes={"ram": "16GB"}),
            Variant(id="var_nova_16_512", label="16 GB RAM / 512 GB", attributes={"ram": "16GB", "storage": "512GB"}),
        ],
    )
    chosen = variant_for(nova, "Nova Book 14 16GB RAM 512GB SSD")
    assert chosen is not None
    assert chosen.id == "var_nova_16_512"
