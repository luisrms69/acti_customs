# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Comportamiento permanente del alias de Customer (Acuerdo 03).

`alias` es un campo NATIVO de ERPNext Customer. Aquí solo se PRELLENA con `customer_name` al CREAR un
Customer nuevo, y únicamente si está vacío: nunca sobrescribe un alias existente ni toca el nombre fiscal
(`customer_name`). La obligatoriedad se aplica por Property Setter (fixture), no desde aquí.
"""


def seed_customer_alias(doc, method=None):
	"""`before_insert` de Customer: si `alias` está vacío, se prellena con `customer_name` (set-if-empty).

	Solo al crear (before_insert) → un guardado posterior no re-toca el alias; el usuario lo edita libremente.
	No modifica el nombre fiscal del cliente.
	"""
	if not doc.get("alias") and doc.get("customer_name"):
		doc.alias = doc.customer_name
