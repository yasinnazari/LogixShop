from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .authentication.security import log_security_event
from .forms import CUSTOMER, RoleForm
from .signals import ROLE_PERMISSIONS


def _set_role(user_id, role):
   """Give the user this one role and return them. Raises ValueError with a message when not allowed."""
   User = get_user_model()
   user = User.objects.select_for_update().filter(pk=user_id).first()
   if user is None:
      raise ValueError('No user has this ID.')
   if user.is_superuser:
      raise ValueError('This user is the site owner. Their role cannot be changed here.')
   if role != CUSTOMER and not user.is_active:
      raise ValueError('This account is not active, so it cannot get a role.')

   user.groups.remove(*user.groups.filter(name__in=ROLE_PERMISSIONS).exclude(name=role))
   if role != CUSTOMER:
      user.groups.add(Group.objects.get(name=role))
   # The panel opens only for staff.
   user.is_staff = role != CUSTOMER
   user.save(update_fields=['is_staff'])
   return user


@require_http_methods(['GET', 'POST'])
@login_required
def admin_roles(request):
   """Only the site owner gives roles; otherwise an Admin could make anyone an Admin."""
   if not request.user.is_superuser:
      raise PermissionDenied

   form = RoleForm(request.POST or None)

   if request.method == 'POST' and form.is_valid():
      role = form.cleaned_data['role']
      try:
         with transaction.atomic():
            user = _set_role(form.cleaned_data['user_id'], role)
      except ValueError as error:
         form.add_error('user_id', str(error))
      else:
         log_security_event(f'role_changed_to_{role.lower().replace(" ", "_")}_by_user_{request.user.pk}', request, user=user)
         messages.success(request, f'{user.get_full_name() or user.username} (ID {user.pk}) is now {role}')
         return redirect('shop:admin_roles')

   team = get_user_model().objects.filter(
      Q(is_staff=True) | Q(is_superuser=True) | Q(groups__name__in=ROLE_PERMISSIONS),
   ).distinct().prefetch_related('groups').order_by('-is_superuser', 'pk')

   return render(request, 'auth/admin_roles.html', {
      'form': form,
      'team': team,
      'active_admin_section': 'roles',
   }, status=400 if form.errors else 200)
