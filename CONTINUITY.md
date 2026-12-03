# CONTINUITY.md — acti_customs

> Solo para recuperación de contexto de sesión. No es plan, backlog ni documentación.

## Estado actual

- **Bloque 1 — Catálogo Microsoft (Excel → Items):** liberado como `v0.1.0` sobre el modelo antiguo
  (DocType `Microsoft Offer`). **Superado por el Bloque 3** (ver ADR-0003).
- **Bloque 2 — Cotizador Microsoft en Quotation:** liberado como `v0.2.0`. Selector progresivo y dos
  destinos excluyentes (venta / costo). **Base sobre la que se hizo el rework nativo.**
- **Bloque 3 — Catálogo Microsoft NATIVO (rework, ADR-0003):** implementado y validado en un site con
  `erpnext_proposals` y datos reales (3932 ofertas). Cambios estructurales:
  - **Elimina el DocType `Microsoft Offer`.** 1 oferta Microsoft = 1 `Item` ERPNext; identidad =
    `item_code` determinista `MS-<ProductId>-<SkuId>-<TermDuration>-<BillingPlan>-<Segment>`.
  - **Costo = fuente única en `Item Price` de compra** (Buying Price List `Microsoft NCE - Compra`, USD),
    con vigencias (`valid_from`/`valid_upto`). Regla `/12` aplicada en el sync (P1Y+Monthly). `ERP Price`
    del Excel se ignora. `Item Default.default_price_list` por Company (selección explícita, fail-closed).
  - **Sync idempotente** (`sync.py`): UPSERT de Item + Item Price + Item Default; ausentes → disable +
    cierre de precio (sin borrar histórico); reaparición → reactiva. Administra solo Items NCE
    (`ms_product_id` set); no toca legacy del mismo Item Group.
  - **Selector sobre `Item`** (`quoter.py`), sin `Microsoft Offer`. `product_id`/`sku_id` son
    disambiguadores internos que se difieren si son ambiguos (no congelan el GUI; las dimensiones
    visibles fijan la oferta). Margen bruto dinámico `ROUNDUP(costo/(1-margen),2)`.
  - **Costo vía frontera genérica** `erpnext_proposals.resolve_external_cost(item, uom, transaction_date,
    company, target_currency)` (Item Price + FX por fecha/moneda). `sin_costo` = fail-closed (no cotiza
    sobre 0); Trial 0 legítimo solo si el resolver devuelve `buying_item_price`. `acti_customs` NO
    reimplementa Price List/FX ni escribe economía.
  - **Cantidades enteras** en licencias: campo `Int` en el modal + bloqueo de captura/paste de fracciones
    (el input impide `.`/no-dígitos, "3.5" no llega a truncarse) + guard server-side `require_whole_qty()`.
    No se toca la UOM `E48 - Servicio` (compartida con servicios fraccionables).
  - **ADR-0003** documenta el rework y **supersede ADR-0001**; actualiza ADR-0002.
- **Versión:** 0.3.2. Tras el `v0.3.0`: `0.3.1` (fix: mostrar cotizador en cotizaciones nuevas) y
  `0.3.2` (fix: Microsoft Catalog Sync lee el archivo con `File.get_content()` en vez de
  `get_full_path()`, compatible con almacenamiento externo/B2; sin dependencia hacia `dfp_external_storage`).

- **Bloque 4 — Moneda default del cotizador + retiro vía `ms_catalog_active` (v0.4.0, ADR-0004):**
  implementado y validado en el site de tests (`test_sync` 20/20, `test_quoter` 43/43).
  - **Retiro comercial** con Custom Field `ms_catalog_active` (default 1), **no** con `Item.disabled`
    (que bloqueaba conversión/facturación de documentos existentes vía `validate_end_of_life`).
    Ausente → `ms_catalog_active=0, disabled=0` (operable) + cierre de vigencia; reaparición → 1.
    Selector y guard de alta exigen `ms_catalog_active=1`. Legacy intacto.
  - **Transición sin patches:** la normaliza el **Apply** del sync (Dry Run la reporta como
    `items_needing_transition`). **Prohibido** usar patches de datos en `acti_customs`.
  - **Moneda default** `default_quote_currency` (Single *Microsoft Catalog Sync*, default USD); el JS
    la aplica solo en Quotation nueva y sin líneas (nativo, respeta existentes).
  - **Reporte nativo** del sync vía `frappe.msgprint` (tarjetas + tablas); JSON en `last_result`.

- **Bloque 5 — Administración y versionamiento de catálogos (v0.5.0, ADR-0005):** implementado y validado
  funcionalmente en el site con `erpnext_proposals` y datos reales (3932 ofertas). Envuelve el motor de
  ADR-0003/0004 (no lo reemplaza).
  - **Fix de persistencia económica** en `upsert_item` (save-gate: las tuplas before/after incluyen los
    campos económicos y SAT → re-sincronizar puebla la economía faltante). En la 1.ª aplicación real pasó
    de 3 a 3932 Items con condición económica.
  - **DocTypes nuevos:** `Microsoft Catalog` (identidad/versión por **fecha** del catálogo —sin suposición
    mensual—, `file_digest` SHA-256, **Excel original conservado como File propio e inmutable**, estados
    Recibido/Validado/Aplicado/Superado), `Microsoft Catalog Import` (historial Dry Run/Apply con fecha,
    usuario, duración, métricas y `result_json`) y `Microsoft Catalog Price Trace` (bitácora append-only de
    cambios de precio por importación).
  - **Apply ATÓMICO** (transacción única, rollback total; log de la importación persistido antes y
    superviviente al rollback). **Concurrencia** por named lock de MariaDB `GET_LOCK` (acotado por site).
    **Guards:** versión (fecha completa, sin override), digest, firma de estado del Dry Run, retiro masivo
    (umbral con acuse), e **integridad del archivo original** (Apply usa el histórico conservado, bloquea
    si falta/alterado).
  - **Trazabilidad de precios:** Custom Fields `ms_created_import`/`ms_last_import` en Item Price (fixtures)
    + bitácora. Hoja NCE auto-detectada (sin hoja hardcodeada). Guardado automático del Single y limpieza
    del formulario tras éxito (archivo+fecha; conserva Company e historial).
  - **ADR-0005** documenta el diseño (enmiendas: no-mensual, conservación de archivo/limpieza);
    `docs/usuario/catalogo-microsoft.md` actualizada. Suite `acti_customs`: 116 OK, 1 omitido.
  - **Limitaciones aceptadas (pendientes, no implementar ahora):** simplificar UI / retirar de la operación
    los botones de Mantenimiento; fecha residual `0001-01-01` tras limpieza; adjunto temporal visible en el
    sidebar del Single; rendimiento de importaciones sucesivas (piso O(n)); verificar cierre de precios con
    vigencia 9999 ante retiros efectivos; 2.ª importación real desde la GUI.

- **Bloque 6 — Precio unitario CONTRACTUAL del cotizador + endurecimiento de pruebas destructivas (v0.6.0):**
  - **Cotizador contractual (ADR-0028 de `erpnext_proposals`):** `price_summary` carga el precio unitario
    CONTRACTUAL = precio por periodo × ciclos del compromiso (`commitment_cycles(term, billing)`), conservando
    la cantidad real de licencias; expone `cycles`, `price_per_period` y `cost_unit_contractual`. El motor
    económico distribuye ese importe. Reconciliación verificada (ingreso/costo/margen).
  - **Pruebas destructivas protegidas:** las 5 clases que limpiaban el catálogo borraban TODO el Item Group
    (incidente 2026-12-02: 4,284 Items borrados al correr la suite contra un site de desarrollo). Ahora:
    (1) guarda **fail-closed por site** (`_test_guard.assert_isolated_test_site()` exige `allow_tests` en
    `site_config.json` — opt-in presente solo en el site de pruebas aislado; sin hostnames hardcodeados);
    (2) **borrado ACOTADO** a los registros creados por la prueba (`delete_ms_items_created_since(baseline)`),
    nunca preexistentes. `test_catalog_guard` verifica ambas. El CI (`ci.yml`) ya declara `allow_tests`
    exclusivamente en su site de pruebas `test_site`. Suite acti: **118 OK (1 skip)**.

## En curso / siguiente

- **`v0.4.0` liberado:** PR #7 merged (`5d95b72`), tag + GitHub Release `v0.4.0` publicados; rama feature
  eliminada; `/sync-check` limpio.
- **`v0.4.1` liberado:** PR #8 merged (`c8f06fc`), tag + Release `v0.4.1`; rama eliminada; fix del texto
  de ayuda `intro` del Single (`microtemplate.js` no escapa pares de comillas simples) → comillas dobles.
- **`v0.4.2` liberado:** PR #9 merged (`2857beb`), tag + Release `v0.4.2`; rama eliminada. Fix: el reporte
  no se mostraba (helper suelto + `.catch` silencioso) → helper namespaced + handler que siempre muestra msgprint.
- **`v0.4.3` en `/ship pr`** (rama `fix/microsoft-catalog-sync-cint` → `version-16`): `frappe.utils.cint is
  not a function` en el reporte (cint es global del desk, no `frappe.utils.cint`). Fix: helper JS local
  `toInt`. Las pruebas dejan de stubbear `cint` (reflejan el cliente) y cubren Dry Run + Apply. Solo presentación.
- Tras merge/release de v0.4.3: actualizar `acti_customs` en staging, refrescar assets del desk (`bench build`),
  y validar en el navegador que el Dry Run/Apply muestran el reporte con conteos; luego Dry Run y —con autorización— Apply.
- **`v0.6.0` en `/ship pr`** (rama `fix/ms-quoter-contractual-price` → `version-16`): precio unitario
  contractual del cotizador + protecciones fail-closed/acotadas de las pruebas destructivas del catálogo.
  Merge/release pendientes (los hace el usuario).

## Fuera de alcance (etapas posteriores)

- Multi-moneda de venta más allá de lo que resuelve la frontera genérica de costo (FX nativo).
- Recurrencia / suscripción de licencias.
- Limpieza física de la tabla huérfana `tabMicrosoft Offer` (migrate eliminó la metadata del DocType;
  la tabla y sus filas quedaron huérfanas — requiere decisión/`DROP TABLE` explícito, no automático).
