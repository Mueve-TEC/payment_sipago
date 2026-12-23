from unittest.mock import patch

from odoo import Command
from odoo.addons.payment.tests.http_common import PaymentHttpCommon
from odoo.addons.payment_sipago.controllers.main import SipagoController
from odoo.addons.payment_sipago.exceptions import SipagoUnavailableError
from odoo.addons.payment_sipago.tests.common import SipagoCommon
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

MAKE_REQUEST = 'odoo.addons.payment_sipago.models.payment_provider.PaymentProvider._sipago_make_request'


@tagged('post_install', '-at_install')
class TestSipagoRefunds(SipagoCommon, PaymentHttpCommon):
    """Refund notifications received on the public webhook."""

    def setUp(self):
        super().setUp()
        product = self.env['product.product'].create({'name': 'Test service', 'type': 'service'})
        self.order = self.env['sale.order'].create(
            {
                'partner_id': self.partner.id,
                'order_line': [Command.create({'product_id': product.id, 'price_unit': 100.0})],
            }
        )
        self.order.action_confirm()
        self.tx = self._create_transaction(
            flow='redirect',
            provider_reference=self.order_uuid,
            state='done',
            sale_order_ids=[Command.set(self.order.ids)],
        )

    def _api_response(self, order_status='SUCCESS', payment_status='APPROVED'):
        payment = {'id': 123, 'reference_number': 'api-ref-001', 'status': payment_status}
        return {
            'data': {
                'attributes': {
                    'uuid': self.order_uuid,
                    'status': order_status,
                    'payment': payment,
                    'payments': [payment],
                }
            }
        }

    def _post_refund(self, uuid=None, source='api_checkout', ref_number='webhook-ref-001'):
        order = {'status': 'SUCCESS', 'source': source}
        if uuid:
            order['uuid'] = uuid
        data = {
            'data': {
                'type': 'Refund',
                'order': order,
                'payment': {'id': 123, 'status': 'APPROVED', 'refNumber': ref_number},
            }
        }
        url = self._build_url(f'{SipagoController._webhook_url}/{self.tx.reference}')
        response = self._make_json_request(url, data=data)
        self.env.invalidate_all()
        return response

    def _refund_txs(self):
        return self.env['payment.transaction'].search([('source_transaction_id', '=', self.tx.id)])

    def _assert_not_refunded(self):
        self.assertEqual(self.tx.state, 'done')
        self.assertEqual(self.order.state, 'sale')
        self.assertFalse(self._refund_txs())

    @mute_logger('odoo.addons.payment_sipago.controllers.main', 'odoo.addons.payment_sipago.models.payment_transaction')
    def test_forged_refund_without_matching_uuid_is_ignored(self):
        """Knowing the reference is not enough to cancel an order."""
        for uuid, source in [(None, 'api_checkout'), ('forged-uuid', 'api_checkout'), (None, 'return_url')]:
            with self.subTest(uuid=uuid, source=source), patch(MAKE_REQUEST) as make_request:
                self._post_refund(uuid=uuid, source=source)
                make_request.assert_not_called()
                self._assert_not_refunded()

    @mute_logger('odoo.addons.payment_sipago.controllers.main', 'odoo.addons.payment_sipago.models.payment_transaction')
    def test_refund_not_confirmed_by_api_is_ignored(self):
        """A valid UUID is not enough: the API has to report the order or payment as refunded."""
        for order_status, payment_status in [
            ('SUCCESS', 'APPROVED'),
            ('PENDING', 'DENIED'),
            ('SUCCESS', 'PARTIALLY_REFUNDED'),
        ]:
            response = self._api_response(order_status, payment_status)
            with (
                self.subTest(order=order_status, payment=payment_status),
                patch(MAKE_REQUEST, return_value=response) as make_request,
            ):
                self._post_refund(uuid=self.order_uuid)
                make_request.assert_called_once()
                self._assert_not_refunded()
        self.assertTrue(
            self.order.message_ids.filtered(lambda m: 'Sipago' in (m.body or '')),
            'The unconfirmed refund must be flagged on the order for manual review.',
        )

    @mute_logger('odoo.addons.payment_sipago.controllers.main', 'odoo.addons.payment_sipago.models.payment_transaction')
    def test_refund_is_ignored_when_api_rejects_the_request(self):
        """A request that cannot succeed is acknowledged, so Sipago does not send it again."""
        with patch(MAKE_REQUEST, side_effect=ValidationError('Bad request')):
            response = self._post_refund(uuid=self.order_uuid)
        self.assertEqual(response.status_code, 200)
        self._assert_not_refunded()

    @mute_logger('odoo.addons.payment_sipago.controllers.main', 'odoo.addons.payment_sipago.models.payment_transaction')
    def test_refund_asks_for_a_retry_when_api_is_unavailable(self):
        """Nothing is applied and Sipago is asked to send the notification again."""
        with patch(MAKE_REQUEST, side_effect=SipagoUnavailableError('API down')):
            response = self._post_refund(uuid=self.order_uuid)
        self.assertEqual(response.status_code, 503)
        self._assert_not_refunded()

    def test_refund_confirmed_by_api_cancels_order(self):
        for response in [self._api_response('REFUNDED'), self._api_response('SUCCESS', 'REFUNDED')]:
            with patch(MAKE_REQUEST, return_value=response):
                self._post_refund(uuid=self.order_uuid)

            self.assertEqual(self.tx.state, 'cancel')
            self.assertEqual(self.order.state, 'cancel')
            refund_tx = self._refund_txs()
            self.assertEqual(len(refund_tx), 1)
            self.assertEqual(refund_tx.operation, 'refund')
            self.assertEqual(refund_tx.state, 'done')
            self.assertEqual(refund_tx.amount, -self.tx.amount)
            self.assertEqual(refund_tx.provider_reference, 'api-ref-001')

    def test_refund_as_reported_by_the_api_cancels_order(self):
        """Response observed in production after a full refund."""
        response = self._api_response()
        attributes = response['data']['attributes']
        attributes['payment'] = None
        attributes['payments'] = [dict(attributes['payments'][0], status='REFUNDED', isRefunded=False)]
        with patch(MAKE_REQUEST, return_value=response):
            self._post_refund(uuid=self.order_uuid)

        self.assertEqual(self.tx.state, 'cancel')
        self.assertEqual(self.order.state, 'cancel')
        self.assertEqual(self._refund_txs().provider_reference, 'api-ref-001')

    def test_replayed_refund_does_not_duplicate_refund_transaction(self):
        """The notification's reference number cannot be used to create extra refunds."""
        with patch(MAKE_REQUEST, return_value=self._api_response('REFUNDED')):
            self._post_refund(uuid=self.order_uuid, ref_number='webhook-ref-001')
            self._post_refund(uuid=self.order_uuid, ref_number='webhook-ref-002')
        self.assertEqual(len(self._refund_txs()), 1)
