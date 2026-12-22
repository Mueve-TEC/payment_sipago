===========================
Payment Provider: Sipago
===========================

.. |badge1| image:: https://img.shields.io/badge/maturity-Production%2FStable-green.png
    :target: https://odoo-community.org/page/development-status
    :alt: Production/Stable
.. |badge2| image:: https://img.shields.io/badge/license-AGPL--3-blue.png
    :target: https://www.gnu.org/licenses/agpl-3.0-standalone.html
    :alt: License: AGPL-3
.. |badge3| image:: https://img.shields.io/badge/github-payment__sipago-lightgray.png?logo=github
    :target: https://github.com/Mueve-TEC/payment_sipago
    :alt: Mueve

|badge1| |badge2| |badge3|

Proveedor de pagos para Odoo que integra **Sipago** para cobrar con tarjetas de
débito y crédito. El módulo agrega el proveedor *Sipago* al marco de pagos de
Odoo, redirige al cliente al checkout de Sipago y procesa las notificaciones de
pago y reembolso.

**Tabla de contenidos**

.. contents::
   :local:

Características
===============

- Proveedor *Sipago* en **Ajustes > Proveedores de pago**.
- Autenticación OAuth2 con credenciales *client credentials* y renovación
  automática del token JWT (reintento único ante un 401).
- Creación de la orden de pago en Sipago y redirección al checkout.
- URLs de retorno de éxito y de falla.
- Webhook para notificaciones de pago y de reembolso.
- Procesamiento de estados: pendiente, confirmado, expirado y fallido, con
  mensajes de error según la documentación de Sipago.
- Procesamiento de reembolsos: crea una transacción de reembolso, marca la
  original como cancelada y cancela los pedidos de venta vinculados.
- Soporte de tarjetas de débito y crédito (métodos *Card*, *Visa* y
  *Mastercard*).
- Solo pesos argentinos (ARS): el proveedor no se muestra para monedas no
  soportadas.
- Registro detallado de las requests/responses para debugging y monitoreo.

Requisitos
==========

- **Odoo**: 19.0.
- **Módulos**: ``payment`` y ``sale``.
- **Python**: ``requests``.

Instalación
===========

1. Copie el módulo ``payment_sipago`` en un directorio de addons de Odoo.
2. Reinicie el servidor.
3. Vaya a **Aplicaciones**, actualice la lista y busque **Payment Provider:
   Sipago**.
4. Haga clic en **Instalar**.

Dependencias
============

Este módulo depende de los siguientes módulos de Odoo:

- ``payment``
- ``sale``

Configuración
=============

Credenciales de Sipago
----------------------

Para obtener credenciales de desarrollo, consulte
https://docs.sipago.app/docs/api-checkout/credenciales-desarrollo.

Configuración en Odoo
---------------------

1. Ir a **Ventas > Configuración > Proveedores de pago**.
2. Seleccionar el proveedor **Sipago**.
3. Completar:

   - **Estado**: activar el proveedor.
   - **Operation Mode**: *Development* o *Production*.
   - **Client ID**: credencial *Client ID* de Sipago.
   - **Client Secret**: credencial *Client Secret* de Sipago.

El token de acceso y su vencimiento se gestionan automáticamente y solo son
visibles para usuarios administradores.

Uso
===

1. Con el proveedor activo, el cliente puede elegir **Sipago** como método de
   pago en el checkout.
2. Al confirmar, Odoo crea la orden en Sipago y redirige al cliente al checkout
   de Sipago.
3. Sipago notifica el resultado mediante la URL de retorno y el webhook.
4. Odoo actualiza la transacción y confirma el pedido cuando el pago fue
   exitoso.

Reembolsos
----------

Cuando Sipago envía una notificación de reembolso, el módulo:

1. Crea una transacción hija de tipo *refund*.
2. La marca como completada.
3. Cancela la transacción original.
4. Cancela los pedidos de venta vinculados que estén en estado *Venta* o
   *Bloqueado*.

Soporte
=======

- Documentación de Sipago: https://docs.sipago.app/

Créditos
========

Autor
-----

Este módulo fue desarrollado por:

- Mueve (https://www.mueve.org.ar/)

Mantenedores
------------

Este módulo es mantenido por:

- Mueve (https://www.mueve.org.ar/)

Programa
--------

Este módulo fue desarrollado en el marco del programa **SOL3** y de una **beca
de extensión de la Universidad Nacional de Córdoba**.

Para contribuir a este módulo, visite
https://github.com/Mueve-TEC/payment_sipago.
