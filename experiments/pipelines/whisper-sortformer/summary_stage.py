"""Summary stage: step 1's recap (recap_model.py) with the pinned model and setting (pins.RECAP_*), decision 28.

Reads the named transcript lines (JSON list) and writes the recap's record: every reply with its timing, the notes
with each cited line mapped to its timestamp and checked, and MLX's peak. Exits 1 when no reply could be read, after
writing the record, so the failure can be read. Runs in its own process so the model's memory is released when it
ends.
"""
import json
import sys

from pins import RECAP_FIX, RECAP_MODEL, RECAP_SETTING
import recap_model


def main(lines_path, out, model_class=recap_model.Model):
    with open(lines_path, encoding="utf-8") as handle:
        lines = json.load(handle)
    fixes = recap_model.parse_fix(RECAP_FIX)
    record, notes = recap_model.recap(lines, model_class(RECAP_MODEL), fixes, RECAP_MODEL, RECAP_SETTING)
    record.update(fix=RECAP_FIX, notes=notes)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=1)
    if notes is None:
        raise ValueError(record["reason"])


if __name__ == "__main__":
    try:
        main(*sys.argv[1:3])
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
