import base64
import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo.addons.payment.tests.http_common import PaymentHttpCommon
from odoo.addons.payment_sipago.controllers.main import SipagoController
from odoo.addons.payment_sipago.tests.common import SipagoCommon
from odoo.fields import Datetime
from odoo.tests import tagged
from odoo.tools import mute_logger

REQUESTS = 'odoo.addons.payment_sipago.models.payment_provider.requests'
LOGGERS = (
    'odoo.addons.payment_sipago.controllers.main',
    'odoo.addons.payment_sipago.models.payment_provider',
    'odoo.addons.payment_sipago.models.payment_transaction',
)


def _response(status_code=200, body=None):
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = body or {}
    if status_code >= 400:
        response.raise_for_status.side_effect = requests.exceptions.HTTPError()
    return response


def _jwt(claims):
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
    return f'header.{payload}.signature'


@tagged('post_install', '-at_install')
class TestSipagoApiResponses(SipagoCommon, PaymentHttpCommon):
    def setUp(self):
        super().setUp()
        self.provider.sipago_access_token = 'valid-token'
        self.provider.sipago_access_token_expiration = datetime.now() + timedelta(days=1)
        self.tx = self._create_transaction(flow='redirect', provider_reference=self.order_uuid)

    def _order(self, payments, payment=None, status='SUCCESS'):
        attributes = {'uuid': self.order_uuid, 'status': status, 'payment': payment, 'payments': payments}
        return _response(body={'data': {'attributes': attributes}})

    def _notify(self, notification_type='Payment', uuid=None):
        data = {
            'data': {
                'type': notification_type,
                'order': {'uuid': uuid or self.order_uuid, 'status': 'SUCCESS', 'source': 'api_checkout'},
                'payment': {'id': 1, 'status': 'APPROVED'},
            }
        }
        url = self._build_url(f'{SipagoController._webhook_url}/{self.tx.reference}')
        response = self._make_json_request(url, data=data)
        self.env.invalidate_all()
        return response

    # === Payment confirmation === #

    @mute_logger(*LOGGERS)
    def test_approved_payment_is_found_among_all_attempts(self):
        payments = [{'id': 1, 'status': 'APPROVED'}, {'id': 2, 'status': 'DENIED'}]
        with patch(f'{REQUESTS}.get', return_value=self._order(payments)):
            self._notify()
        self.assertEqual(self.tx.state, 'done')

    @mute_logger(*LOGGERS)
    def test_refunded_order_is_not_an_invalid_status(self):
        """A late payment notification for a refunded order leaves the transaction as it was."""
        with patch(f'{REQUESTS}.get', return_value=self._order([{'id': 1, 'status': 'REFUNDED'}])):
            self._notify()
        self.assertEqual(self.tx.state, 'draft')

    # === Webhook retries === #

    @mute_logger(*LOGGERS)
    def test_webhook_asks_for_a_retry_when_the_api_fails(self):
        failures = [
            {'side_effect': requests.exceptions.ConnectionError()},
            {'side_effect': requests.exceptions.Timeout()},
            {'return_value': _response(500)},
            {'return_value': _response(429)},
        ]
        for notification_type in ('Payment', 'Refund'):
            for failure in failures:
                with self.subTest(type=notification_type, failure=failure), patch(f'{REQUESTS}.get', **failure):
                    self.assertEqual(self._notify(notification_type).status_code, 503)
                    self.assertEqual(self.tx.state, 'draft')

    @mute_logger(*LOGGERS)
    def test_webhook_asks_for_a_retry_when_there_is_no_token(self):
        self.provider.sipago_access_token = False
        with patch(f'{REQUESTS}.post', side_effect=requests.exceptions.ConnectionError()):
            self.assertEqual(self._notify().status_code, 503)

    @mute_logger(*LOGGERS)
    def test_webhook_acknowledges_notifications_that_cannot_succeed(self):
        with patch(f'{REQUESTS}.get', return_value=_response(404)):
            self.assertEqual(self._notify().status_code, 200)
        with patch(f'{REQUESTS}.get') as get:
            self.assertEqual(self._notify(uuid='forged-uuid').status_code, 200)
            get.assert_not_called()

    # === Token === #

    def test_token_expiration_is_read_from_the_jwt(self):
        body = {'access_token': _jwt({'exp': 1900000000}), 'expires_in': 3600}
        with patch(f'{REQUESTS}.post', return_value=_response(body=body)):
            self.provider.sipago_set_JWT_token()
        self.assertEqual(
            Datetime.to_datetime(self.provider.sipago_access_token_expiration), datetime(2030, 3, 17, 17, 46, 40)
        )

    def test_token_expiration_accepts_a_duration(self):
        body = {'access_token': 'not-a-jwt', 'expires_in': 3600}
        with patch(f'{REQUESTS}.post', return_value=_response(body=body)):
            self.provider.sipago_set_JWT_token()
        self.assertFalse(self.provider.token_is_expired())
