# Cotizador Microsoft — agregar licencias a una Quotation

Esta guía describe cómo agregar licencias del catálogo Microsoft a una cotización usando el
**Cotizador Microsoft**. Las licencias deben estar previamente cargadas (ver
[Catálogo Microsoft](catalogo-microsoft.md)); el cotizador solo selecciona ofertas existentes,
no crea Items ni modifica el catálogo.

## Dónde aparece

En una **Quotation guardada y en estado Borrador**, aparece el botón **Cotizador Microsoft**.
No aparece en cotizaciones nuevas sin guardar ni en cotizaciones ya enviadas/aprobadas.

## Seleccionar la licencia

Al abrir el cotizador se resuelve la oferta paso a paso:

`Producto → SKU → Compromiso → Facturación → Segmento`

- Cuando una dimensión tiene una sola opción posible, se **autoselecciona**.
- Solo se piden las decisiones **ambiguas** (con varias opciones).
- Puede **cambiarse una decisión anterior**; las posteriores se recalculan automáticamente.
- Las licencias de prueba se muestran como **"Prueba 1 mes"** (sin fila de facturación).

Cuando queda **una sola oferta**, se habilitan la cantidad, el margen y el resumen
(Costo / Precio / Importe en formato moneda).

> **Moneda predeterminada.** Al abrir el cotizador en una cotización **nueva y sin líneas**, se aplica
> la moneda predeterminada configurada en *Microsoft Catalog Sync* (por defecto **USD**, la moneda del
> ~98.7% del licenciamiento NCE). Puedes cambiarla con el **campo de moneda nativo** de la cotización;
> no se modifica la moneda de cotizaciones existentes ni de líneas ya capturadas.
>
> **Ofertas retiradas.** Una oferta retirada del catálogo no aparece en el selector y no puede agregarse
> a una cotización; los compromisos existentes con esa oferta se siguen facturando normalmente.

## Dos destinos (excluyentes por acción)

### Agregar a cotización
La licencia se **vende** al cliente: se agrega como línea normal de la cotización
(`Quotation Item`) con la cantidad indicada y el precio de venta (calculado con el margen).

> **Duración del contrato (meses).** El diálogo incluye el campo **"Duración del contrato (meses)"**, que
> fija la duración contractual del licenciamiento **independiente del compromiso propio del SKU** (p. ej. un
> SKU anual P1Y contratado por 36 meses = 3 renovaciones anuales). Viene **precargado con el término del
> SKU** (comportamiento por defecto sin cambios); si lo ajustas, el **precio contractual** y el **número de
> ciclos de facturación** se escalan a esa duración, y la línea conserva su duración individual (se refleja
> en el calendario económico de la propuesta). El resumen muestra la **duración** y los **ciclos de facturación** resultantes.

> **Proveedor alternativo (incremento de costo).** Si la licencia se surte con el **proveedor
> alternativo** (costo superior), marca la casilla **"Proveedor alternativo"** en el renglón y ajusta el
> **"Incremento %"** (viene con el valor predeterminado configurado en *Microsoft Catalog Sync*, editable
> por licencia). El incremento se aplica sobre el **costo original del catálogo** (no se acumula) y afecta
> tanto el **precio de venta** como la **rentabilidad** (costo congelado de la línea). El costo ajustado
> **se conserva** al guardar, versionar, formalizar y generar PDF/reportes; **solo** la acción
> *Sincronizar alcance desde catálogo* marcando **"Costos externos"** lo devuelve al costo vigente del
> catálogo. El resumen muestra el **costo catálogo**, el **incremento** y el **costo unitario ajustado**.
> La casilla está **desmarcada por defecto** y solo aplica al destino "Agregar a cotización".

### Agregar como costo
La licencia es un **insumo** para prestar el servicio y **no** debe aparecer como línea comercial:
se agrega a la tabla de **Items requeridos** de la propuesta (Item + cantidad). El costo y su
efecto en el análisis económico los calcula la propia propuesta.

> Cada botón agrega la licencia a **un solo** destino. Si una misma licencia se necesita como
> venta y como costo, se ejecutan las dos acciones por separado.

## Notas

- El cotizador **no** crea Items nuevos ni modifica precios/costos del catálogo.
- "Agregar como costo" requiere que la cotización sea una propuesta con tabla de Items requeridos;
  si no lo es, la acción se detiene con un mensaje claro.
