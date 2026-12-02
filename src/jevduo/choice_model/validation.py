"""Validate finite-choice probabilities without GUI dependencies."""

import math


def valid_probability(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


def validate_choice(answer, options):
    if isinstance(answer, dict):
        probabilities = answer.get("probabilities")
        if (
            isinstance(probabilities, dict)
            and answer.get("choice") in options
            and answer.get("choice") in probabilities
            and all(key in options for key in probabilities)
            and all(valid_probability(n) for n in [*probabilities.values(), answer.get("confidence")])
            and abs(sum(probabilities.values()) - 1) < 0.02
        ):
            return answer
    raise ValueError("the model's answer did not name an offered option; nothing ran")
