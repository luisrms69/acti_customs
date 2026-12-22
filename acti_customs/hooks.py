app_name = "acti_customs"
app_title = "ACTI Customizations"
app_publisher = "Consultoria en Negocios y Aplicaciones"
app_description = "ACTI-specific business customizations"
app_email = "it@buzola.mx"
app_license = "mit"

# Apps
# ------------------

required_apps = ["erpnext"]

# Client scripts (aditivos; NO modifican core/erpnext_proposals)
# ------------------
doctype_js = {"Quotation": "public/js/quotation_microsoft.js"}

# Fixtures
# ------------------
# Custom Fields MÍNIMOS de acti_customs (catalogo Microsoft) sobre Item: solo las dimensiones de
# licenciamiento sin equivalente nativo (ADR-0003). Precio/moneda/vigencia viven en Item Price nativo.
# NOTA: acti_customs NO modifica campos/schema estandar (sin Property Setter sobre Item).
fixtures = [
	{
		"doctype": "Custom Field",
		"filters": [
			["dt", "in", ["Item", "Item Price"]],
			[
				"fieldname",
				"in",
				[
					"ms_microsoft_section",
					"ms_product_id",
					"ms_sku_id",
					"ms_term_duration",
					"ms_billing_plan",
					"ms_segment",
					"ms_col_break",
					"ms_product_title",
					"ms_sku_title",
					"ms_catalog_active",
					# Procedencia del costo Microsoft en Item Price (ADR-0005 §3). NO se activa Track
					# Changes global en Item Price: la trazabilidad sucesiva vive en Microsoft Catalog
					# Price Trace; estos dos campos dan la referencia rápida de origen y última importación.
					"ms_provenance_section",
					"ms_created_import",
					"ms_last_import",
				],
			],
		],
	},
	# Acuerdo 03 — obligatoriedad del alias de Customer (campo NATIVO de ERPNext) vía Property Setter.
	# No es Custom Field ni DocType ni patch: solo fija reqd=1 sobre un DocField existente.
	{
		"doctype": "Property Setter",
		"filters": [["name", "in", ["Customer-alias-reqd"]]],
	},
]

# Document Events
# ---------------
# Acuerdo 03 — prellenado del alias al crear un Customer (set-if-empty; no sobrescribe; no toca el
# nombre fiscal). La obligatoriedad la da el Property Setter de fixtures.
doc_events = {
	"Customer": {
		"before_insert": "acti_customs.acti_customizations.customer.seed_customer_alias",
	},
}

# Includes in <head>
# ------------------
# (sin includes globales)

# Testing
# -------
# before_tests = "acti_customs.install.before_tests"

# Clasificador de título comercial (Opción II, ADR-0035 de erpnext_proposals): aporta la TAXONOMÍA del
# cliente (Item Group / Proposal Template → título natural). erpnext_proposals orquesta y agrega.
proposal_title_classifiers = ["acti_customs.acti_customizations.proposal_title.classify"]

# Perfil de captura «catálogo externo» (configurador comercial de erpnext_proposals, ADR-0038): registra el
# catálogo Microsoft (Item Group + diálogo de captura en cliente) para que el configurador lo descubra y
# despache. erpnext_proposals permanece genérico; acti aporta el catálogo concreto.
proposal_capture_profiles = ["acti_customs.acti_customizations.microsoft.quoter.capture_profile"]
