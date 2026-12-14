"""The Research model's accuracy on one split of the Gold set, read from the gold corpus's tables.

It compares the latest labels with what the pipeline's steps hold for the labeled items: the
classifications, the verified Link records and the Shock statements with their Release kinds, so
running a candidate over the gold corpus and then this measures it. The passage filter's and the
keyword screens' recall need no model. Agreement between the labels and the pre-fill, on blind
items and on items shown the pre-fill, measures how much the pre-fill anchors the labels.
"""

from collections.abc import Mapping
from typing import Any, get_args

import polars as pl

from disprop.gold import evaluation as ev
from disprop.gold import prefill
from disprop.gold.keys import with_passage_keys
from disprop.gold.labels import LabelRecord
from disprop.gold.store import GoldStore
from disprop.pipeline import Context
from disprop.statements import Channel

CHANNELS: tuple[str, ...] = get_args(Channel)
ATTRIBUTES = (
    "flow",
    "revenue_share",
    "supplier_dependency",
    "customer_dependency",
    "specificity",
    "prominence",
)
DECISION = {"six_k": "releases_results_or_guidance", "officer_change": "officer_change"}


def _labeled(
    store: GoldStore, component: str, split: str
) -> tuple[pl.DataFrame, dict[str, LabelRecord]]:
    labels = store.labels(component)
    items = store.items().filter(
        pl.col("component") == component,
        pl.col("split") == split,
        pl.col("item").is_in(list(labels)),
    )
    return items, labels


def _partition(context: Context, dataset: str, accession: str) -> pl.DataFrame | None:
    if not context.tables.exists(dataset, accession):
        return None
    return context.tables.read(dataset, [accession])


def _json(estimates: Mapping[str, ev.Estimate]) -> dict[str, Any]:
    return {name: value.as_json() for name, value in estimates.items()}


def classification(context: Context, store: GoldStore, component: str, split: str) -> dict:
    items, labels = _labeled(store, component, split)
    weighted = ev.item_weights(items, store.units())
    rows = []
    for item in weighted.iter_rows(named=True):
        screens = _partition(context, "disclosure_screens", item["accession"])
        classes = _partition(context, "disclosure_classes", item["accession"])
        rows.append(
            {
                "cik": item["cik"],
                "weight": item["weight"],
                "gold": bool(labels[item["item"]].label[DECISION[component]]),
                "passed": None if screens is None else bool(screens.item(0, "passed")),
                "predicted": None if classes is None else bool(classes.item(0, "is_event")),
            }
        )
    frame = pl.DataFrame(
        rows,
        schema={
            "cik": pl.Int64(),
            "weight": pl.Float64(),
            "gold": pl.Boolean(),
            "passed": pl.Boolean(),
            "predicted": pl.Boolean(),
        },
    )
    screened = frame.filter(pl.col("passed").is_not_null()).with_columns(
        pl.col("gold").cast(pl.Int8).alias("_gold"),
        (pl.col("gold") & pl.col("passed")).cast(pl.Int8).alias("_kept"),
    )
    report: dict[str, Any] = {
        "labeled": frame.height,
        "positives": int(frame.get_column("gold").sum()),
        "screen_recall": ev.estimate(screened.filter("gold"), ["_kept", "_gold"]).as_json(),
    }
    predicted = frame.filter(pl.col("predicted").is_not_null())
    if predicted.height:
        counts = predicted.with_columns(
            (pl.col("gold") & pl.col("predicted")).cast(pl.Int8).alias("tp"),
            (~pl.col("gold") & pl.col("predicted")).cast(pl.Int8).alias("fp"),
            (pl.col("gold") & ~pl.col("predicted")).cast(pl.Int8).alias("fn"),
        )
        report["model"] = _json(ev.precision_recall_f1(counts))
    return report


def _records(link_records: pl.DataFrame | None) -> list[dict[str, Any]]:
    if link_records is None:
        return []
    return link_records.filter(pl.col("quote_verified"), pl.col("name_found")).to_dicts()


def annual_reports(context: Context, store: GoldStore, split: str) -> dict[str, Any]:
    items, labels = _labeled(store, "annual_reports", split)
    weighted = ev.item_weights(items, store.units())
    rows: list[dict[str, Any]] = []
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    # Records matching neither a relationship nor a rejection: the recall pool's open review.
    pending: list[dict[str, Any]] = []
    model_ran = False
    for accession, group in weighted.group_by("accession", maintain_order=True):
        passages = with_passage_keys(
            context.tables.read("annual_report_passages", [str(accession[0])])
        )
        number_of = dict(zip(passages["passage_key"], passages["passage"], strict=True))
        link_records = _partition(context, "link_records", str(accession[0]))
        model_ran = model_ran or link_records is not None
        records = _records(link_records)
        for item in group.iter_rows(named=True):
            label = labels[item["item"]].label
            gold = label["relationships"]
            number = number_of.get(item["passage_key"])
            predicted = [record for record in records if record["passage"] == number]
            matched = ev.match(gold, predicted)
            pairs += [(gold[i], predicted[j]) for i, j in matched]
            used = {j for _, j in matched} | {
                j for _, j in ev.match(label.get("rejected", []), predicted)
            }
            pending += [
                {"item": item["item"], **{k: r[k] for k in ("counterparty", "role", "quote")}}
                for j, r in enumerate(predicted)
                if j not in used
            ]
            selected = item["item_stratum"] == "selected"
            rows.append(
                {
                    "cik": item["cik"],
                    "weight": item["weight"],
                    "selected": selected,
                    "gold": len(gold),
                    "gold_selected": len(gold) if selected else 0,
                    "tp": len(matched),
                    "fp": len(predicted) - len(matched),
                    "fn": len(gold) - len(matched),
                }
            )
    frame = pl.DataFrame(
        rows,
        schema={
            "cik": pl.Int64(),
            "weight": pl.Float64(),
            "selected": pl.Boolean(),
            "gold": pl.Int64(),
            "gold_selected": pl.Int64(),
            "tp": pl.Int64(),
            "fp": pl.Int64(),
            "fn": pl.Int64(),
        },
    )
    report: dict[str, Any] = {
        "labeled": frame.height,
        "relationships": int(frame.get_column("gold").sum()),
        "filter_recall": ev.estimate(frame, ["gold_selected", "gold"]).as_json(),
    }
    if model_ran:
        report["extraction"] = _json(ev.precision_recall_f1(frame.filter("selected")))
        report["end_to_end_recall"] = ev.estimate(frame, ["tp", "gold"]).as_json()
        report["attributes"] = {
            name: {"agree": agree, "of": total}
            for name, (agree, total) in ev.attribute_agreement(pairs, ATTRIBUTES).items()
        }
        report["pending_review"] = pending
    return report


def _novelty(context: Context, accession: str) -> dict[int, str]:
    """The Novelty of a disclosure's statements, by statement, where its Event's has run."""
    corpus = context.settings.corpus
    if not context.tables.exists("events", corpus):
        return {}
    events = context.tables.read("events", [corpus]).filter(
        pl.col("accessions").list.contains(accession)
    )
    if events.is_empty():
        return {}
    frame = _partition(context, "novelty", events.item(0, "event_id"))
    if frame is None:
        return {}
    own = frame.filter(pl.col("accession") == accession)
    return dict(zip(own["statement"], own["novelty"], strict=True))


def shock_cards(context: Context, store: GoldStore, split: str) -> dict[str, Any]:
    items, labels = _labeled(store, "shock_cards", split)
    events = items.filter(
        pl.col("item").map_elements(
            lambda item: bool(labels[item].label["is_event"]), return_dtype=pl.Boolean
        )
    )
    weighted = ev.reserve_weights(items, store.units()).filter(
        pl.col("item").is_in(events.get_column("item").to_list())
    )
    rows: list[dict[str, Any]] = []
    kinds = {"agree": 0, "of": 0}
    for item in weighted.iter_rows(named=True):
        statements = _partition(context, "shock_statements", item["accession"])
        if statements is None:
            continue
        label = labels[item["item"]].label
        gold = {
            (e["channel"], e["quantity_direction"], e["scope"], e["timing"]): e["novelty"]
            for e in label["entries"]
        }
        novelty = _novelty(context, item["accession"])
        predicted = ev.card_entries(
            [
                {**statement, "novelty": novelty.get(statement["statement"])}
                for statement in statements.filter("quote_verified").to_dicts()
            ]
        )
        rows.append(
            {
                "cik": item["cik"],
                "weight": item["weight"],
                **ev.card_counts(gold, predicted, CHANNELS),
            }
        )
        kind = _partition(context, "release_kinds", item["accession"])
        if kind is not None and label["release_kind"] != "not_applicable":
            verified = kind.filter("kind_verified")
            predicted_kind = verified.item(0, "release_kind") if verified.height else None
            kinds["agree"] += predicted_kind == label["release_kind"]
            kinds["of"] += 1
    report: dict[str, Any] = {"labeled": items.height, "events": events.height}
    if rows:
        frame = pl.DataFrame(rows)
        report["entries"] = _json(ev.precision_recall_f1(frame))
        report["channel_macro_f1"] = ev.macro_f1(frame, CHANNELS).as_json()
        report["release_kind"] = kinds
    return report


def _agreement(component: str, label: dict[str, Any], proposed: dict[str, Any]) -> tuple[int, int]:
    """How far a label agrees with a pre-fill: F1's numerator and denominator."""
    if component in DECISION:
        return int(label[DECISION[component]] == proposed[DECISION[component]]), 1
    if component == "annual_reports":
        counts = ev.record_counts(label["relationships"], proposed["relationships"])
    else:
        gold = ev.card_entries(label["entries"])
        guess = ev.card_entries(proposed["entries"])
        counts = {
            "tp": len(set(gold) & set(guess)),
            "fp": len(set(guess) - set(gold)),
            "fn": len(set(gold) - set(guess)),
        }
    return 2 * counts["tp"], 2 * counts["tp"] + counts["fp"] + counts["fn"]


def anchoring(context: Context, store: GoldStore, component: str, split: str) -> dict[str, Any]:
    """Agreement with the pre-fill on blind and on pre-filled items, and its difference."""
    items, labels = _labeled(store, component, split)
    rows = []
    for item in items.iter_rows(named=True):
        proposal = prefill.proposal(context, component, item)
        if proposal is None:
            continue
        agree, total = _agreement(component, labels[item["item"]].label, proposal.label)
        blind = bool(item["blind"])
        rows.append(
            {
                "cik": item["cik"],
                "weight": 1.0,
                "blind_agree": agree if blind else 0,
                "blind_total": total if blind else 0,
                "shown_agree": 0 if blind else agree,
                "shown_total": 0 if blind else total,
            }
        )
    if not rows:
        return {}
    frame = pl.DataFrame(rows)

    def difference(sums: Any) -> float | None:
        if sums[1] == 0 or sums[3] == 0:
            return None
        return float(sums[2] / sums[3] - sums[0] / sums[1])

    columns = ["blind_agree", "blind_total", "shown_agree", "shown_total"]
    return {
        "blind": ev.estimate(frame, ["blind_agree", "blind_total"]).as_json(),
        "shown": ev.estimate(frame, ["shown_agree", "shown_total"]).as_json(),
        "shown_minus_blind": ev.estimate(frame, columns, difference).as_json(),
    }


def evaluate(context: Context, store: GoldStore, split: str) -> dict[str, Any]:
    return {
        "split": split,
        "corpus": context.settings.corpus,
        "six_k": classification(context, store, "six_k", split),
        "officer_change": classification(context, store, "officer_change", split),
        "annual_reports": annual_reports(context, store, split),
        "shock_cards": shock_cards(context, store, split),
        "anchoring": {
            component: anchoring(context, store, component, split)
            for component in ("annual_reports", "six_k", "officer_change", "shock_cards")
        },
    }
