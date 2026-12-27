"""Dependency as a number (spec 5.1, 21): how much one side of a Link relies on the other.

A Supplier's Dependency on its Customer is a share of its revenue in percent. Where its filings
state no share, the level they state stands for one: the median share of revenue among the
customers that filers name in their XBRL concentration facts, by the same distinction (15,304
annual reports of 2015-2026; docs/thesis/notes.md, chapter 6). A filer's largest customer brings a
median 23%, its other tagged customers 13%, and those below the 10% that makes a customer
reportable (ASC 280-10-50-42) 6%, which a customer merely mentioned is taken for.

A Customer's Dependency on its Supplier has no such measure, so its levels are equally spaced from
a mention to a sole source.
"""

import polars as pl

SUPPLIER_SCALE = {"mentioned": 6.0, "significant_customer": 13.0, "largest_customer": 23.0}
CUSTOMER_SCALE = {
    "mentioned": 0.25,
    "one_of_several": 0.5,
    "limited_sources": 0.75,
    "sole_source": 1.0,
}


def _level(column: str, scale: dict[str, float]) -> pl.Expr:
    return pl.col(column).replace_strict(
        list(scale), list(scale.values()), default=None, return_dtype=pl.Float64
    )


def supplier_dependency() -> pl.Expr:
    """The Supplier's Dependency on the Customer in percent of its revenue, from `revenue_share`
    where stated, else from `supplier_dependency`; null where neither is stated."""
    return pl.coalesce("revenue_share", _level("supplier_dependency", SUPPLIER_SCALE))


def customer_dependency() -> pl.Expr:
    """The Customer's Dependency on the Supplier from 0.25 to 1, from `customer_dependency`; null
    where it is not stated."""
    return _level("customer_dependency", CUSTOMER_SCALE)
