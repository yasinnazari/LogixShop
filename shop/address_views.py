from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .authentication.authorization import get_owned_object_or_404
from .forms import AddressForm
from .models import Address

MAX_ADDRESSES = 3


def _lock(user):
   """Changes to the addresses of one user wait for each other, so there is always one main address."""
   get_user_model().objects.select_for_update().get(pk=user.pk)


def _make_default(address):
   Address.objects.filter(user_id=address.user_id, is_default=True).exclude(pk=address.pk).update(is_default=False)
   address.is_default = True


@require_GET
@login_required
def addresses(request):
   saved = list(request.user.addresses.order_by('-is_default', 'created_at'))
   return render(request, 'auth/addresses.html', {
      'addresses': saved,
      'can_add': len(saved) < MAX_ADDRESSES,
      'max_addresses': MAX_ADDRESSES,
   })


@require_http_methods(['GET', 'POST'])
@login_required
def address_form(request, address_id=None):
   """Add a new address, or edit one when address_id is given."""
   if address_id is not None:
      address = get_owned_object_or_404(Address, user=request.user, pk=address_id)
   elif request.user.addresses.count() >= MAX_ADDRESSES:
      messages.error(request, f'You can save up to {MAX_ADDRESSES} addresses. Delete one to add another.')
      return redirect('shop:addresses')
   else:
      address = Address(user=request.user, recipient_name=request.user.get_full_name())

   form = AddressForm(request.POST or None, instance=address)

   if request.method == 'POST' and form.is_valid():
      try:
         with transaction.atomic():
            _lock(request.user)
            others = request.user.addresses.exclude(pk=address.pk)
            if form.cleaned_data['is_default'] or not others.filter(is_default=True).exists():
               _make_default(address)
            form.save()
      except ValidationError as error:
         form.add_error(None, error)
      else:
         messages.success(request, 'Your address has been saved')
         return redirect('shop:addresses')

   return render(request, 'auth/address_form.html', {
      'form': form,
      'is_new': address_id is None,
   }, status=400 if form.errors else 200)


@require_POST
@login_required
def address_default(request, address_id):
   with transaction.atomic():
      _lock(request.user)
      address = get_owned_object_or_404(Address, user=request.user, pk=address_id)
      _make_default(address)
      address.save(update_fields=['is_default', 'updated_at'])
   messages.success(request, f'{address.title} is now your main address')
   return redirect('shop:addresses')


@require_POST
@login_required
def address_delete(request, address_id):
   """Orders keep their own copy of the address, so deleting it here does not change them."""
   with transaction.atomic():
      _lock(request.user)
      address = get_owned_object_or_404(Address, user=request.user, pk=address_id)
      address.delete()
      if address.is_default:
         following = request.user.addresses.order_by('created_at').first()
         if following:
            _make_default(following)
            following.save(update_fields=['is_default', 'updated_at'])
   messages.success(request, 'Your address has been deleted')
   return redirect('shop:addresses')
