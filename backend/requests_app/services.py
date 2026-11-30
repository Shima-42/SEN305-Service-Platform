from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from .models import Comment, ServiceRequest, WorkOrder


@transaction.atomic
def service_request_create(*, requester, category, title, description, location, priority):
    if not category.is_active:
        raise ValidationError({"category": "Select an active category."})

    return ServiceRequest.objects.create(
        requester=requester,
        category=category,
        title=title,
        description=description,
        location=location,
        priority=priority,
        status=ServiceRequest.Status.OPEN,
    )


@transaction.atomic
def service_request_update(*, item, actor, category, title, description, location, priority):
    if item.status in {ServiceRequest.Status.RESOLVED, ServiceRequest.Status.CLOSED}:
        raise ValidationError("Resolved or closed requests cannot be edited.")

    if not actor.is_staff and item.requester_id != actor.id:
        raise ValidationError("Only the request owner or staff can update this request.")

    if not category.is_active:
        raise ValidationError({"category": "Select an active category."})

    item.category = category
    item.title = title
    item.description = description
    item.location = location
    item.priority = priority
    item.save(update_fields=["category", "title", "description", "location", "priority", "updated_at"])
    return item


@transaction.atomic
def comment_create(*, item, author, body, is_internal=False):
    if is_internal and not author.is_staff:
        raise ValidationError("Only staff members can post internal comments.")

    if not author.is_staff and item.requester_id != author.id:
        raise ValidationError("You do not have permission to comment on this request.")

    return Comment.objects.create(
        service_request=item,
        author=author,
        body=body,
        is_internal=is_internal,
    )


@transaction.atomic
def service_request_assign(*, item, technician, actor):
    if not actor.is_staff:
        raise ValidationError("Staff access is required to assign a technician.")

    if not technician.is_staff or not technician.is_active:
        raise ValidationError({"technician": "Selected user must be an active staff technician."})

    if item.status in {ServiceRequest.Status.RESOLVED, ServiceRequest.Status.CLOSED}:
        raise ValidationError("Cannot assign a technician to a resolved or closed request.")

    WorkOrder.objects.update_or_create(
        service_request=item,
        defaults={
            "technician": technician,
            "completed_at": None,
        },
    )

    item.status = ServiceRequest.Status.ASSIGNED
    item.resolved_at = None
    item.save(update_fields=["status", "resolved_at", "updated_at"])
    return item


@transaction.atomic
def service_request_resolve(*, item, actor, work_notes):
    work_order = getattr(item, "work_order", None)
    if work_order is None:
        raise ValidationError("A work order must be assigned before resolving this request.")

    is_assigned_tech = work_order.technician_id == actor.id
    if not (actor.is_staff or is_assigned_tech):
        raise ValidationError("Only staff or the assigned technician can resolve this request.")

    if item.status == ServiceRequest.Status.CLOSED:
        raise ValidationError("Closed requests cannot be resolved.")

    now = timezone.now()
    work_order.work_notes = work_notes
    work_order.completed_at = now
    work_order.save(update_fields=["work_notes", "completed_at"])

    item.status = ServiceRequest.Status.RESOLVED
    item.resolved_at = now
    item.save(update_fields=["status", "resolved_at", "updated_at"])
    return item