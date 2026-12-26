# Changelog — acti_customs

## [0.8.1] — 2026-12-25

### Fixed
- **Cotizador Microsoft — autollenado del Centro de Costos al agregar licencia.** Tras
  `add_license_to_quotation` + `reload_doc()` (ruta que **no** dispara el evento nativo del renglón), el
  cotizador invoca —además de `_suggest_template`— el reconciliador `configurator._autofill_cost_center` de
  `erpnext_proposals` (guard `typeof`: degrada sin error si no está presente). Cierra el gap por el que una
  propuesta de licenciamiento capturada por el cotizador no recibía el **Proposal Cost Center** en la
  captura. Reutiliza el resolutor nativo Item/Item Group/Brand (`selling_cost_center`); sin lógica paralela.
  La ruta de Quotation nueva ya reconciliaba por el evento nativo. Dependencia **funcional**:
  `erpnext_proposals` **≥ v0.43.0** (introduce `_autofill_cost_center`); compatible con v0.49.0. Validado en
  GUI de desarrollo (Quotation real con Centro de Costos auto-asignado). Requiere `bench build` tras
  actualizar; sin `bench migrate` (cambio solo-JS).

> Nota: `docs/CHANGELOG.md` no registra entradas para v0.5.0, v0.6.0 ni v0.8.0 (publicadas como releases);
> es deuda documental previa, fuera del alcance de este cambio.

## [0.7.0] — 2026-12-07

### Added
- **Cotizador Microsoft — incremento de costo por proveedor alternativo (ADR-0006).** Por renglón de
  licencia, un check **"Proveedor alternativo"** (desmarcado por defecto) y un **"Incremento %"** editable
  aplican un incremento sobre el costo **original del catálogo** (no acumulativo). El costo ajustado se
  refleja en **precio de venta y rentabilidad** y se asigna a los campos existentes `proposal_frozen_cost_*`
  de `erpnext_proposals` (sin Custom Fields nuevos) con `source = microsoft_nce_alt`, de modo que se
  **conserva** en guardado/versionamiento/formalización/PDF/reportes. Solo la **sincronización explícita de
  costos** (resync con "Costos externos", erpnext_proposals v0.40.0) lo sustituye por el costo del catálogo.
- **% de incremento predeterminado configurable** en el Single *Microsoft Catalog Sync*
  (`alt_supplier_surcharge_pct`), editable por licencia en el cotizador.
- **Ocultar «Escanear código de barras» en Quotation (solo este cliente).** `scan_barcode` (campo NATIVO
  de ERPNext) se oculta en el formulario por JS (`set_df_property hidden`), sin borrarlo, sin Property
  Setter y sin alterar el comportamiento nativo; reversible. Exclusivo de este cliente (acti_customs solo
  está en sus sitios).
- **Sugeridor de título comercial — taxonomía del cliente (ADR-0007; consume el hook genérico de
  erpnext_proposals ADR-0035).** `proposal_title.classify` mapea la clasificación EXISTENTE —Item Group de
  los artículos (consciente del árbol: gana el ancla más específica) y, como respaldo, el nombre del
  Proposal Template— a uno de ocho títulos naturales (licenciamiento Microsoft / de software, consultoría,
  servicios profesionales, bolsa de horas, infraestructura tecnológica, suministro de equipos, o el genérico
  «Propuesta comercial»). Registrado en `proposal_title_classifiers`. Sin campos, DocTypes ni clasificación
  nueva.

- **Alias de Customer — obligatorio y prellenado (ADR-0008).** El campo NATIVO `alias` de Customer pasa a
  **obligatorio** (Property Setter `Customer-alias-reqd`, sin Custom Field ni DocType ni patch) y se
  **prellena con `customer_name` al crear** (set-if-empty, `before_insert`): no sobrescribe un alias
  capturado ni modifica el nombre fiscal (`customer_name`). Poblado inicial idempotente por one-off
  (`one_offs/seed_customer_alias.py`, no versionado).

### Notas
- Requiere `erpnext_proposals` v0.40.0+. No modifica listas de precios ni otras licencias. Requiere
  `bench build` (cambio de JS) y `bench migrate` (campo nuevo del Single y Property Setter del alias).

## [0.4.3] — 2026-10-13

### Fixed
- **Microsoft Catalog Sync — `frappe.utils.cint is not a function`.** El renderizador del reporte usaba
  `frappe.utils.cint`, que **no existe en el cliente** (`cint` es un global del desk, `window.cint`),
  por lo que la construcción del reporte fallaba (el mensaje de error nativo ya funcionaba desde
  v0.4.2). Se reemplaza por un helper JS local `toInt` (null/undefined/""/no numérico → 0). Única
  dependencia `frappe.utils.*` restante: `escape_html` (sí existe en el cliente). **Solo presentación**:
  sin cambios en backend, sincronizador, datos ni esquema. Las pruebas de regresión dejan de stubbear
  `cint` (reflejan el cliente real) y cubren el handler de **Dry Run y Apply** (éxito/vacío/error).

## [0.4.2] — 2026-10-13

### Fixed
- **Microsoft Catalog Sync — el reporte de Dry Run/Apply no se mostraba** (ni mensaje ni error). El
  helper de presentación era una función top-level "suelta" y el `.catch` del handler tragaba en
  silencio cualquier excepción. Se expone el helper bajo el namespace `acti_customs.ms_catalog_sync`
  (alcanzable desde el controlador en el bundle del desk, como `quotation_microsoft.js` con
  `acti_customs.ms`) y el handler ahora **siempre** muestra un `frappe.msgprint`: el reporte en éxito,
  un aviso en respuesta vacía y un mensaje de error comprensible si el backend falla. `render_report`
  es defensivo (nunca lanza). **Solo presentación**: sin cambios en el sincronizador ni sus datos.
  Pruebas del **handler real** de Dry Run (éxito/vacío/error) además de `render_report` aislado.

## [0.4.1] — 2026-10-13

### Fixed
- **Microsoft Catalog Sync — "Error in Template" en el texto de ayuda.** El campo HTML `intro` del Single
  encerraba el nombre de la lista entre comillas simples (`'Microsoft NCE - Compra'`). El motor de
  plantillas de Frappe (`microtemplate.js`) solo escapa la primera comilla simple de cada segmento, así
  que el par rompía el literal generado y el render del formulario/Dry Run fallaba con *Error in Template*
  (`microtemplate.js:91`). Se cambió a comillas dobles. **Solo presentación**: sin cambios en el
  sincronizador, sus datos ni la lógica del catálogo. Incluye test de regresión que reproduce el render
  real (porta el algoritmo de `microtemplate.js` y compila el cuerpo con Node).

## [0.4.0] — 2026-10-13

### Added
- **Moneda predeterminada del cotizador Microsoft.** Nuevo campo `default_quote_currency` (por defecto
  **USD**) en el Single *Microsoft Catalog Sync*. Al abrir el cotizador en una cotización **nueva y sin
  líneas** se aplica esa moneda con el mecanismo nativo de ERPNext (recalcula FX e importes). Respeta
  cotizaciones existentes y líneas ya capturadas; el usuario puede cambiarla con el campo de moneda
  nativo. Ver ADR-0004 y `docs/usuario/cotizador-microsoft.md`.
- **Retiro comercial de ofertas vía `ms_catalog_active`** (Custom Field en `Item`, default 1). Una oferta
  que desaparece del Excel se marca `ms_catalog_active = 0`: desaparece del cotizador pero **su Item
  sigue habilitado** para completar operaciones en documentos existentes. Reaparición → vuelve a 1.
- **Reporte de sincronización nativo.** Dry Run y Apply muestran el resultado con `frappe.msgprint`
  (tarjetas de conteos + tablas acotadas de novedades y errores); el JSON técnico se conserva en
  `last_result`. El reporte incluye `items_reactivated`, `items_needing_transition` e `items_to_retire`.

### Changed
- **El sincronizador ya NO usa `Item.disabled` para retirar ofertas Microsoft.** El `disabled=1` previo
  bloqueaba conversiones/facturación de documentos existentes (vía `validate_end_of_life`). El retiro
  ahora es `ms_catalog_active=0` + `disabled=0`, cerrando la vigencia del precio de compra sin borrar
  histórico. El filtro del cotizador exige `ms_catalog_active=1` y el guard de alta rechaza ofertas
  retiradas, sin afectar la facturación de compromisos vigentes.

### Migration
- La transición de Items que el sincronizador anterior dejó en `disabled=1` la realiza el **propio
  Apply del sincronizador** (presentes → `disabled=0, ms_catalog_active=1`; ausentes → `disabled=0,
  ms_catalog_active=0`), reportada en Dry Run como `items_needing_transition`. **No se usan patches de
  datos** ni cambios automáticos durante `bench migrate`/install.

### Notes
- Sin cambios en core/schema de Frappe/ERPNext. Custom Field por fixtures; nada de Property Setters.
  Pruebas: `test_sync` 20/20, `test_quoter` 43/43 en el site de tests.

## [0.3.2] — 2026-09-29

### Fixed
- **Microsoft Catalog Sync** ahora lee el archivo adjunto mediante la abstracción nativa de Frappe
  `File.get_content()` en lugar de `File.get_full_path()`. Esto lo hace compatible con almacenamiento
  externo (p. ej. `dfp_external_storage`/B2), donde el `File` no tiene una ruta local y
  `get_full_path()` fallaba con `ValidationError: Cannot access file path`. `sync_microsoft_catalog()`
  acepta ahora ruta local **o** contenido binario del `.xlsx`; Dry Run/Apply y el modelo del catálogo
  no cambian. Sin dependencia hacia `dfp_external_storage`.

## [0.2.0] — 2026-09-25

### Added
- **Cotizador Microsoft** en Quotation (Borrador): selector progresivo de licencias
  (`Producto → SKU → Compromiso → Facturación → Segmento`) con autoselección, edición de
  decisiones anteriores y resumen Costo/Precio/Importe en formato moneda.
- Dos destinos mutuamente excluyentes por acción:
  - **Agregar a cotización** → línea `Quotation Item` con `rate` de venta (margen).
  - **Agregar como costo** → fila en `required_items` de la propuesta (solo item/qty/uom); el
    costo y el análisis económico los resuelve `erpnext_proposals` (fuente única).
- Ver ADR-0002 y la guía de usuario `docs/usuario/cotizador-microsoft.md`.

### Notes
- Integración aditiva (`doctype_js`), sin override de Quotation ni cambios en `erpnext_proposals`,
  core o schema. Fail-closed cuando `erpnext_proposals` no está instalado.

## [0.1.0] — 2026-09-24

### Added
- **Catálogo Microsoft**: DocType `Microsoft Offer` (identidad `offer_key`), Single
  `Microsoft Catalog Sync` (Dry Run / Aplicar), materializador idempotente `offer → Item`,
  sincronizador Excel → Offers → Items y Custom Fields `ms_*` en Item. Ver ADR-0001.

## [0.0.1] — 2026-09-22

### Added
- Scaffold inicial del app
