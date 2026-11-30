# Catálogo Microsoft — carga y consulta

Esta guía describe cómo cargar el catálogo de licencias Microsoft y qué queda disponible en ERPNext.

## Cargar / actualizar el catálogo

1. Abrir **Microsoft Catalog Sync** (DocType Single de configuración).
2. Adjuntar el Excel en **«Catalogo Microsoft (.xlsx)»** (la hoja NCE se detecta por su nombre;
   lo pone Microsoft, p. ej. `Feb_NCE_LicenseBasedPL_GA_MX`).
3. Capturar **«Fecha del catálogo»** (cualquier fecha; puede haber varios el mismo mes) y, si el
   site tiene varias Companies, la **Company objetivo**.
4. **Dry Run** — analiza **sin modificar datos** y muestra un resumen (leídas/válidas, nuevas,
   a actualizar, reactivadas, retiros, % de retiro, errores). No hace falta guardar a mano:
   el formulario se **guarda automáticamente** antes de ejecutar.
5. Si el Dry Run está limpio, **Aplicar catálogo** — en una **transacción única** crea/actualiza
   Items y costos y versiona el catálogo. Requiere un Dry Run exitoso reciente del **mismo archivo y
   estado**; un catálogo con **fecha anterior** al vigente se rechaza.

Requisitos previos (configuración fiscal, administrada por otra app): debe existir la unidad
`E48 - Servicio` y el Item Group `Licenciamiento Microsoft`. Si falta alguno, la carga se detiene
con un mensaje claro.

## Dónde se conserva cada Excel y cómo recuperarlo

- Cada importación registra un documento **Microsoft Catalog** (lista en `Microsoft Catalog`), que
  **conserva su propio Excel original** como adjunto privado del documento, inmutable e **independiente**
  del archivo temporal del Single. Se identifica por su **digest SHA-256**.
- Para **consultar/descargar** el Excel exacto de un catálogo: abrir el **Microsoft Catalog** y descargar
  el adjunto **«Catalogo Microsoft (.xlsx)»**. Desde un **Microsoft Catalog Import** (historial de
  ejecuciones) se navega a su **Catálogo** y de ahí al Excel usado en esa corrida.
- **Reemplazar, limpiar o eliminar** el adjunto del Single **no afecta** los Excel históricos de los
  catálogos ya registrados.
- El **Apply** usa y valida el Excel **conservado en el catálogo** (no el adjunto temporal). Si ese
  original **falta o fue alterado** (su SHA-256 no coincide), la aplicación se **bloquea**.

## Comportamiento del formulario tras cada operación

- Tras un **Aplicar** exitoso o el **registro de línea base**: se **limpian** el archivo adjunto temporal
  y la **Fecha del catálogo**; se **conservan** la **Company objetivo** y la referencia a la última
  ejecución. Al iniciar una carga nueva **no** aparece seleccionado el Excel anterior. La limpieza
  **nunca** borra el Excel histórico del catálogo.
- Tras un **Dry Run** o un **fallo**: el formulario **no** se limpia, para permitir revisar o reintentar.

## Qué queda cargado

- **Item** (Item Group `Licenciamiento Microsoft`): un Item por oferta, con:
  - `item_code` = `MS-<ProductId>-<SkuId>-<TermDuration>-<BillingPlan>-<Segment>`;
  - nombre visible `SkuTitle | compromiso | facturación | segmento`
    (p. ej. `Microsoft 365 Business Premium | 1 año | mensual | Commercial`;
    para pruebas: `Visio Plan 2 | Prueba 1 mes | Commercial`);
  - campos estructurados `MS *` (Product/Sku, plazo, facturación, segmento, disponibilidad);
  - costo como **Buying Item Price** (USD) en la Price List `Microsoft NCE - Compra`, con su
    **procedencia** (`MS Importacion de origen` / `MS Ultima importacion`) hacia el `Microsoft Catalog Import`.

## Idempotencia

Volver a cargar el mismo Excel no crea Items nuevos ni duplicados. Un cambio de precio/vigencia
actualiza el catálogo sin recrear el Item; una oferta que **desaparece** del archivo se **retira del
catálogo** (campo `MS Disponible en catálogo = 0`): deja de ofrecerse en el **Cotizador Microsoft**,
pero su **Item permanece habilitado** para completar operaciones en documentos existentes (cotizaciones
ganadas, órdenes y facturas) y se **cierra la vigencia** de su precio de compra sin borrar histórico.
Si el código **reaparece** en un Excel posterior, recupera su disponibilidad comercial. El retiro ya
**no** usa `Item.disabled`, de modo que un producto retirado no bloquea la facturación de compromisos
vigentes. Los Items legacy ajenos al catálogo NCE no se tocan.

## Reporte de la sincronización

Tras un **Dry Run** o un **Aplicar catálogo**, el resultado se muestra en un diálogo nativo con un
resumen de conteos (procesados, nuevos, actualizados, retirados, reactivados, errores) y tablas
acotadas con las novedades; si hay muchos registros, se listan los primeros y se indica cuántos más
existen. El Dry Run analiza **sin** modificar datos.
