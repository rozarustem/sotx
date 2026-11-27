"""Warehouse and product screens (HTTP layer). One file per screen group; business rules live in
inventory/services.py, Excel parsing in inventory/excel_io.py.

  products.py   products, categories, units, product history, product lookup API
  stock.py      stock levels, warehouses, movement reasons
  transfers.py  transfers between warehouses and branches
  counts.py     stock counts (inventarizatsiya)
  excel.py      Excel import / export of products, stock and counts
"""
