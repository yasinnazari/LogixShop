from django import forms

from .models import Review


class ReviewForm(forms.ModelForm):
   class Meta:
      model = Review
      fields = ('content',)
      widgets = {
         'content': forms.Textarea(attrs={
            'rows': 5,
            'maxlength': 2000,
            'placeholder': 'Share your experience with this product...',
            'class': 'product-review-input',
         }),
      }

   def clean_content(self):
      content = ' '.join(self.cleaned_data['content'].split())
      if len(content) < 10:
         raise forms.ValidationError('Please write at least 10 characters.')
      return content
