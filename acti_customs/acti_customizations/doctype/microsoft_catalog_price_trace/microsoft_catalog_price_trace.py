# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""`Microsoft Catalog Price Trace`: bitácora append-only de cambios de Item Price por importación.

Preserva la trazabilidad de las modificaciones SUCESIVAS de precios por importación (ADR-0005 §3, con la
precisión de dirección: NO activar Track Changes global en Item Price). Es SOLO auditoría: referencia la
importación, el catálogo, el Item Price y la acción (Created/Updated/Closed) con una instantánea del
costo/vigencia tras el cambio. NO es una fuente de precio paralela: el costo autoritativo vive en el
Item Price nativo. Se crea dentro de la transacción atómica del Apply (si se revierte, no deja traza).
"""

from frappe.model.document import Document


class MicrosoftCatalogPriceTrace(Document):
	pass
