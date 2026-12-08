# ADR-0006 — Incremento de costo por proveedor alternativo (cotizador Microsoft)

## Estado
Aceptada — 2026-12-07. Depende de `erpnext_proposals` v0.40.0 (sincronización selectiva de costos, ADR-0034).

## Contexto

El cliente usa ocasionalmente un **proveedor alternativo** de licencias Microsoft con condiciones
comerciales distintas pero **costo superior**. El cotizador Microsoft resuelve el costo de venta desde el
resolver genérico de `erpnext_proposals` (Item Price de compra + FX), y el costo materializado de la línea
vive en los campos `proposal_frozen_cost_*` de `Quotation Item` (definidos por `erpnext_proposals`).

Se necesita cotizar, por renglón, con un **incremento porcentual** sobre el costo del catálogo, que se
refleje en **precio de venta y rentabilidad**, se **conserve** durante el ciclo de vida de la propuesta, y
que solo una **sincronización explícita de costos** pueda revertir al costo vigente del catálogo.

## Decisión

1. **Check + % por renglón, solo en el cotizador.** El diálogo del cotizador (`quotation_microsoft.js`)
   añade un Check **"Proveedor alternativo"** (desmarcado por defecto) y un **"Incremento %"** editable por
   licencia. El % **no se persiste** por sí mismo en `Quotation Item`: existe únicamente en el cotizador.

2. **% predeterminado configurable en acti_customs.** Nuevo campo `alt_supplier_surcharge_pct` (Percent) en
   el Single **Microsoft Catalog Sync** (DocType propio de acti_customs — no es Custom Field sobre DocType
   nativo ni DocType nuevo). Getter whitelisted `get_default_alt_supplier_surcharge_pct`. Es solo el valor
   inicial propuesto; se puede ajustar por licencia.

3. **Incremento sobre el costo original, no acumulativo.** El factor `(1 + pct/100)` se aplica **una vez**
   sobre el costo **recién resuelto del catálogo** (nunca sobre un costo ya ajustado), por lo que repetir la
   cotización no acumula. `factor` afecta por igual al costo de **venta** (precio) y al costo **congelado**
   (rentabilidad).

4. **Asignación a los campos existentes `proposal_frozen_cost_*` (sin Custom Fields).** Cuando el check está
   activo, el cotizador escribe el costo ajustado en la fila:
   - `proposal_frozen_cost_rate` = costo base (moneda de la Company) × factor;
   - `proposal_frozen_cost_source` = **`microsoft_nce_alt`** (marcador de origen + de "ya materializado");
   - trazabilidad ADR-0024 preservada: `source_amount` × factor, `source_currency` y `exchange_rate`
     intactos, de modo que `rate == source_amount × exchange_rate` sigue cuadrando.
   El marcador hace que el materializador de `erpnext_proposals` (`_materialize_item_costs`, `force=False`)
   **preserve** la fila en guardado/versionamiento/formalización/PDF/reportes. Una **sincronización
   explícita de costos** (`force=True`, casilla "Costos externos" del resync, ADR-0034) la sustituye por el
   costo vigente del catálogo — comportamiento deseado ("resetear al catálogo").

5. **Dos rutas de alta, mismo resultado.** En Quotation **persistida**, `add_license_to_quotation` fija los
   campos en la fila **antes** del `save` (servidor). En Quotation **nueva** (alta cliente), `get_price_preview`
   devuelve la tupla `frozen_cost` y el JS la aplica a la fila antes del primer guardado.

## Consecuencias

- Precio de venta y rentabilidad consideran el costo ajustado de forma consistente.
- El costo ajustado sobrevive el ciclo de vida; solo el resync de costos lo revierte (consentimiento
  explícito del usuario).
- Reutiliza íntegramente la infraestructura de `erpnext_proposals`; no se tocan listas de precios ni otras
  licencias, ni se modifica `erpnext_proposals`.

## Alternativas descartadas

- **Custom Fields (check/%) en `Quotation Item`:** permitirían re-aplicar el incremento incluso tras
  sincronizar costos, pero violan la restricción de no agregar Custom Fields sobre DocType nativo.
- **Nuevo DocType de cotización con el %:** descartado por la restricción de no crear DocTypes y por
  innecesario (el costo ajustado ya queda trazado en `proposal_frozen_cost_*`).

## Trade-off aceptado

El % **no se persiste** por línea: si el usuario sincroniza costos (resync con "Costos externos"), el costo
vuelve al catálogo y el incremento se **re-aplica re-cotizando**. No hay auditoría del % posterior a la
cotización más allá del marcador `microsoft_nce_alt` en `proposal_frozen_cost_source`.
