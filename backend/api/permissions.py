from rest_framework import permissions
from .models import BusinessProfile, GovtProfile


class IsOwnerOrReadOnly(permissions.BasePermission):
    """
    Custom permission to only allow owners of an object to edit it.
    """
    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return obj.user == request.user


class IsEmployer(permissions.BasePermission):
    """
    Custom permission to only allow users with a business or govt profile.
    """
    def has_permission(self, request, view):
        return request.user.is_authenticated and (
            BusinessProfile.objects.filter(user=request.user).exists() or
            GovtProfile.objects.filter(user=request.user).exists()
        )


class IsWorker(permissions.BasePermission):
    """
    The inverse of IsEmployer — allows only users who do NOT have a
    BusinessProfile or GovtProfile. Used to gate worker-only actions
    like joining a Self-Help Group, so employer accounts can browse
    groups but can't join them.
    """
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        is_employer = (
            BusinessProfile.objects.filter(user=request.user).exists() or
            GovtProfile.objects.filter(user=request.user).exists()
        )
        return not is_employer


class IsCreatorOrReadOnly(permissions.BasePermission):
    """
    Object-level write access only for the user who created the object.
    `owner_field` is read from the view (default: 'created_by'); jobs use 'posted_by'.
    """
    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        owner_field = getattr(view, 'owner_field', 'created_by')
        return getattr(obj, owner_field + '_id', None) == request.user.id


def is_employer(user):
    return user.is_authenticated and (
        BusinessProfile.objects.filter(user=user).exists() or
        GovtProfile.objects.filter(user=user).exists()
    )


class IsVerifiedEmployer(permissions.BasePermission):
    """
    Employer (business or govt) whose profile an admin has marked verified.
    Guards actions that expose worker data or publish content.
    """
    message = 'Your employer account is awaiting verification. You will get access once an admin approves it.'

    def has_permission(self, request, view):
        user = request.user
        if not user.is_authenticated:
            return False
        return (
            BusinessProfile.objects.filter(user=user, is_verified=True).exists() or
            GovtProfile.objects.filter(user=user, is_verified=True).exists()
        )
