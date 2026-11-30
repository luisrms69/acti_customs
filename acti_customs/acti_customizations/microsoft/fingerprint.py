# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Firma del estado contra el que se calculó un plan de sincronización (ADR-0005 §8, deficiencia E).

Un Dry Run es una foto; entre la revisión y el Apply pueden cambiar el ARCHIVO o el ESTADO (entró otro
catálogo, se activó/retiró/deshabilitó un Item). La `state_fingerprint` captura ese estado de forma
determinista; el Apply la recalcula y exige que coincida con la del Dry Run revisado, o bloquea pidiendo
un Dry Run fresco. Así "aplicado = revisado" vale a nivel PLAN, no solo de archivo.

Rendimiento (impedimento I-6): es una sola lectura acotada del universo MS gestionado (3 campos,
ordenada por `name`), barata frente al costo del propio sync; el orden determinista hace la firma estable.
"""

import hashlib

import frappe

from acti_customs.acti_customizations.microsoft.materializer import ITEM_GROUP


def managed_state_signature():
	"""Firma del universo de Items MS gestionados (los que deciden el plan en `_plan`).

	Incluye `item_code` + `ms_catalog_active` + `disabled` de cada Item con `ms_product_id` set,
	ordenados por `name` (determinista). Los Items legacy sin `ms_product_id` quedan fuera (no afectan
	el plan), igual que en `_plan`.
	"""
	rows = frappe.get_all(
		"Item",
		filters={"item_group": ITEM_GROUP, "ms_product_id": ["is", "set"]},
		fields=["name", "ms_catalog_active", "disabled"],
		order_by="name asc",
	)
	parts = [f"{r.name}:{int(bool(r.ms_catalog_active))}:{int(bool(r.disabled))}" for r in rows]
	payload = f"{len(parts)}\n" + "\n".join(parts)
	return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def state_fingerprint(file_digest, last_applied_catalog=None):
	"""Firma combinada del estado relevante para el plan (ADR-0005 §8).

	Compuesta por: digest del archivo + identidad del último catálogo `Aplicado` (para detectar que
	entró otro catálogo entre la revisión y la aplicación) + firma del universo MS gestionado.
	"""
	base = f"{file_digest or ''}::{last_applied_catalog or ''}::{managed_state_signature()}"
	return hashlib.sha256(base.encode("utf-8")).hexdigest()
