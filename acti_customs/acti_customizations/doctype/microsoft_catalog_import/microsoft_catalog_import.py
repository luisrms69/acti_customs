# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""`Microsoft Catalog Import`: una ejecución (Dry Run o Apply) del sincronizador (ADR-0005 §2.2).

Historial autoritativo de importaciones. El registro de un Apply fallido debe SOBREVIVIR al rollback de
las modificaciones comerciales (ADR-0005 §5.2): por eso se crea y se commitea ANTES de abrir la
transacción atómica, y el fallo se registra en una transacción nueva tras el rollback. La lógica de ese
ciclo vive en `acti_customs.acti_customizations.microsoft.sync`.
"""

from frappe.model.document import Document


class MicrosoftCatalogImport(Document):
	pass
