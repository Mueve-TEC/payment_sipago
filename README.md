# payment_sipago

Proveedor de pagos para Odoo que integra **Sipago** para cobrar con tarjetas de
débito y crédito. Desarrollado y mantenido por
[Mueve](https://www.mueve.org.ar/).

## Descripción

El módulo agrega el proveedor *Sipago* al marco de pagos de Odoo, redirige al
cliente al checkout de Sipago y procesa las notificaciones de pago y de
reembolso. Fue desarrollado en el marco del programa SOL3 y de una beca de
extensión de la Universidad Nacional de Córdoba.

## Características

- Autenticación OAuth2 con renovación automática del token JWT.
- Creación de la orden de pago y redirección al checkout de Sipago.
- URLs de retorno de éxito y de falla.
- Webhook para notificaciones de pago y de reembolso.
- Procesamiento de reembolsos: crea la transacción de reembolso, cancela la
  original y cancela los pedidos de venta vinculados.
- Soporte de tarjetas de débito y crédito (Card, Visa y Mastercard).
- Solo pesos argentinos (ARS).

## Requisitos

- **Odoo**: 19.0.
- **Módulos**: `payment` y `sale`.
- **Python**: `requests`.

## Instalación

1. Clonar el repositorio:

   ```bash
   git clone git@github.com:Mueve-TEC/payment_sipago.git
   cd payment_sipago
   ```

2. Copiar el módulo a la instalación de Odoo:

   ```bash
   cp -r payment_sipago /ruta/a/tu/odoo/addons/
   ```

3. Actualizar la lista de módulos en Odoo:
   - Ir a **Aplicaciones** → **Actualizar lista de aplicaciones**.
   - Buscar "Payment Provider: Sipago".
   - Instalar el módulo.

## Configuración

### Credenciales de Sipago

Para obtener credenciales de desarrollo, consultar:
<https://docs.sipago.app/docs/api-checkout/credenciales-desarrollo>.

### Configuración en Odoo

1. Ir a **Ventas → Configuración → Proveedores de pago**.
2. Seleccionar el proveedor **Sipago**.
3. Configurar los siguientes campos:

| Campo | Descripción |
|-------|-------------|
| **Estado** | Activar el proveedor |
| **Operation Mode** | Development/Production |
| **Client ID** | Credencial Client ID de Sipago |
| **Client Secret** | Credencial Client Secret de Sipago |

## Uso

1. El cliente elige **Sipago** como método de pago en el checkout.
2. Odoo crea la orden en Sipago y redirige al cliente al checkout.
3. Sipago notifica el resultado mediante la URL de retorno y el webhook.
4. Odoo actualiza la transacción y confirma el pedido cuando el pago fue
   exitoso.

## Soporte

- **Documentación Sipago**: <https://docs.sipago.app/>

## Licencia

AGPL-3.

## Autores

- [Mueve](https://www.mueve.org.ar/)
