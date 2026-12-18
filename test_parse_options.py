"""Unit tests for the description building in order_parser.

parse_options is a pure function of the Keeta `groups` list, so it can be exercised without a
browser, a network call or auth.json. Run with: python -m unittest test_parse_options
"""

import sys
import types
import unittest

# order_parser imports the runtime stack (requests/fastapi/uvicorn/playwright) at module level and
# those live only in the Docker image, not on a dev machine. The functions under test touch none of
# them, so stub the modules out rather than making the test suite drag in the whole runtime.
for _name in ("requests", "uvicorn"):
    sys.modules.setdefault(_name, types.ModuleType(_name))

_fastapi = types.ModuleType("fastapi")
_fastapi.FastAPI = lambda *args, **kwargs: types.SimpleNamespace(
    on_event=lambda *a, **k: (lambda fn: fn),
    get=lambda *a, **k: (lambda fn: fn),
)
sys.modules.setdefault("fastapi", _fastapi)

_playwright = types.ModuleType("playwright")
_playwright_sync = types.ModuleType("playwright.sync_api")
_playwright_sync.sync_playwright = lambda: None
sys.modules.setdefault("playwright", _playwright)
sys.modules.setdefault("playwright.sync_api", _playwright_sync)

from order_parser import (  # noqa: E402
    MenuMatcher, addition_group, addition_name, is_additions_group, modifier_token, parse_options, removal_name,
)


def modifier_group(group_name, *modifiers):
    """A Keeta modifier group as it arrives in products[].groups."""
    return {
        "groupName": group_name,
        "shopProductGroupSkuList": [
            {"spuId": spu_id, "spuName": name, "count": count, "price": price}
            for spu_id, name, count, price in modifiers
        ],
    }


GARLIC_CRUST_GROUP = modifier_group("Garlic Crust", (85541299, "With Garlic Oil On The Crust", 1, 0))
THIN_DOUGH_GROUP = modifier_group("Dough Type", (85541300, "Thin", 1, 0))
MEDIUM_MODIFIERS_GROUP = modifier_group(
    "Modifiers For Medium Pizza",
    (85491655, "Cheddar", 1, 240),
    (85491656, "Darblu Cheese", 1, 240),
)


CHERRY_TOMATOES_WITHOUT_GROUP = modifier_group("Cherry Tomatoes", (85541400, "Without Cherry Tomatoes", 1, 0))
CHERRY_TOMATOES_WITH_GROUP = modifier_group("Cherry Tomatoes", (85541401, "With Cherry Tomatoes", 1, 0))


class RemovalNameTest(unittest.TestCase):
    def test_extracts_the_removed_ingredient(self):
        self.assertEqual(removal_name("Without Cherry Tomatoes"), "Cherry Tomatoes")

    def test_is_case_insensitive(self):
        self.assertEqual(removal_name("WITHOUT onion"), "onion")

    def test_ignores_options_that_are_not_removals(self):
        self.assertIsNone(removal_name("With Cherry Tomatoes"))
        self.assertIsNone(removal_name("With Garlic Oil On The Crust"))
        self.assertIsNone(removal_name(None))


class ModifierTokenTest(unittest.TestCase):
    def test_omits_the_count_when_the_customer_took_one(self):
        self.assertEqual(modifier_token("Cheddar", 1), "Cheddar")

    def test_keeps_the_count_when_the_customer_took_more_than_one(self):
        self.assertEqual(modifier_token("Cheddar", 2), "Cheddar x2")

    def test_omits_the_count_when_it_is_missing(self):
        self.assertEqual(modifier_token("Cheddar", None), "Cheddar")


class AdditionGroupTest(unittest.TestCase):
    def test_wraps_the_names_in_the_addition_grammar(self):
        self.assertEqual(addition_group(["Cheddar", "Darblu Cheese"]), "+(Cheddar, Darblu Cheese)")

    def test_returns_an_empty_string_when_there_are_no_modifiers(self):
        self.assertEqual(addition_group([]), "")


class ParseOptionsNonComboTest(unittest.TestCase):
    def test_builds_the_addition_group_from_the_modifiers(self):
        result = parse_options([MEDIUM_MODIFIERS_GROUP], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Cheddar, Darblu Cheese)")

    def test_sets_the_crust_and_dough_flags_without_echoing_them_into_the_description(self):
        result = parse_options(
            [GARLIC_CRUST_GROUP, THIN_DOUGH_GROUP, MEDIUM_MODIFIERS_GROUP], is_combo=False, size="M"
        )

        self.assertTrue(result["is_garlic_crust"])
        self.assertTrue(result["is_thin_dough"])
        self.assertEqual(result["description"], "+(Cheddar, Darblu Cheese)")

    def test_leaves_the_description_empty_when_no_modifier_was_chosen(self):
        result = parse_options([GARLIC_CRUST_GROUP], is_combo=False, size="M")

        self.assertEqual(result["description"], "")

    def test_collects_better_together_items_as_separate_order_items(self):
        group = modifier_group("Better Together", (85491700, "Garlic Sauce", 1, 500))

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(len(result["order_items"]), 1)
        self.assertEqual(result["order_items"][0]["name"], "Garlic Sauce")


class ParseOptionsRemovalTest(unittest.TestCase):
    def test_turns_a_without_option_into_a_removal_token(self):
        result = parse_options([CHERRY_TOMATOES_WITHOUT_GROUP], is_combo=False, size="M")

        self.assertEqual(result["description"], "-(Cherry Tomatoes)")

    def test_keeps_additions_before_removals(self):
        result = parse_options(
            [CHERRY_TOMATOES_WITHOUT_GROUP, MEDIUM_MODIFIERS_GROUP], is_combo=False, size="M"
        )

        self.assertEqual(result["description"], "+(Cheddar, Darblu Cheese) -(Cherry Tomatoes)")

    def test_a_with_option_is_spelled_out_as_an_addition(self):
        result = parse_options([CHERRY_TOMATOES_WITH_GROUP], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(With Cherry Tomatoes)")

    def test_a_with_option_joins_the_paid_modifiers_once(self):
        group = modifier_group(
            "Modifiers For Medium Pizza", (1, "Cheddar", 1, 240), (2, "With Cherry Tomatoes", 1, 0)
        )

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(With Cherry Tomatoes, Cheddar)")

    def test_the_garlic_crust_with_option_stays_on_its_flag(self):
        result = parse_options([GARLIC_CRUST_GROUP], is_combo=False, size="M")

        self.assertTrue(result["is_garlic_crust"])
        self.assertEqual(result["description"], "")

    def test_order_6063_tells_the_with_line_apart_from_the_without_line(self):
        with_line = parse_options([CHERRY_TOMATOES_WITH_GROUP], is_combo=False, size="L")
        without_line = parse_options([CHERRY_TOMATOES_WITHOUT_GROUP], is_combo=False, size="L")

        self.assertEqual(with_line["description"], "+(With Cherry Tomatoes)")
        self.assertEqual(without_line["description"], "-(Cherry Tomatoes)")

    def test_a_without_option_inside_a_modifiers_group_is_a_removal_not_an_addition(self):
        group = modifier_group(
            "Modifiers For Medium Pizza", (1, "Cheddar", 1, 240), (2, "Without Cherry Tomatoes", 1, 0)
        )

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Cheddar) -(Cherry Tomatoes)")

    def test_a_combo_pizza_child_gets_the_removal(self):
        groups = [
            modifier_group("Choose Your Pizza", (97384131, "Margherita", 1, 0)),
            CHERRY_TOMATOES_WITHOUT_GROUP,
        ]

        result = parse_options(groups, is_combo=True, size="M")

        pizza = next(item for item in result["combo_items"] if item["category"] == "Pizzas")
        self.assertEqual(pizza["description"], "-(Cherry Tomatoes)")

    def test_a_combo_pizza_child_gets_the_with_option(self):
        groups = [
            modifier_group("Choose Your Pizza", (97384131, "Margherita", 1, 0)),
            CHERRY_TOMATOES_WITH_GROUP,
        ]

        result = parse_options(groups, is_combo=True, size="M")

        pizza = next(item for item in result["combo_items"] if item["category"] == "Pizzas")
        self.assertEqual(pizza["description"], "+(With Cherry Tomatoes)")


class ParseOptionsComboTest(unittest.TestCase):
    def test_gives_each_pizza_child_the_addition_group(self):
        groups = [
            modifier_group("Choose Your Pizza", (97384131, "Pepperoni", 1, 0)),
            modifier_group("Choose Your Beverage", (97384132, "Pepsi", 1, 0)),
            MEDIUM_MODIFIERS_GROUP,
        ]

        result = parse_options(groups, is_combo=True, size="M")

        pizza = next(item for item in result["combo_items"] if item["category"] == "Pizzas")
        self.assertEqual(pizza["description"], "+(Cheddar, Darblu Cheese)")

    def test_does_not_echo_the_crust_choice_into_the_child_description(self):
        groups = [
            modifier_group("Choose Your Pizza", (97384131, "Pepperoni", 1, 0)),
            MEDIUM_MODIFIERS_GROUP,
            GARLIC_CRUST_GROUP,
        ]

        result = parse_options(groups, is_combo=True, size="M")

        pizza = next(item for item in result["combo_items"] if item["category"] == "Pizzas")
        self.assertEqual(pizza["description"], "+(Cheddar, Darblu Cheese)")


class MenuMatcherSaucesTest(unittest.TestCase):
    def test_knows_the_spicy_sauce(self):
        self.assertEqual(MenuMatcher.match_item("Spicy Sauce"), ("Spicy Sauce", "Sauces", None))

    def test_knows_the_marinara_sauce(self):
        self.assertEqual(MenuMatcher.match_item("Marinara Sauce"), ("Marinara Sauce", "Sauces", None))

    def test_still_files_an_unknown_item_under_other(self):
        self.assertEqual(MenuMatcher.match_item("Mystery Dip"), ("Mystery Dip", "Other", None))


class DrizzleModifierTest(unittest.TestCase):
    def test_a_spicy_drizzle_reaches_the_ticket_as_an_addition(self):
        group = modifier_group("Modifiers For Medium Pizza", (85491800, "Spicy", 1, 290))

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Spicy)")

    def test_a_spicy_drizzle_sits_next_to_a_paid_extra(self):
        group = modifier_group(
            "Modifiers For Medium Pizza",
            (85491655, "Cheddar", 1, 240),
            (85491800, "Spicy", 1, 290),
        )

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Cheddar, Spicy)")


class DrizzleGroupTest(unittest.TestCase):
    def test_recognises_modifier_and_drizzle_groups_only(self):
        self.assertTrue(is_additions_group("Modifiers For Medium Pizza"))
        self.assertTrue(is_additions_group("Drizzles"))
        self.assertTrue(is_additions_group(" Choose Your Drizzle "))
        self.assertFalse(is_additions_group("Garlic Crust"))
        self.assertFalse(is_additions_group(None))

    def test_a_drizzles_group_reaches_the_ticket_as_an_addition(self):
        group = modifier_group("Drizzles", (85491801, "Spicy", 1, 290))

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Spicy)")

    def test_drizzles_and_modifiers_are_listed_together_modifiers_first(self):
        groups = [
            modifier_group("Modifiers For Medium Pizza", (85491655, "Cheddar", 1, 240)),
            modifier_group("Drizzles", (85491801, "Spicy", 1, 290)),
        ]

        result = parse_options(groups, is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Cheddar, Spicy)")

    def test_a_drizzle_is_counted_once_when_the_customer_took_two(self):
        group = modifier_group("Drizzles", (85491801, "Spicy", 2, 580))

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Spicy x2)")

    def test_a_combo_pizza_child_gets_the_drizzle(self):
        groups = [
            modifier_group("Choose Your Pizza", (85491900, "Pepperoni", 1, 0)),
            modifier_group("Drizzles", (85491801, "Spicy", 1, 290)),
        ]

        result = parse_options(groups, is_combo=True, size="M")

        pizza = next(item for item in result["combo_items"] if item["category"] == "Pizzas")
        self.assertEqual(pizza["description"], "+(Spicy)")


class DrizzleNameMappingTest(unittest.TestCase):
    KEETA_DRIZZLES = (
        ("Hot Honey Sauce", "Hot Honey"),
        ("Spicy Sauce", "Spicy"),
        ("Marinara Sauce", "Marinara"),
        ("Ranch Sauce", "Ranch"),
        ("Honey Mustard Sauce", "Honey Mustard"),
        ("BBQ Sauce", "BBQ"),
    )

    def test_maps_every_keeta_drizzle_to_our_drizzle_name(self):
        for keeta_name, our_name in self.KEETA_DRIZZLES:
            with self.subTest(keeta_name):
                self.assertEqual(addition_name("Drizzles", keeta_name), our_name)

    def test_is_case_and_space_insensitive(self):
        self.assertEqual(addition_name("Drizzles", "  spicy sauce "), "Spicy")

    def test_passes_an_unlisted_drizzle_through_unchanged(self):
        self.assertEqual(addition_name("Drizzles", "Garlic Sauce"), "Garlic Sauce")

    def test_does_not_rename_options_outside_a_drizzle_group(self):
        self.assertEqual(addition_name("Modifiers For Medium Pizza", "Ranch Sauce"), "Ranch Sauce")

    def test_the_ticket_carries_our_drizzle_names(self):
        group = modifier_group(
            "Drizzles",
            (1, "Hot Honey Sauce", 1, 290),
            (2, "Spicy Sauce", 2, 580),
            (3, "Garlic Sauce", 1, 290),
        )

        result = parse_options([group], is_combo=False, size="M")

        self.assertEqual(result["description"], "+(Hot Honey, Spicy x2, Garlic Sauce)")

    def test_a_combo_pizza_child_gets_our_drizzle_names(self):
        groups = [
            modifier_group("Choose Your Pizza", (85491900, "Pepperoni", 1, 0)),
            modifier_group("Drizzles", (2, "Ranch Sauce", 1, 290)),
        ]

        result = parse_options(groups, is_combo=True, size="M")

        pizza = next(item for item in result["combo_items"] if item["category"] == "Pizzas")
        self.assertEqual(pizza["description"], "+(Ranch)")


if __name__ == "__main__":
    unittest.main()
