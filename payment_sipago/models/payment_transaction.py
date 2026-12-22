import logging
import pprint
from urllib.parse import quote as url_quote

from werkzeug import urls

from odoo import _, api, models
from odoo.addons.payment_sipago.const import (
    CURRENCY_CODES,
    ERROR_MESSAGE_MAPPING,
    ORDER_STATUS_MAPPING,
    REFUNDED_STATUSES,
)
from odoo.addons.payment_sipago.controllers.main import SipagoController
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    def _get_specific_rendering_values(self, processing_values):
        """Override of `payment` to return Sipago-specific rendering values.

        Note: self.ensure_one() from `_get_rendering_values`.

        :param dict processing_values: The generic and specific processing values of the transaction
        :return: The dict of provider-specific processing values.
        :rtype: dict
        """
        res = super()._get_specific_rendering_values(processing_values)
        if self.provider_code != 'sipago':
            return res

        # Initiate the payment and retrieve the payment link data.
        payload = self._sipago_prepare_preference_request_payload()

        _logger.info(
            'Sending /api/v2/orders request for link creation:\n%s',
            pprint.pformat(payload),
        )

        response = self.provider_id._sipago_make_request('/api/v2/orders', payload=payload)

        # Extract UUID and store it in provider_reference
        order_uuid = response['data']['attributes']['uuid']
        self.provider_reference = order_uuid
        _logger.info('Stored Sipago order UUID %s for transaction %s', order_uuid, self.reference)

        api_url = response['data']['attributes']['links']['checkout']

        # Extract the payment link URL and embed it in the redirect form.
        rendering_values = {
            'api_url': api_url,
        }
        return rendering_values

    def _sipago_prepare_preference_request_payload(self):
        """Create the payload for the preference request based on the transaction values.

        :return: The request payload.
        :rtype: dict
        """
        base_url = self.provider_id.get_base_url()

        # Force HTTPS if HTTP
        if base_url.startswith('http://'):
            base_url = base_url.replace('http://', 'https://', 1)
            _logger.warning('Base URL was HTTP, forcing HTTPS: %s', base_url)

        sanitized_reference = url_quote(self.reference)
        webhook_url = urls.url_join(
            base_url, f'{SipagoController._webhook_url}/{sanitized_reference}'
        )  # Append the reference to identify the transaction from the webhook notification data.

        success_url = urls.url_join(
            base_url, f'{SipagoController._return_url}?ref={sanitized_reference}&status=APPROVED'
        )
        failed_url = urls.url_join(base_url, f'{SipagoController._return_url}?ref={sanitized_reference}&status=DENIED')

        amount = round(self.amount * 100)
        currency_code = CURRENCY_CODES.get(self.currency_id.name, '032')

        return {
            'data': {
                'attributes': {
                    'redirect_urls': {'success': success_url, 'failed': failed_url},
                    'webhookUrl': webhook_url,
                    'currency': currency_code,
                    'items': [
                        {
                            'id': '0',
                            'name': 'Total a pagar',
                            'unitPrice': {'currency': currency_code, 'amount': amount},
                            'quantity': 1,
                        }
                    ],
                }
            }
        }

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        """Override of `payment` to find the transaction based on Sipago data.

        :param str provider_code: The code of the provider that handled the transaction.
        :param dict notification_data: The notification data sent by the provider.
        :return: The transaction if found.
        :rtype: recordset of `payment.transaction`
        :raise ValidationError: If inconsistent data were received.
        :raise ValidationError: If the data match no transaction.
        """
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != 'sipago' or len(tx) == 1:
            return tx

        reference = notification_data.get('reference')
        if not reference:
            raise ValidationError('Sipago: ' + _('Received data with missing reference.'))

        tx = self.search([('reference', '=', reference), ('provider_code', '=', 'sipago')])
        if not tx:
            raise ValidationError('Sipago: ' + _('No transaction found matching reference %s.', reference))
        return tx

    def _process_notification_data(self, notification_data):
        """Override of `payment` to process the transaction based on Sipago data.

        Note: self.ensure_one() from `_process_notification_data`

        :param dict notification_data: The notification data sent by the provider.
        :return: None
        :raise ValidationError: If inconsistent data were received.
        """
        super()._process_notification_data(notification_data)
        if self.provider_code != 'sipago':
            return

        reference = notification_data.get('reference')
        if not reference:
            raise ValidationError('Sipago: ' + _('Processing notification data with missing payment reference.'))

        # Refund notifications are unsigned: they are only applied once the API confirms them
        if notification_data.get('notification_type') == 'Refund':
            self._sipago_process_refund(notification_data)
            return

        # Determine the UUID based on the notification source
        uuid = self._sipago_get_order_uuid(notification_data, reference)

        # Verify the notification data
        verified_order_data = self._sipago_fetch_order_data(uuid, reference)

        # Extract and validate order status
        order_status = verified_order_data.get('status')
        if not order_status:
            raise ValidationError(
                'Sipago: ' + _('Received data with missing order status for transaction %s.', reference)
            )

        # Extract and validate payment status
        payment_status, payment_error = self._sipago_extract_payment_info(verified_order_data, reference)

        # Process transaction based on status
        self._sipago_handle_transaction_status(order_status, payment_status, payment_error, reference, uuid)

    def _sipago_process_refund(self, notification_data):
        """Cancel the transaction and its orders if the API confirms the refund.

        :param dict notification_data: The refund notification data.
        :return: None
        :raise ValidationError: If the order UUID does not match or the API cannot be reached.
        """
        # The UUID is compared whatever the `source`, which comes from the notification itself.
        uuid = notification_data.get('order_uuid')
        if not uuid or uuid != self.provider_reference:
            raise ValidationError(
                'Sipago: ' + _('Received notification with mismatched order UUID for transaction %s.', self.reference)
            )

        order_data = self._sipago_fetch_order_data(uuid, self.reference)
        payments = [p for p in [order_data.get('payment'), *(order_data.get('payments') or [])] if p]
        refunded_payment = next((p for p in payments if p.get('status') in REFUNDED_STATUSES), None)
        if not refunded_payment and order_data.get('status') not in REFUNDED_STATUSES:
            self._sipago_flag_unconfirmed_refund()
            return

        payment = refunded_payment or order_data.get('payment') or {}
        refund_reference = payment.get('reference_number') or uuid
        refund_tx = self._sipago_create_refund(refund_reference)
        refund_tx._set_done('Sipago: ' + _('Refund confirmed by Sipago.'))
        if self.state != 'cancel':
            self._set_canceled('Sipago: ' + _('Transaction was refunded.'))
        self._sipago_cancel_linked_orders_on_refund()
        self.env.ref('payment.cron_post_process_payment_tx')._trigger()

    def _sipago_flag_unconfirmed_refund(self):
        """Leave a note on the linked orders so that a person checks the refund in Sipago."""
        _logger.warning(
            'Sipago API does not confirm the refund notified for transaction %s. Nothing was canceled.',
            self.reference,
        )
        for order in self.sale_order_ids.sudo():
            order.message_post(
                body='Sipago: '
                + _(
                    'A refund was notified for transaction %s, but the API does not confirm it. Nothing was'
                    ' canceled: check the payment in Sipago.',
                    self.reference,
                )
            )

    def _sipago_create_refund(self, refund_reference):
        """Create or find the refund transaction of a full refund.

        :param str refund_reference: The reference of the refunded payment, as returned by the API.
        :return: The refund transaction.
        :rtype: recordset of `payment.transaction`
        """
        existing_refund = self.env['payment.transaction'].search(
            [('source_transaction_id', '=', self.id), ('operation', '=', 'refund')],
            limit=1,
        )
        if existing_refund:
            _logger.info(
                'Found existing refund transaction %s for original %s', existing_refund.reference, self.reference
            )
            return existing_refund

        refund_tx = self._create_refund_transaction()
        refund_tx.provider_reference = str(refund_reference)
        _logger.info(
            'Created refund transaction %s for original transaction %s (ref: %s)',
            refund_tx.reference,
            self.reference,
            refund_reference,
        )
        return refund_tx

    def _sipago_cancel_linked_orders_on_refund(self):
        """Cancel the sale orders linked to this transaction when a refund is received."""
        for order in self.sale_order_ids.sudo().filtered(lambda so: so.state in ('sale', 'done')):
            _logger.info(
                'Canceling sale order %s due to refund of transaction %s',
                order.name,
                self.reference,
            )
            order.sudo()._action_cancel()
        # Write the pending values with these permissions: otherwise they are flushed when the request
        # ends, as the public user, who cannot read order lines.
        self.env.flush_all()

    def _sipago_get_order_uuid(self, notification_data, reference):
        """Extract the order UUID from notification data.

        :param dict notification_data: The notification data sent by the provider.
        :param str reference: The transaction reference.
        :return: The order UUID.
        :rtype: str
        :raise ValidationError: If UUID cannot be determined.
        """
        source = notification_data.get('source')

        if source == 'return_url':
            url_status = notification_data.get('payment_status')
            _logger.info('Processing Sipago return URL data for transaction %s with status %s', reference, url_status)
            uuid = self.provider_reference
        elif source:
            uuid = notification_data.get('order_uuid')
            if uuid != self.provider_reference:
                _logger.warning(
                    'Webhook UUID mismatch for transaction %s: got %s, expected %s. Ignoring.',
                    reference,
                    uuid,
                    self.provider_reference,
                )
                raise ValidationError(
                    'Sipago: ' + _('Received notification with mismatched order UUID for transaction %s.', reference)
                )
        else:
            raise ValidationError(
                'Sipago: ' + _('Could not determine the sipago payment uuid for transaction %s.', reference)
            )

        if not uuid:
            raise ValidationError('Sipago: ' + _('Missing order UUID for transaction %s.', reference))

        return uuid

    def _sipago_fetch_order_data(self, uuid, reference):
        """Fetch and verify order data from Sipago API.

        :param str uuid: The order UUID.
        :param str reference: The transaction reference.
        :return: The verified order data.
        :rtype: dict
        """
        verified_order_data = self.provider_id._sipago_make_request(f'/api/v2/orders/{uuid}', method='GET')['data'][
            'attributes'
        ]

        _logger.info(
            'Verified Sipago payment data for transaction %s:\n%s', reference, pprint.pformat(verified_order_data)
        )

        return verified_order_data

    def _sipago_extract_payment_info(self, verified_order_data, reference):
        """Extract payment status and error information from order data.

        :param dict verified_order_data: The verified order data from Sipago.
        :param str reference: The transaction reference.
        :return: Tuple of (payment_status, payment_error)
        :rtype: tuple
        :raise ValidationError: If payment status is missing.
        """
        payment_data = verified_order_data.get('payment') or {}
        payments = verified_order_data.get('payments') or []
        statuses = [p.get('status') for p in [payment_data, *payments] if p]

        # `payment` can be null and the attempts come in no guaranteed order: an approved (or refunded)
        # payment prevails over the rejected attempts.
        for status in ('APPROVED', *REFUNDED_STATUSES):
            if status in statuses:
                return status, None

        payment_error = None
        if payment_data:
            payment_status = payment_data.get('status')
        elif payments:
            _logger.warning(
                'No payment data found for transaction %s, but found failed payments: %s',
                reference,
                pprint.pformat(payments),
            )
            last_payment = payments[-1]
            payment_status = last_payment.get('status')
            payment_error = last_payment.get('error', {})
        else:
            payment_status = None

        if not payment_status:
            raise ValidationError(
                'Sipago: ' + _('Received data with missing payment status for transaction %s.', reference)
            )

        return payment_status, payment_error

    def _sipago_handle_transaction_status(self, order_status, payment_status, payment_error, reference, uuid):
        """Handle transaction state based on order and payment status.

        :param str order_status: The order status from Sipago.
        :param str payment_status: The payment status.
        :param dict payment_error: Payment error information (if any).
        :param str reference: The transaction reference.
        :param str uuid: The order UUID.
        :return: None
        """
        if order_status in REFUNDED_STATUSES or payment_status in REFUNDED_STATUSES:
            # Refunds are applied by their own notification, see `_sipago_process_refund`.
            _logger.info('Transaction %s is refunded in Sipago, no state change from this notification.', reference)

        elif order_status in ORDER_STATUS_MAPPING['pending']:
            if payment_status == 'DENIED' and payment_error:
                _logger.info(
                    'Payment was denied for transaction %s: %s - %s',
                    reference,
                    payment_error.get('description'),
                    payment_error.get('message'),
                )
            self._set_pending()

        elif order_status in ORDER_STATUS_MAPPING['done'] and payment_status == 'APPROVED':
            if self.state != 'done':
                self._set_done()
            else:
                _logger.info('Transaction %s is already done, no state change needed.', reference)
        elif order_status in ORDER_STATUS_MAPPING['canceled']:
            self._set_canceled()

        elif order_status in ORDER_STATUS_MAPPING['error']:
            _logger.warning(
                'Received data for transaction with reference %s and status %s and sipago uuid %s',
                reference,
                order_status,
                uuid,
            )
            error_message = self._sipago_get_error_msg(order_status)
            self._set_error('Sipago: ' + _('Received data with error status: %s. %s', order_status, error_message))

        else:  # Classify unsupported order status as the `error` tx state
            _logger.warning(
                'Received data for transaction with reference %s with invalid order status: %s.',
                reference,
                order_status,
            )
            self._set_error('Sipago: ' + _('Received data with invalid status: %s', order_status))

    @api.model
    def _sipago_get_error_msg(self, status_detail):
        """Return the error message corresponding to the payment status.

        :param str status_detail: The status details sent by the provider.
        :return: The error message.
        :rtype: str
        """
        return 'Sipago: ' + ERROR_MESSAGE_MAPPING.get(status_detail, ERROR_MESSAGE_MAPPING['default'])
