"""Small database helpers."""
from extensions import db


def get_by_id(model, pk):
    """Primary-key lookup that returns None for a missing id, including None.

    Replaces the legacy `Model.query.get(pk)`. `db.session.get(Model, None)`
    returns None too, but emits a warning that it may raise in a future release,
    and callers here routinely pass an id that may be absent (a JWT's "sub"
    claim, a nullable foreign key). Guarding once keeps that behaviour without
    each call site remembering to.
    """
    return db.session.get(model, pk) if pk is not None else None
