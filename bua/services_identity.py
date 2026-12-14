"""
bua/services_identity.py

Phase 6 Extension (Stage 1): Business Unit Identity (BUN), Reusable Address Setup,
Payment Terms / Method master data, and dedicated Group Renaming services.
"""
from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from audit.models import AuditEvent

from .models import (
    AddressDesignation,
    AddressRecord,
    AuditEntityType,
    BusinessUnit,
    BusinessUnitAddressLink,
    BusinessUnitGroup,
    BusinessUnitNameConfig,
    Domain,
    PaymentMethod,
    PaymentTermsGroup,
    default_short_heading,
)
from .services import ConflictError, _ensure_domain_admin_access, record_bua_audit


def get_or_create_bu_name_config(bu: BusinessUnit) -> BusinessUnitNameConfig:
    """Return existing BusinessUnitNameConfig or initialize one aligned with BU identity."""
    bun, _ = BusinessUnitNameConfig.objects.select_related(
        "payment_terms_group",
        "invoice_address",
        "preferred_payment_method",
        "payment_receipt_method",
    ).get_or_create(
        business_unit=bu,
        defaults={
            "domain": bu.domain,
            "short_heading": default_short_heading(bu.description or bu.name),
        },
    )
    return bun


def _address_snapshot(addr: AddressRecord) -> dict:
    return {
        "id": str(addr.id),
        "address_code": addr.address_code,
        "description": addr.description,
        "contact_name": addr.contact_name,
        "line_1": addr.line_1,
        "line_2": addr.line_2,
        "line_3": addr.line_3,
        "city": addr.city,
        "state_county": addr.state_county,
        "postal_code": addr.postal_code,
        "country": addr.country,
        "telephone": addr.telephone,
        "alt_telephone": addr.alt_telephone,
        "email": addr.email,
        "is_active": addr.is_active,
    }


def _bun_and_links_snapshot(bu: BusinessUnit, bun: BusinessUnitNameConfig) -> dict:
    links = {
        link.designation: link.address.address_code
        for link in BusinessUnitAddressLink.objects.filter(business_unit=bu).select_related("address")
    }
    return {
        "name": bu.name,
        "description": bu.description,
        "lookup_code": bun.lookup_code,
        "short_heading": bun.short_heading,
        "payment_terms_group_code": bun.payment_terms_group.code if bun.payment_terms_group_id else "",
        "email": bun.email,
        "invoice_address_code": bun.invoice_address.address_code if bun.invoice_address_id else "",
        "web_url": bun.web_url,
        "preferred_payment_method_code": (
            bun.preferred_payment_method.code if bun.preferred_payment_method_id else ""
        ),
        "payment_receipt_method_code": (
            bun.payment_receipt_method.code if bun.payment_receipt_method_id else ""
        ),
        "address_links": links,
    }


# ── Reusable Master Data: Payment Terms Groups & Payment Methods ──────────────


@transaction.atomic
def save_payment_terms_group(
    *,
    domain: Domain,
    actor,
    data: dict,
    instance: PaymentTermsGroup | None = None,
    comment: str = "",
    request=None,
) -> PaymentTermsGroup:
    _ensure_domain_admin_access(actor, domain)
    is_create = instance is None
    if instance is not None:
        if instance.domain_id != domain.id:
            raise PermissionDenied("Payment Terms Group belongs to a different organization Domain.")
        obj = PaymentTermsGroup.objects.select_for_update().get(pk=instance.pk)
        prev = {"code": obj.code, "name": obj.name, "net_days": obj.net_days, "is_active": obj.is_active}
    else:
        obj = PaymentTermsGroup(domain=domain)
        prev = {}

    if "code" in data:
        new_code = (data["code"] or "").strip().upper()
        if not new_code:
            raise ValidationError({"code": "Payment Terms Group code is required."})
        if (
            PaymentTermsGroup.objects.filter(domain=domain, code=new_code)
            .exclude(pk=obj.pk)
            .exists()
        ):
            raise ConflictError(f"Payment Terms Group code '{new_code}' already exists in this Domain.")
        obj.code = new_code

    for fld in ("name", "net_days", "description", "is_active"):
        if fld in data:
            setattr(obj, fld, data[fld])

    obj.full_clean()
    obj.save()

    action_code = "CREATE_PAY_TERMS" if is_create else "AMEND_PAY_TERMS"
    record_bua_audit(
        entity_type=AuditEntityType.PAYMENT_TERMS,
        entity_id=str(obj.id),
        entity_code=obj.code,
        action_code=action_code,
        action_description=f"{'Created' if is_create else 'Updated'} Payment Terms Group {obj.code}",
        operator=actor,
        domain=domain,
        previous_values=prev,
        new_values={"code": obj.code, "name": obj.name, "net_days": obj.net_days, "is_active": obj.is_active},
        comment=comment or f"{'Created' if is_create else 'Updated'} Payment Terms Group {obj.code}",
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return obj


@transaction.atomic
def save_payment_method(
    *,
    domain: Domain,
    actor,
    data: dict,
    instance: PaymentMethod | None = None,
    comment: str = "",
    request=None,
) -> PaymentMethod:
    _ensure_domain_admin_access(actor, domain)
    is_create = instance is None
    if instance is not None:
        if instance.domain_id != domain.id:
            raise PermissionDenied("Payment Method belongs to a different organization Domain.")
        obj = PaymentMethod.objects.select_for_update().get(pk=instance.pk)
        prev = {"code": obj.code, "name": obj.name, "direction": obj.direction, "is_active": obj.is_active}
    else:
        obj = PaymentMethod(domain=domain)
        prev = {}

    if "code" in data:
        new_code = (data["code"] or "").strip().upper()
        if not new_code:
            raise ValidationError({"code": "Payment Method code is required."})
        if (
            PaymentMethod.objects.filter(domain=domain, code=new_code)
            .exclude(pk=obj.pk)
            .exists()
        ):
            raise ConflictError(f"Payment Method code '{new_code}' already exists in this Domain.")
        obj.code = new_code

    for fld in ("name", "direction", "description", "is_active"):
        if fld in data:
            setattr(obj, fld, data[fld])

    obj.full_clean()
    obj.save()

    action_code = "CREATE_PAY_METHOD" if is_create else "AMEND_PAY_METHOD"
    record_bua_audit(
        entity_type=AuditEntityType.PAYMENT_METHOD,
        entity_id=str(obj.id),
        entity_code=obj.code,
        action_code=action_code,
        action_description=f"{'Created' if is_create else 'Updated'} Payment Method {obj.code}",
        operator=actor,
        domain=domain,
        previous_values=prev,
        new_values={"code": obj.code, "name": obj.name, "direction": obj.direction, "is_active": obj.is_active},
        comment=comment or f"{'Created' if is_create else 'Updated'} Payment Method {obj.code}",
        request=request,
        central_event=AuditEvent.BUA_SETUP_UPDATED,
    )
    return obj


# ── Reusable Master Data: Address Records ─────────────────────────────────────


@transaction.atomic
def save_address_record(
    *,
    domain: Domain,
    actor,
    data: dict,
    instance: AddressRecord | None = None,
    comment: str = "",
    request=None,
) -> AddressRecord:
    """Create or update a Domain-scoped master AddressRecord without allowing duplicate codes."""
    _ensure_domain_admin_access(actor, domain)
    is_create = instance is None
    if instance is not None:
        if instance.domain_id != domain.id:
            raise PermissionDenied("Address record belongs to a different organization Domain.")
        addr = AddressRecord.objects.select_for_update().get(pk=instance.pk)
        prev = _address_snapshot(addr)
    else:
        addr = AddressRecord(domain=domain)
        prev = {}

    if "address_code" in data:
        new_code = (data["address_code"] or "").strip().upper()
        if not new_code:
            raise ValidationError({"address_code": "Address Code is required."})
        if (
            AddressRecord.objects.filter(domain=domain, address_code=new_code)
            .exclude(pk=addr.pk)
            .exists()
        ):
            raise ConflictError(f"Address Code '{new_code}' already exists in this Domain.")
        addr.address_code = new_code

    for fld in (
        "description",
        "contact_name",
        "line_1",
        "line_2",
        "line_3",
        "city",
        "state_county",
        "postal_code",
        "country",
        "telephone",
        "alt_telephone",
        "email",
        "notes",
        "is_active",
    ):
        if fld in data:
            setattr(addr, fld, data[fld])

    addr.full_clean()
    try:
        addr.save()
    except IntegrityError as exc:
        raise ConflictError(f"Address Code '{addr.address_code}' already exists in this Domain.") from exc

    action_code = "CREATE_ADDRESS" if is_create else "AMEND_ADDRESS"
    record_bua_audit(
        entity_type=AuditEntityType.ADDRESS,
        entity_id=str(addr.id),
        entity_code=addr.address_code,
        action_code=action_code,
        action_description=f"{'Created' if is_create else 'Updated'} Address '{addr.address_code}'",
        operator=actor,
        domain=domain,
        previous_values=prev,
        new_values=_address_snapshot(addr),
        comment=comment or f"{'Created' if is_create else 'Updated'} master address {addr.address_code}",
        request=request,
        central_event=AuditEvent.BUA_ADDRESS_UPDATED,
    )
    return addr


# ── Business Unit Name (BUN) & Business Unit Address Setup ────────────────────


def _resolve_address_in_domain(domain: Domain, address_id=None, address_code=None, field_label="address"):
    if not address_id and not (address_code or "").strip():
        return None
    if address_id:
        addr = AddressRecord.objects.filter(id=address_id).first()
        if addr is None:
            raise ValidationError({field_label: "Selected address record does not exist."})
    else:
        norm_code = address_code.strip().upper()
        addr = AddressRecord.objects.filter(domain=domain, address_code=norm_code).first()
        if addr is None:
            raise ValidationError(
                {field_label: f"Address code '{norm_code}' does not exist in this Domain. Create the address record first."}
            )
    if addr.domain_id != domain.id:
        raise PermissionDenied("Address record belongs to a different organization Domain.")
    if not addr.is_active:
        raise ValidationError({field_label: f"Address '{addr.address_code}' is inactive and cannot be assigned."})
    return addr


@transaction.atomic
def update_business_unit_name_and_addresses(
    *,
    bu: BusinessUnit,
    actor,
    bun_data: dict | None = None,
    address_links: list[dict] | None = None,
    comment: str = "",
    request=None,
) -> tuple[BusinessUnit, BusinessUnitNameConfig]:
    """
    Update Business Unit Name (BUN) identity/payment/contact fields and Business Unit Address
    designations (PRIMARY / 0000000000, REGISTERED, PHYSICAL, POSTAL, DEFAULT_INVOICE) atomically.
    Maintains a single synchronized operating-entity name/description and full audit history.
    """
    _ensure_domain_admin_access(actor, bu.domain)
    locked_bu = BusinessUnit.objects.select_for_update().select_related("domain", "group").get(pk=bu.pk)
    bun = get_or_create_bu_name_config(locked_bu)
    prev_snapshot = _bun_and_links_snapshot(locked_bu, bun)

    bun_data = dict(bun_data or {})
    domain = locked_bu.domain

    # 1. Single authoritative entity description / name synchronization
    if "description" in bun_data:
        desc_val = (bun_data["description"] or "").strip()
        if not desc_val:
            raise ValidationError({"description": "Business Unit Description (entity name) is required."})
        locked_bu.description = desc_val
        if "name" in bun_data:
            explicit_name = (bun_data["name"] or "").strip()
            if not explicit_name:
                raise ValidationError({"name": "Business Unit Name cannot be blank."})
            locked_bu.name = explicit_name[:150]
        else:
            locked_bu.name = desc_val[:150]
    elif "name" in bun_data:
        explicit_name = (bun_data["name"] or "").strip()
        if not explicit_name:
            raise ValidationError({"name": "Business Unit Name cannot be blank."})
        locked_bu.name = explicit_name[:150]
        if not locked_bu.description:
            locked_bu.description = explicit_name

    # 2. Lookup Code uniqueness within Domain
    if "lookup_code" in bun_data:
        raw_lookup = (bun_data["lookup_code"] or "").strip().upper()
        if raw_lookup:
            conflict = (
                BusinessUnitNameConfig.objects.filter(domain=domain, lookup_code=raw_lookup)
                .exclude(pk=bun.pk)
                .exists()
            )
            if conflict:
                raise ConflictError(
                    f"Lookup Code '{raw_lookup}' is already assigned to another Business Unit in this Domain."
                )
        bun.lookup_code = raw_lookup

    # 3. Short Heading (auto-defaults cleanly when blank)
    if "short_heading" in bun_data:
        raw_short = (bun_data["short_heading"] or "").strip()
        bun.short_heading = raw_short or default_short_heading(locked_bu.description or locked_bu.name)
    elif not bun.short_heading:
        bun.short_heading = default_short_heading(locked_bu.description or locked_bu.name)

    if "email" in bun_data:
        bun.email = (bun_data["email"] or "").strip()
    if "web_url" in bun_data:
        bun.web_url = (bun_data["web_url"] or "").strip()

    # 4. Payment Terms Group (informational at BU level; validated same Domain)
    if "payment_terms_group_id" in bun_data:
        ptg_id = bun_data["payment_terms_group_id"]
        if ptg_id:
            ptg = PaymentTermsGroup.objects.filter(id=ptg_id).first()
            if ptg is None:
                raise ValidationError({"payment_terms_group_id": "Selected Payment Terms Group does not exist."})
            if ptg.domain_id != domain.id:
                raise PermissionDenied("Payment Terms Group belongs to a different organization Domain.")
            bun.payment_terms_group = ptg
        else:
            bun.payment_terms_group = None

    # 5. Preferred Payment & Receipt Methods
    for field_key, attr_name in (
        ("preferred_payment_method_id", "preferred_payment_method"),
        ("payment_receipt_method_id", "payment_receipt_method"),
    ):
        if field_key in bun_data:
            pm_id = bun_data[field_key]
            if pm_id:
                pm = PaymentMethod.objects.filter(id=pm_id).first()
                if pm is None:
                    raise ValidationError({field_key: "Selected Payment/Receipt Method does not exist."})
                if pm.domain_id != domain.id:
                    raise PermissionDenied("Payment Method belongs to a different organization Domain.")
                setattr(bun, attr_name, pm)
            else:
                setattr(bun, attr_name, None)

    # 6. Invoice Address on BUN & BusinessUnitAddressLink synchronization
    bun_invoice_touched = False
    bun_invoice_addr = bun.invoice_address
    if "invoice_address_id" in bun_data or "invoice_address_code" in bun_data:
        bun_invoice_touched = True
        bun_invoice_addr = _resolve_address_in_domain(
            domain,
            address_id=bun_data.get("invoice_address_id"),
            address_code=bun_data.get("invoice_address_code"),
            field_label="invoice_address_id",
        )
        bun.invoice_address = bun_invoice_addr

    if address_links is not None:
        seen_designations = set()
        link_invoice_touched = False
        link_invoice_addr = None

        for item in address_links:
            designation = (item.get("designation") or "").strip().upper()
            if designation not in AddressDesignation.values:
                raise ValidationError({"designation": f"Unsupported address designation '{designation}'."})
            if designation in seen_designations:
                raise ValidationError({"address_links": f"Duplicate address designation '{designation}' in request."})
            seen_designations.add(designation)

            resolved = _resolve_address_in_domain(
                domain,
                address_id=item.get("address_id"),
                address_code=item.get("address_code"),
                field_label=f"address_links.{designation}",
            )
            notes = (item.get("notes") or "").strip()

            if designation == AddressDesignation.DEFAULT_INVOICE:
                link_invoice_touched = True
                link_invoice_addr = resolved

            if resolved is None:
                BusinessUnitAddressLink.objects.filter(business_unit=locked_bu, designation=designation).delete()
            else:
                BusinessUnitAddressLink.objects.update_or_create(
                    business_unit=locked_bu,
                    designation=designation,
                    defaults={"address": resolved, "notes": notes, "updated_by": actor},
                )

        if link_invoice_touched:
            if bun_invoice_touched:
                bun_id = bun_invoice_addr.id if bun_invoice_addr else None
                lnk_id = link_invoice_addr.id if link_invoice_addr else None
                if bun_id != lnk_id:
                    raise ValidationError(
                        {
                            "invoice_address_id": (
                                "BUN Invoice Address and DEFAULT_INVOICE Address Link must reference the same address record."
                            )
                        }
                    )
            else:
                bun.invoice_address = link_invoice_addr

    if bun_invoice_touched:
        if bun_invoice_addr is None:
            BusinessUnitAddressLink.objects.filter(
                business_unit=locked_bu, designation=AddressDesignation.DEFAULT_INVOICE
            ).delete()
        else:
            BusinessUnitAddressLink.objects.update_or_create(
                business_unit=locked_bu,
                designation=AddressDesignation.DEFAULT_INVOICE,
                defaults={"address": bun_invoice_addr, "updated_by": actor},
            )

    bun.updated_by = actor
    bun.full_clean()
    now = timezone.now()
    action_comment = (comment or "").strip() or f"Updated Business Unit Name / Address configuration for {locked_bu.code}"
    locked_bu.last_action_code = "AMEND_BUN"
    locked_bu.last_action_at = now
    locked_bu.last_action_comment = action_comment
    locked_bu.save()
    bun.save()

    new_snapshot = _bun_and_links_snapshot(locked_bu, bun)

    record_bua_audit(
        entity_type=AuditEntityType.BUSINESS_UNIT_NAME,
        entity_id=str(locked_bu.id),
        entity_code=locked_bu.code,
        action_code="AMEND_BUN",
        action_description=f"Updated Business Unit Name & Address setup for {locked_bu.code}",
        operator=actor,
        domain=domain,
        previous_values=prev_snapshot,
        new_values=new_snapshot,
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_NAME_UPDATED,
    )

    if (
        prev_snapshot.get("invoice_address_code") != new_snapshot.get("invoice_address_code")
        or prev_snapshot.get("address_links") != new_snapshot.get("address_links")
    ):
        record_bua_audit(
            entity_type=AuditEntityType.ADDRESS,
            entity_id=str(locked_bu.id),
            entity_code=locked_bu.code,
            action_code="AMEND_BU_ADDRESS",
            action_description=f"Updated Address assignments (Primary/Invoice) for {locked_bu.code}",
            operator=actor,
            domain=domain,
            previous_values={
                "invoice_address_code": prev_snapshot.get("invoice_address_code"),
                "address_links": prev_snapshot.get("address_links"),
            },
            new_values={
                "invoice_address_code": new_snapshot.get("invoice_address_code"),
                "address_links": new_snapshot.get("address_links"),
            },
            comment=action_comment,
            request=request,
            central_event=AuditEvent.BUA_ADDRESS_UPDATED,
        )

    return locked_bu, bun


# ── Part B (Stage 1): Dedicated Amend Business Unit Group Name ────────────────


@transaction.atomic
def rename_business_unit_group(
    *,
    group: BusinessUnitGroup,
    new_name: str,
    actor,
    comment: str = "",
    request=None,
) -> BusinessUnitGroup:
    """
    Rename an existing Business Unit Group without altering its primary key,
    group code, group type, or attached Business Unit relationships.
    """
    _ensure_domain_admin_access(actor, group.domain)
    locked_group = BusinessUnitGroup.objects.select_for_update().select_related("domain").get(pk=group.pk)

    cleaned_name = (new_name or "").strip()
    if not cleaned_name:
        raise ValidationError({"new_name": "New Business Unit Group Name is required."})

    if (
        cleaned_name != locked_group.name
        and BusinessUnitGroup.objects.filter(domain=locked_group.domain, name=cleaned_name)
        .exclude(pk=locked_group.pk)
        .exists()
    ):
        raise ConflictError(
            f"A Business Unit Group named '{cleaned_name}' already exists in Domain '{locked_group.domain.name}'."
        )

    prev_name = locked_group.name
    now = timezone.now()
    action_comment = (comment or "").strip() or f"Renamed group {locked_group.code}: '{prev_name}' -> '{cleaned_name}'"
    attached_count = BusinessUnit.objects.filter(group=locked_group).count()

    locked_group.name = cleaned_name
    locked_group.last_action_code = "RENAMED_GROUP"
    locked_group.last_action_at = now
    locked_group.last_action_comment = action_comment
    locked_group.save()

    record_bua_audit(
        entity_type=AuditEntityType.GROUP,
        entity_id=str(locked_group.id),
        entity_code=locked_group.code,
        action_code="RENAMED_GROUP",
        action_description=f"Renamed Business Unit Group '{prev_name}' to '{cleaned_name}'",
        operator=actor,
        domain=locked_group.domain,
        previous_values={"id": str(locked_group.id), "code": locked_group.code, "name": prev_name},
        new_values={
            "id": str(locked_group.id),
            "code": locked_group.code,
            "name": cleaned_name,
            "attached_business_units": attached_count,
        },
        comment=action_comment,
        request=request,
        central_event=AuditEvent.BUA_GROUP_RENAMED,
    )
    return locked_group
