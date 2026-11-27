"""Sales screens (HTTP layer). One file per screen group; business rules live in sales/services.py,
read-only queries in sales/selectors.py.

  pos.py        POS screen + its JSON API (checkout, returns from the POS)
  history.py    sales list and receipts
  customers.py  customers, debt payments, customers Excel
  reports.py    reports page and its Excel export
"""
