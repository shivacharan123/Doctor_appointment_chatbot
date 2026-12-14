import unittest

from backend import engine


class QuestionnaireTests(unittest.TestCase):
    def test_follow_up_order_matches_area_selection(self):
        answers = {"age": ["adult"], "area": ["head", "general"]}
        self.assertEqual(engine.next_step_id({}), "age")
        self.assertEqual(engine.next_step_id(answers), "sym:head")
        self.assertEqual(engine.sequence(answers)[2:4], ["sym:head", "sym:general"])
        completed = dict.fromkeys(engine.sequence(answers), [])
        completed.update(answers)
        self.assertIsNone(engine.next_step_id(completed))

    def test_every_area_has_a_follow_up(self):
        bank = engine.load_bank()
        for option in bank["area"]["options"]:
            for age in ("adult", "child"):
                with self.subTest(area=option["id"], age=age):
                    step = engine.get_step(bank, "sym:" + option["id"], {"age": [age]})
                    self.assertTrue(step["options"])

    def test_exclusive_choices_cannot_be_combined(self):
        step = {"options": [{"id": "a"}, {"id": "none", "exclusive": True}]}
        self.assertIsNotNone(engine.validate(step, []))
        self.assertIsNotNone(engine.validate(step, ["none", "a"]))
        self.assertIsNone(engine.validate(step, ["none"]))

    def test_selected_options_do_not_reappear(self):
        bank = engine.load_bank()
        taken = bank["associated"]["options"][0]["id"]
        step = engine.get_step(bank, "associated", {"sym:general": [taken]})
        self.assertNotIn(taken, [option["id"] for option in step["options"]])
