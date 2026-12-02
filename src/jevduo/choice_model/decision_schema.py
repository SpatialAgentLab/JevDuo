"""Shared strict JSON validation for text decision backends."""

import json

from .validation import valid_probability, validate_choice


def validate_questions(request: dict) -> dict:
    questions = request.get("questions")
    if not isinstance(questions, dict) or not questions:
        raise ValueError("Jev request has no questions")
    for name, question in questions.items():
        if not isinstance(name, str) or not isinstance(question, dict):
            raise ValueError("Invalid Jev question")
        if question.get("type") == "choice":
            criteria = question.get("criteria")
            if (
                not isinstance(criteria, dict)
                or not criteria
                or not all(isinstance(k, str) for k in criteria)
            ):
                raise ValueError("Jev choice requires finite named criteria")
        elif question.get("type") != "noul":
            raise ValueError("Unsupported Jev question type")
    return questions


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate decision JSON key")
        value[key] = item
    return value


def _invalid_constant(_):
    raise ValueError("Nonfinite decision JSON value")


def parse_decision_json(text: str, questions: dict) -> dict:
    result = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    if not isinstance(result, dict) or set(result) != {"answers"}:
        raise ValueError("Chat decision must contain only answers")
    answers = result["answers"]
    if not isinstance(answers, dict) or set(answers) != set(questions):
        raise ValueError("Chat decision question IDs do not match the request")
    for name, question in questions.items():
        answer = answers[name]
        if not isinstance(answer, dict) or answer.get("type") != question["type"]:
            raise ValueError("Chat decision answer type does not match")
        if question["type"] == "choice":
            if set(answer) != {"type", "choice", "confidence", "probabilities"}:
                raise ValueError("Chat choice answer has invalid fields")
            if not isinstance(answer.get("choice"), str):
                raise ValueError("Chat choice must be an exact string key")
            validate_choice(answer, question["criteria"])
        elif set(answer) != {"type", "noul"} or not valid_probability(answer.get("noul")):
            raise ValueError("Chat noul answer is not a probability")
    return result
