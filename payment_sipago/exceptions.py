from odoo.exceptions import ValidationError


class SipagoUnavailableError(ValidationError):
    """Sipago could not answer. The same request may succeed later."""
