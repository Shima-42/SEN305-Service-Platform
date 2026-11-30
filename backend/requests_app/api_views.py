from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Category, ServiceRequest
from .permissions import IsRequestOwnerOrStaff, IsStaffUser
from .selectors import service_request_filter, service_request_summary
from .serializers import (
    AssignmentSerializer,
    CategorySerializer,
    CommentCreateSerializer,
    CommentSerializer,
    ResolutionSerializer,
    ServiceRequestReadSerializer,
    ServiceRequestWriteSerializer,
)
from .services import (
    comment_create,
    service_request_assign,
    service_request_create,
    service_request_resolve,
    service_request_update,
)


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Category.objects.filter(is_active=True).order_by("name")


class ServiceRequestViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, IsRequestOwnerOrStaff]
    filterset_fields = ["status", "priority", "category"]
    search_fields = ["title", "description", "location"]
    ordering_fields = ["created_at", "updated_at", "priority"]
    ordering = ["-created_at"]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return service_request_filter(user=self.request.user)

    def get_serializer_class(self):
        if self.action in {"create", "partial_update"}:
            return ServiceRequestWriteSerializer
        return ServiceRequestReadSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = service_request_create(
            requester=request.user,
            **serializer.validated_data,
        )
        output = ServiceRequestReadSerializer(item, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        item = self.get_object()
        serializer = self.get_serializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = {
            "category": serializer.validated_data.get("category", item.category),
            "title": serializer.validated_data.get("title", item.title),
            "description": serializer.validated_data.get("description", item.description),
            "location": serializer.validated_data.get("location", item.location),
            "priority": serializer.validated_data.get("priority", item.priority),
        }
        try:
            item = service_request_update(item=item, actor=request.user, **values)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        output = ServiceRequestReadSerializer(item, context={"request": request})
        return Response(output.data)

    @extend_schema(
        summary="Add a public comment to a service request",
        description="Create a non-internal comment on an accessible service request.",
        request=CommentCreateSerializer,
        responses={
            201: CommentSerializer,
            400: OpenApiResponse(description="Invalid comment body."),
            403: OpenApiResponse(description="Authentication required."),
            404: OpenApiResponse(description="Service request not found or outside user scope."),
        },
    )
    @action(detail=True, methods=["post"], url_path="comments")
    def add_comment(self, request, pk=None):
        item = self.get_object()
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comment = comment_create(
            item=item,
            author=request.user,
            **serializer.validated_data,
        )
        output = CommentSerializer(comment, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        summary="Assign a technician to a service request",
        description="Staff-only action that creates or updates the work order technician and transitions status to ASSIGNED.",
        request=AssignmentSerializer,
        responses={
            200: ServiceRequestReadSerializer,
            400: OpenApiResponse(description="Invalid technician or request state."),
            403: OpenApiResponse(description="Staff access is required."),
            404: OpenApiResponse(description="Service request not found."),
        },
    )
    @action(detail=True, methods=["post"], url_path="assign")
    def assign(self, request, pk=None):
        if not request.user.is_staff:
            raise PermissionDenied("Staff access is required.")
        item = self.get_object()
        serializer = AssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            service_request_assign(
                item=item,
                technician=serializer.validated_data["technician"],
                actor=request.user,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        item.refresh_from_db()
        return Response(ServiceRequestReadSerializer(item, context={"request": request}).data)

    @extend_schema(
        summary="Resolve a service request",
        description="Record work notes, mark the work order completed, and transition the service request to RESOLVED.",
        request=ResolutionSerializer,
        responses={
            200: ServiceRequestReadSerializer,
            400: OpenApiResponse(description="Missing work notes, unassigned work order, or invalid state."),
            403: OpenApiResponse(description="Permission denied."),
            404: OpenApiResponse(description="Service request not found."),
        },
    )
    @action(detail=True, methods=["post"], url_path="resolve")
    def resolve(self, request, pk=None):
        item = self.get_object()
        serializer = ResolutionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            item = service_request_resolve(
                item=item,
                actor=request.user,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ServiceRequestReadSerializer(item, context={"request": request}).data)

    @extend_schema(
        summary="Service request status summary",
        description="Return status counts (total, open, assigned, in_progress, resolved, closed) scoped to the authenticated user.",
        responses={
            200: OpenApiResponse(description="Aggregated counts for the current user's visible requests."),
            403: OpenApiResponse(description="Authentication credentials were not provided."),
        },
    )
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request):
        data = service_request_summary(user=request.user)
        return Response(data, status=status.HTTP_200_OK)

    @extend_schema(
        summary="Add an internal staff comment",
        description="Staff-only endpoint to add an internal comment (is_internal=True) hidden from non-staff requesters.",
        request=CommentCreateSerializer,
        responses={
            201: CommentSerializer,
            400: OpenApiResponse(description="Invalid comment body."),
            403: OpenApiResponse(description="Staff access is required."),
            404: OpenApiResponse(description="Service request not found."),
        },
    )
    @action(detail=True, methods=["post"], url_path="internal-comments")
    def internal_comments(self, request, pk=None):
        if not request.user.is_staff:
            raise PermissionDenied("Staff access is required.")
        item = self.get_object()
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comment = comment_create(
            item=item,
            author=request.user,
            is_internal=True,
            **serializer.validated_data,
        )
        output = CommentSerializer(comment, context={"request": request})
        return Response(output.data, status=status.HTTP_201_CREATED)

    def get_permissions(self):
        if self.action == "assign":
            permission_classes = [IsAuthenticated, IsStaffUser]
        else:
            permission_classes = [IsAuthenticated, IsRequestOwnerOrStaff]
        return [permission() for permission in permission_classes]
