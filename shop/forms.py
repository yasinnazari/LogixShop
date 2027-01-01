import re
import unicodedata

from django import forms
from django.contrib.auth.models import Group

from .models import Address, Review
from .signals import ROLE_PERMISSIONS

CUSTOMER = 'Customer'


def _ascii_digits(value):
   """Persian and Arabic keyboards type other digits, which couriers and gateways do not accept."""
   return ''.join(str(unicodedata.digit(char, char)) for char in value)


class AddressForm(forms.ModelForm):
   """Everything an order needs to be delivered."""

   class Meta:
      model = Address
      fields = (
         'title', 'recipient_name', 'recipient_phone', 'province', 'city', 'district',
         'street_address', 'building_number', 'unit', 'postal_code', 'is_default',
      )
      labels = {
         'title': 'Address Name',
         'recipient_name': 'Recipient Name',
         'recipient_phone': 'Phone Number',
         'street_address': 'Street Address',
         'building_number': 'Building No.',
         'postal_code': 'Postal Code',
         'is_default': 'Use as my main address',
      }

   placeholders = {'title': 'Home, Work...', 'recipient_phone': '09120000000'}
   autocomplete = {
      'recipient_name': 'name',
      'recipient_phone': 'tel',
      'province': 'address-level1',
      'city': 'address-level2',
      'district': 'address-level3',
      'street_address': 'street-address',
      'postal_code': 'postal-code',
   }

   def __init__(self, *args, **kwargs):
      super().__init__(*args, **kwargs)
      for name, field in self.fields.items():
         if name == 'is_default':
            field.widget.attrs['class'] = 'form-check-input'
            continue
         field.widget.attrs['class'] = 'form-control profile-input'
         field.widget.attrs['autocomplete'] = self.autocomplete.get(name, 'off')
         if name in self.placeholders:
            field.widget.attrs['placeholder'] = self.placeholders[name]
      self.fields['recipient_phone'].widget.input_type = 'tel'
      self.fields['postal_code'].required = False

   def clean_recipient_phone(self):
      phone = re.sub(r'[\s().-]', '', _ascii_digits(self.cleaned_data['recipient_phone']))
      if not re.fullmatch(r'\+?[0-9]{7,15}', phone):
         raise forms.ValidationError('Enter a valid phone number.')
      return phone

   def clean_postal_code(self):
      code = _ascii_digits(self.cleaned_data['postal_code']).strip()
      if code and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 -]{2,19}', code):
         raise forms.ValidationError('Enter a valid postal code.')
      return code


def _role_choices():
   existing = set(Group.objects.filter(name__in=ROLE_PERMISSIONS).values_list('name', flat=True))
   roles = [name for name in ROLE_PERMISSIONS if name in existing]
   return [('', 'Choose a role'), *((name, name) for name in roles), (CUSTOMER, 'Customer (no panel)')]


class RoleForm(forms.Form):
   user_id = forms.IntegerField(
      min_value=1,
      widget=forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'off'}),
      error_messages={'required': 'Enter a user ID.', 'invalid': 'The ID is a number.', 'min_value': 'No user has this ID.'},
   )
   role = forms.ChoiceField(choices=_role_choices, error_messages={'required': 'Choose a role.'})


class ReviewForm(forms.ModelForm):
   class Meta:
      model = Review
      fields = ('content',)
      widgets = {
         'content': forms.Textarea(attrs={
            'rows': 5,
            'maxlength': 2000,
            'placeholder': 'Share your experience...',
            'class': 'product-review-input',
         }),
      }

   def clean_content(self):
      content = ' '.join(self.cleaned_data['content'].split())
      if len(content) < 10:
         raise forms.ValidationError('Please write at least 10 characters.')
      return content
