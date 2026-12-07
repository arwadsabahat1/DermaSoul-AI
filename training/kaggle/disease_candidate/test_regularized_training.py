"""Small configuration checks. GPU tensor/autograd execution is checked on Kaggle."""
import math
import random
import unittest

import train_regularized as experiment


class MixupPolicyTests(unittest.TestCase):
    def test_invalid_parameters_rejected_before_model_import(self):
        for arguments in [(2, 16, 2, .2, .5), (24, 0, 2, .2, .5), (24, 16, -1, .2, .5),
                          (24, 16, 2, 0, .5), (24, 16, 2, math.nan, .5), (24, 16, 2, .2, 2)]:
            with self.assertRaises(ValueError):
                experiment.validate_parameters(*arguments)

    def test_warmup_and_control_do_not_mix(self):
        generator = random.Random(42)
        self.assertTrue(all(experiment.mixup_decision(generator, .2, .5, True) is None for _ in range(100)))
        self.assertTrue(all(experiment.mixup_decision(generator, .2, 0, False) is None for _ in range(100)))

    def test_mixup_policy_is_reproducible_bounded_and_nontrivial(self):
        first, second = random.Random(42), random.Random(42)
        values = [experiment.mixup_decision(first, .2, .5, False) for _ in range(1000)]
        self.assertEqual(values, [experiment.mixup_decision(second, .2, .5, False) for _ in range(1000)])
        mixed = [value for value in values if value is not None]
        self.assertTrue(400 < len(mixed) < 600)
        self.assertTrue(all(0 <= value <= 1 for value in mixed))
        self.assertTrue(any(.1 < value < .9 for value in mixed))


if __name__ == "__main__":
    unittest.main()
