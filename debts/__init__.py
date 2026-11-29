"""Debts ("Qarzlar"): every open debt of a shop in one place.

side "in"  - money others owe the shop: customers' credit receipts (sales) and loans the shop gave (finance.Loan);
side "out" - money the shop owes: suppliers' invoices (purchasing) and loans the shop took (finance.Loan).

This package sits above sales, purchasing and finance and reads / settles their documents; none of them imports it.
"""
