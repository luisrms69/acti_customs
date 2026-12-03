# Copyright (c) 2026, ACTI and contributors
# For license information, please see license.txt
"""Guardas de seguridad para las pruebas DESTRUCTIVAS del catálogo Microsoft.

Las pruebas de catálogo (materializer/sync/pricing/quoter/catalog_admin) crean y luego eliminan Items
del grupo de licenciamiento. Para que NUNCA puedan borrar un catálogo real (incidente 2026-12-02: se
borraron 4,284 Items en un site de desarrollo por correr la suite contra él), toda eliminación pasa por
aquí con DOS protecciones independientes:

1. **Autorización explícita del site de pruebas aislado (fail-closed):** `assert_isolated_test_site()`
   lanza excepción salvo que el site actual esté en la allowlist de sites de prueba o declare
   `allow_tests` en su `site_config.json`. Un site de desarrollo/producción no cumple ninguna → aborta.
2. **Borrado acotado:** `delete_ms_items_created_since(baseline)` elimina EXCLUSIVAMENTE los Items (y
   sus Item Price) creados DESPUÉS del `baseline` capturado en `setUp` — nunca los preexistentes ni el
   catálogo completo.
"""

import frappe


# Autorización EXPLÍCITA por site: flag `allow_tests` en el `site_config.json` del site de pruebas
# aislado. Un site de desarrollo/producción NO lo declara → fail-closed. Se evita hardcodear hostnames
# internos (política de confidencialidad); la autorización es un opt-in por configuración del site.
def is_isolated_test_site() -> bool:
	return bool(frappe.conf.get("allow_tests"))


def assert_isolated_test_site() -> None:
	"""Fail-closed: aborta si el site actual no declara `allow_tests` (site de pruebas aislado autorizado)."""
	if is_isolated_test_site():
		return
	site = getattr(frappe.local, "site", None)
	raise RuntimeError(
		f"Operacion destructiva del catalogo Microsoft BLOQUEADA: el site {site!r} no esta autorizado "
		"para pruebas destructivas (falta 'allow_tests' en site_config.json). Fail-closed: no se elimina nada."
	)


def ms_items_baseline() -> set:
	"""Snapshot de los Item del catálogo MS PREEXISTENTES. Capturar en setUp ANTES de crear fixtures."""
	from acti_customs.acti_customizations.microsoft.materializer import ITEM_GROUP

	return set(frappe.get_all("Item", filters={"item_group": ITEM_GROUP}, pluck="name"))


def delete_ms_items_created_since(baseline) -> set:
	"""Elimina EXCLUSIVAMENTE los Item del catálogo MS creados DESPUÉS de `baseline` (y sus Item Price);
	NUNCA los preexistentes ni el catálogo completo. Requiere site de pruebas autorizado (fail-closed)."""
	from acti_customs.acti_customizations.microsoft.materializer import ITEM_GROUP

	assert_isolated_test_site()
	protected = set(baseline or ())
	current = set(frappe.get_all("Item", filters={"item_group": ITEM_GROUP}, pluck="name"))
	created = current - protected
	for name in created:
		for ip in frappe.get_all("Item Price", filters={"item_code": name}, pluck="name"):
			frappe.delete_doc("Item Price", ip, force=True, ignore_permissions=True)
		frappe.delete_doc("Item", name, force=True, ignore_permissions=True)
	frappe.db.commit()  # nosemgrep: frappe-manual-commit -- limpieza de test acotada
	return created
