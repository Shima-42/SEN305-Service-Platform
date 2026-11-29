from django.db.models import Case, Count, IntegerField, When
from django.shortcuts import get_object_or_404
from .models import ServiceRequest


def _base_request_queryset(user):
    qs = ServiceRequest.objects.select_related("requester", "category").prefetch_related(
        "comments__author"
    )
    if user is None or not user.is_authenticated:
        return qs.none()
    if user.is_staff:
        return qs
    return qs.filter(requester=user)


def service_request_list(user):
    return _base_request_queryset(user).order_by("-created_at")


def service_request_filter(user):
    return _base_request_queryset(user)


def service_request_get(user, pk):
    return get_object_or_404(_base_request_queryset(user), pk=pk)


def service_request_summary(user):
    qs = service_request_filter(user=user)
    counts = qs.aggregate(
        total=Count("id"),
        open=Count("id", filter=Case(When(status=ServiceRequest.Status.OPEN, then=1), output_field=IntegerField())),
        assigned=Count("id", filter=Case(When(status=ServiceRequest.Status.ASSIGNED, then=1), output_field=IntegerField())),
        in_progress=Count("id", filter=Case(When(status=ServiceRequest.Status.IN_PROGRESS, then=1), output_field=IntegerField())),
        resolved=Count("id", filter=Case(When(status=ServiceRequest.Status.RESOLVED, then=1), output_field=IntegerField())),
        closed=Count("id", filter=Case(When(status=ServiceRequest.Status.CLOSED, then=1), output_field=IntegerField())),
    )
    return {
        "total": counts["total"] or 0,
        "open": counts["open"] or 0,
        "assigned": counts["assigned"] or 0,
        "in_progress": counts["in_progress"] or 0,
        "resolved": counts["resolved"] or 0,
        "closed": counts["closed"] or 0,
    }