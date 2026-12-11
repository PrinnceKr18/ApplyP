"""The permit to press one final submit button.

``actions.press_submit`` accepts nothing else, and only SubmissionGuard
(``app.services.submission.redeem``) issues one: after it has redeemed the user's single-use
approval token and checked that the form, filled again, hashes to exactly what the user
approved. A permit works once, for that hash only.
"""

import uuid

_SEAL = object()


class PermitError(Exception):
    pass


class SubmitPermit:
    __slots__ = ("approval_id", "payload_hash", "_used")

    def __init__(self, approval_id: uuid.UUID, payload_hash: str, seal: object) -> None:
        if seal is not _SEAL:
            raise PermitError("Only SubmissionGuard issues submit permits.")
        self.approval_id = approval_id
        self.payload_hash = payload_hash
        self._used = False

    def consume(self, payload_hash: str) -> None:
        if self._used:
            raise PermitError("This permit was already used.")
        if payload_hash != self.payload_hash:
            raise PermitError("The form changed since it was approved.")
        self._used = True


def _issue(approval_id: uuid.UUID, payload_hash: str) -> SubmitPermit:
    """For SubmissionGuard only."""
    return SubmitPermit(approval_id, payload_hash, _SEAL)
