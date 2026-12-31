# SPDX-License-Identifier: LicenseRef-KPL-1
# -*- coding: utf-8 -*-
"""Shared non-persistent naming policy. Never rename technical identifiers.

Hosted in ``kornte_engine`` (the single compulsory dependency for KPL-1 premium
applications) so individual apps never need a hard dependency on
``kornte_admin`` solely to compute human-readable display names.
"""
import re
from kornte import _, fields
from kornte.exceptions import AccessError, MissingError

TECHNICAL = re.compile(
    r'^(?:model\.)?(?:kornte|stock|account|hr|res|ir|mrp|event|membership|marketing|korntecare)\.[a-z][a-z0-9_.]*(?:[, (].*)?$'
)
TEMPORARY = re.compile(r'NewId(?:_|\b)|<NewId', re.I)
PLACEHOLDERS = {'false', 'none', 'undefined', 'null', 'new', '/'}
TEXT_FIELDS = (
    'name', 'display_label', 'reference', 'code', 'number', 'title',
    'label', 'subject', 'short_name', 'batch_number', 'receipt_number',
    'activity', 'description',
)
RELATION_FIELDS = (
    'partner_id', 'patient_id', 'customer_id', 'guest_id', 'student_id',
    'employee_id', 'product_id', 'project_id', 'itp_id', 'order_id',
    'booking_id', 'contract_id', 'campaign_id',
)
DATE_FIELDS = ('date', 'start_date', 'scheduled_date', 'period_date', 'create_date')


def valid_label(value, model=None):
    if not isinstance(value, str):
        return False
    value = value.strip()
    if (
        not value
        or value.lower() in PLACEHOLDERS
        or value.isdecimal()
        or re.fullmatch(r'#\d+', value)
        or TEMPORARY.search(value)
    ):
        return False
    if value == model or TECHNICAL.fullmatch(value):
        return False
    return True


def business_description(record):
    descriptions = {'stock.move.line': 'Stock Movement Line', 'stock.quant': 'Stock Balance'}
    description = descriptions.get(record._name, record._description)
    if not valid_label(description, record._name):
        return _('Record')
    return record.env._(description)


def business_display_name(record, relation_depth=True):
    """Build a readable label under the caller's actual ACL/field permissions."""
    record.ensure_one()
    order = getattr(record, '_kornte_name_order', TEXT_FIELDS)
    for name in dict.fromkeys(tuple(order) + TEXT_FIELDS):
        field = record._fields.get(name)
        if not field or field.type not in ('char', 'text') or name in ('note', 'notes'):
            continue
        try:
            value = record[name]
        except (AccessError, MissingError):
            continue
        if isinstance(value, str) and value.strip().isdecimal():
            return value.strip()
        if valid_label(value, record._name):
            return value.strip()
    relation = ''
    if relation_depth:
        for name in getattr(record, '_kornte_relation_order', RELATION_FIELDS):
            field = record._fields.get(name)
            if not field or field.type != 'many2one' or field.comodel_name == record._name:
                continue
            try:
                related = record[name]
                if related and related._rec_name:
                    value = related[related._rec_name]
                    if valid_label(value, related._name):
                        relation = value.strip()
                        break
            except (AccessError, MissingError):
                continue
    date = ''
    for name in getattr(record, '_kornte_date_order', DATE_FIELDS):
        field = record._fields.get(name)
        if not field or field.type not in ('date', 'datetime'):
            continue
        try:
            value = record[name]
        except (AccessError, MissingError):
            continue
        if value:
            date = fields.Date.to_string(value) if field.type == 'date' else fields.Datetime.to_string(value)[:16]
            break
    what = business_description(record)
    if relation:
        return record.env._('%(what)s — %(relation)s', what=what, relation=relation)
    if date:
        return record.env._('%(what)s — %(date)s', what=what, date=date)
    return (
        record.env._('New %(what)s', what=what)
        if not record._origin.id
        else record.env._('%(what)s (unnamed)', what=what)
    )


def compute_business_display_names(records):
    for record in records:
        record.display_name = business_display_name(record)


def document_filename(record, title=None, extension=None):
    """Non-persistent download name; never read ids or bypass source access."""
    record.ensure_one()
    reference = record.display_name
    if not valid_label(reference, record._name):
        reference = business_display_name(record)
    if title and not valid_label(title):
        raise ValueError('Document title must be a business label')

    def clean(value):
        value = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', ' ', value)
        value = re.sub(r'\s+', ' ', value).strip(' .')
        return value

    parts = [clean(value) for value in (title, reference) if value]
    stem = ' - '.join(value for value in parts if value)[:180].rstrip(' .')
    if not stem:
        stem = clean(business_description(record))
    if extension:
        extension = extension.lstrip('.')
        if not re.fullmatch(r'[a-zA-Z0-9]{1,10}', extension):
            raise ValueError('Unsupported document extension')
        return '%s.%s' % (stem, extension.lower())
    return stem
