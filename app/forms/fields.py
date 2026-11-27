from wtforms import SelectField

from app.utils.tenant import tenant_filter


def _coerce_int_or_none(value):
    if value in (None, '', 0, '0'):
        return None
    return int(value)


class LookupSelectField(SelectField):
    """SelectField backed by /lookup/<kind> remote search.

    Skips WTForms static choice-list validation (validate_choice=False) so
    routes do not have to preload entire tables into .choices. Routes must
    verify submitted IDs against active, tenant-scoped queries.
    """

    def __init__(self, label=None, validators=None, coerce=_coerce_int_or_none, **kwargs):
        kwargs.setdefault('validate_choice', False)
        kwargs.setdefault('choices', [('', '')])
        super().__init__(label=label, validators=validators, coerce=coerce, **kwargs)

    def process_formdata(self, valuelist):
        if valuelist:
            raw = (valuelist[0] or '').strip()
            if raw == '' or raw == '0':
                self.data = None
                return
        super().process_formdata(valuelist)

    def pre_validate(self, form):
        # Intentionally skip static choices check; verified in route via tenant_filter.
        return


def hydrate_lookup_choice(field, model, label_fn, selected_id=None):
    """Populate a LookupSelectField with only the currently selected item."""
    target_id = selected_id if selected_id is not None else field.data
    choices = [('', '')]
    if target_id:
        try:
            obj_id = int(target_id)
        except (TypeError, ValueError):
            obj_id = None
        if obj_id:
            obj = tenant_filter(model.query_active(), model).filter(model.id == obj_id).first()
            if obj is not None:
                choices.append((obj.id, label_fn(obj)))
    field.choices = choices


def resolve_tenant_record(model, record_id):
    """Return an active, tenant-scoped record for record_id, or None if invalid/foreign."""
    if not record_id:
        return None
    try:
        obj_id = int(record_id)
    except (TypeError, ValueError):
        return None
    if obj_id <= 0:
        return None
    return tenant_filter(model.query_active(), model).filter(model.id == obj_id).first()
