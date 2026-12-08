# Copyright (c) 2025, Consultoria en Negocios y Aplicaciones and contributors
# For license information, please see license.txt

"""Clasificador de título comercial para el hook `proposal_title_classifiers` de erpnext_proposals
(ADR-0035 genérico; taxonomía específica del cliente = Opción II).

Mapea la clasificación EXISTENTE —Item Group de los artículos vendidos (consciente del árbol: se evalúa el
grupo y sus ancestros, devolviendo el MÁS ESPECÍFICO) y, como respaldo, el nombre del Proposal Template— a
uno de los ocho títulos comerciales en lenguaje natural. NO crea campos, DocTypes ni clasificación nueva:
solo lee el árbol de Item Group y el Template ya existentes.
"""

import frappe

TITLE_MICROSOFT = "Propuesta de licenciamiento Microsoft"
TITLE_SOFTWARE = "Propuesta de licenciamiento de software"
TITLE_CONSULTORIA = "Propuesta de consultoría"
TITLE_PROFESIONALES = "Propuesta de servicios profesionales"
TITLE_BOLSA_HORAS = "Propuesta de bolsa de horas"
TITLE_INFRA = "Propuesta de infraestructura tecnológica"
TITLE_EQUIPOS = "Propuesta de suministro de equipos"

# Ancla Item Group -> título. Al resolver se recorre el grupo y sus ancestros de HOJA a RAÍZ y gana el
# PRIMER match (el más específico). Por eso conviven hojas (p. ej. "Equipos de Cómputo") y padres
# (p. ej. "Infraestructura y Tecnología"): un ítem en la hoja gana su título antes de llegar al padre.
_GROUP_TITLE = {
	"Licenciamiento Microsoft": TITLE_MICROSOFT,
	"Bolsas de Horas": TITLE_BOLSA_HORAS,
	"Equipos de Cómputo": TITLE_EQUIPOS,
	"Componentes y Refacciones": TITLE_EQUIPOS,
	"Licenciamiento de Software": TITLE_SOFTWARE,
	"Licenciamiento SENDGRID": TITLE_SOFTWARE,
	"Suscripciones SaaS": TITLE_SOFTWARE,
	"Servicios de Hosting y Dominios": TITLE_SOFTWARE,
	"Servidores y Almacenamiento": TITLE_INFRA,
	"Equipos de Red": TITLE_INFRA,
	"Infraestructura y Tecnología": TITLE_INFRA,
	"Infraestructura": TITLE_INFRA,
	"Servicios de Consultoria": TITLE_CONSULTORIA,
	"Consultoría y Asesoría": TITLE_CONSULTORIA,
	"Consultoria para Plataformas": TITLE_CONSULTORIA,
	"Servicios Profesionales (Honorarios)": TITLE_PROFESIONALES,
	"Servicios administrativos y profesionales": TITLE_PROFESIONALES,
}

# Respaldo por nombre de Proposal Template (solo si los artículos no clasifican). Primer match por orden.
_TEMPLATE_KEYWORDS = (
	("licenciamiento microsoft", TITLE_MICROSOFT),
	("bolsa de horas", TITLE_BOLSA_HORAS),
	("consultor", TITLE_CONSULTORIA),
	("servicios profesionales", TITLE_PROFESIONALES),
)


def _ancestors_self_first(group: str) -> list:
	"""Grupo + ancestros (árbol Item Group, nested set) de HOJA a RAÍZ (self primero)."""
	row = frappe.db.get_value("Item Group", group, ["lft", "rgt"], as_dict=True)
	if not row or row.lft is None:
		return [group]
	rows = frappe.get_all(
		"Item Group",
		filters={"lft": ["<=", row.lft], "rgt": [">=", row.rgt]},
		fields=["name"],
		order_by="lft desc",  # mayor lft = más profundo = self primero, luego ancestros
	)
	return [r.name for r in rows] or [group]


def _title_for_group(group: str) -> str | None:
	"""Título del grupo por el ancla MÁS ESPECÍFICA (self→ancestros)."""
	for anc in _ancestors_self_first(group):
		if anc in _GROUP_TITLE:
			return _GROUP_TITLE[anc]
	return None


def _title_for_template(template: str | None) -> str | None:
	if not template:
		return None
	low = template.lower()
	for kw, title in _TEMPLATE_KEYWORDS:
		if kw in low:
			return title
	return None


def classify(item_groups=None, template=None) -> dict:
	"""Contrato del hook: recibe (item_groups:list, template:str|None) y devuelve
	{"item_titles": [títulos por artículo], "template_title": título por plantilla|None}.
	La regla agregada (una categoría / mixto→comercial / respaldo plantilla) la aplica erpnext_proposals."""
	item_titles = []
	for g in item_groups or []:
		t = _title_for_group(g)
		if t:
			item_titles.append(t)
	return {"item_titles": item_titles, "template_title": _title_for_template(template)}
