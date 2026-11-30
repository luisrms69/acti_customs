# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""`Microsoft Catalog`: identidad/versión de un archivo de catálogo Microsoft recibido (ADR-0005 §2.1).

Un registro por archivo (dedup por `file_digest`). El archivo original es INMUTABLE: una corrección se
registra como OTRO catálogo de la misma fecha. `catalog_period` guarda la FECHA del catálogo (cualquier
fecha/frecuencia, varios el mismo mes); el nombre interno del campo se conserva por compatibilidad.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils import getdate

# Campos que, una vez el catálogo deja de estar en `Recibido`, no pueden cambiar (inmutabilidad, §2.1).
_FROZEN_FIELDS = ("catalog_file", "file_digest", "sheet_name", "catalog_period")


class MicrosoftCatalog(Document):
	def autoname(self):
		d = getdate(self.catalog_period)
		# Serie legible por FECHA: MSCAT-AAAA-MM-DD-#### (contador por día). Admite varios catálogos el
		# mismo día/mes; el digest único garantiza que el mismo archivo no se duplique.
		self.name = make_autoname(f"MSCAT-{d.year:04d}-{d.month:02d}-{d.day:02d}-.####")

	def validate(self):
		self._assert_immutable()

	def _assert_immutable(self):
		"""Tras salir de `Recibido`, el archivo y su identidad quedan congelados (§2.1, condición A)."""
		before = self.get_doc_before_save()
		if not before or before.status == "Recibido":
			return
		changed = [f for f in _FROZEN_FIELDS if (self.get(f) or None) != (before.get(f) or None)]
		if changed:
			frappe.throw(
				_(
					"El catalogo {0} ya no esta en 'Recibido'; su archivo/identidad es inmutable. "
					"Campos no modificables: {1}. Registre otro catalogo de la misma fecha para corregir."
				).format(self.name, ", ".join(changed))
			)
