from rest_framework.permissions import BasePermission


class IsRequestOwnerOrStaff(BasePermission):
    message = "Only the request owner or staff may access this request."

    def has_object_permission(self, request, view, obj):
        if request.user.is_staff:
            return True
        return getattr(obj, "requester_id", None) == request.user.id


class IsStaffUser(BasePermission):
    message = "Staff access is required."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_staff
        )


class IsAssignedTechnicianOrStaff(BasePermission):
    message = "Only the assigned technician or staff may resolve this request."

    def has_object_permission(self, request, view, obj):
        if request.user.is_staff:
            return True
        work_order = getattr(obj, "work_order", None)
        return bool(
            work_order
            and work_order.technician_id == request.user.id
        )