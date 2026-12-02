"""Reading the JSON in a model's reply. A reply often has words around the JSON, and sometimes more text after it that
has brackets in it. Taking everything from the first opening bracket to the last closing one breaks on that trailing
text; this decodes the first complete JSON value instead, and ignores what follows it."""
import json


def first_json(raw: str, opener: str):
    """The first complete JSON value in `raw` that starts with `opener` ("[" or "{"). An opener that begins something
    which isn't JSON (a note in square brackets, say) is skipped. Raises ValueError if there's no such value."""
    decoder = json.JSONDecoder()
    start = raw.find(opener)
    while start != -1:
        try:
            value, _ = decoder.raw_decode(raw, start)
            return value
        except json.JSONDecodeError:
            start = raw.find(opener, start + 1)
    raise ValueError(f"no JSON starting with {opener!r} in the reply")
