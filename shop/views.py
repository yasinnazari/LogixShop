from django.shortcuts import render, redirect
from django.http import HttpResponse, Http404, JsonResponse
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError
from django.shortcuts import get_object_or_404
from django.db import transaction
from django.db.models import Prefetch, Q
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from .forms import ReviewForm
from .models import Cart, CartItem, Category, Product, ProductImage, Review


def products_with_primary_images(queryset=None):
   queryset = queryset if queryset is not None else Product.objects.published()
   return queryset.select_related('category_title').order_by('pk').prefetch_related(
      Prefetch(
         'images',
         queryset=ProductImage.objects.filter(is_primary=True),
         to_attr='primary_images',
      )
   )

def home(request):
   all_products = products_with_primary_images()[:8]
   all_categories = Category.objects.filter(deleted_at__isnull=True)

   calculate_rating(all_products)

   context = {
      'products': all_products,
      'categories': all_categories,
      'show_view_all': True
   }

   return render(request, "./main/home.html", context)


def about(request):
   return render(request, './main/about.html')


def products(request):
   """Every product, or only the ones that match the search in the header."""
   all_products = products_with_primary_images()
   search_query = request.GET.get('q', '').replace('\x00', '').strip()[:100]

   # Each word must be found, but they may be in different places.
   for word in search_query.split():
      all_products = all_products.filter(
         Q(title__icontains=word)
         | Q(description__icontains=word)
         | Q(category_title__title__icontains=word)
      )

   calculate_rating(all_products)

   context = {
      'products': all_products,
      'search_query': search_query,
   }

   return render(request, './main/products_list.html', context)


def product_detail(request, product_id):
   product = get_object_or_404(
      Product.objects.published().prefetch_related(
         Prefetch(
            'images',
            queryset=ProductImage.objects.order_by('-is_primary', 'sort_order', 'id'),
            to_attr='detail_images',
         )
      ),
      pk=product_id,
   )
   calculate_rating([product])
   approved_reviews = product.reviews.filter(
      status=Review.Status.APPROVED,
   ).select_related('user')
   review_form = ReviewForm()

   return render(request, './main/product_detail.html', {
      'product': product,
      'approved_reviews': approved_reviews,
      'approved_review_count': approved_reviews.count(),
      'review_form': review_form,
   })


@login_required
@require_POST
def submit_review(request, product_id):
   product = get_object_or_404(Product.objects.published(), pk=product_id)
   form = ReviewForm(request.POST)

   if not form.is_valid():
      messages.error(request, form.errors.get('content', ['Please enter a valid review.'])[0])
      return redirect(f'{reverse("shop:product_detail", kwargs={"product_id": product.pk})}#reviews')

   try:
      with transaction.atomic():
         Review.objects.create(product=product, user=request.user, content=form.cleaned_data['content'])
   except IntegrityError:
      messages.error(request, 'You already have an active review for this product.')
   else:
      messages.success(request, 'Your review was submitted and is awaiting approval.')

   return redirect(f'{reverse("shop:product_detail", kwargs={"product_id": product.pk})}#reviews')


def _active_cart_items(user):
   """Items of the active cart that can be shown, oldest first so rows never jump."""
   cart = (
      Cart.objects.filter(user=user, status=Cart.Status.ACTIVE)
      .prefetch_related(
         Prefetch(
            'items',
            queryset=CartItem.objects.filter(product__in=Product.objects.published()).select_related(
               'product',
            ).prefetch_related('product__images').order_by('pk'),
         )
      )
      .first()
   )
   return list(cart.items.all()) if cart else []


def _cart_item_image(item):
   # The images are already loaded and sorted, so choose here instead of querying per item.
   images = item.product.images.all()
   return next((img for img in images if img.is_primary), images[0] if images else None)


def _cart_data(user):
   items = []
   total_quantity = 0

   for item in _active_cart_items(user):
      image = _cart_item_image(item)
      items.append({
         'product_id': item.product_id,
         'name': item.product.title,
         'price': str(item.product.effective_price),
         'quantity': item.quantity,
         'image_url': image.image.url if image and image.image else '',
         'remove_url': reverse('shop:remove_from_cart', kwargs={'product_id': item.product_id}),
      })
      total_quantity += item.quantity

   return {'items': items, 'total_quantity': total_quantity}


@login_required
@require_GET
def cart(request):
   items = _active_cart_items(request.user)
   subtotal = total = selected_quantity = 0

   for item in items:
      product = item.product
      item.display_image = _cart_item_image(item)
      item.exceeds_stock = product.is_in_stock and item.quantity > product.stock
      item.can_increase = product.is_in_stock and item.quantity < product.stock
      item.can_decrease = product.is_in_stock and item.quantity > 1
      item.previous_quantity = min(item.quantity - 1, product.stock)
      item.next_quantity = item.quantity + 1
      # A product that sold out cannot be bought, so it never counts in the totals.
      item.counts_in_total = item.is_selected and product.is_in_stock
      if item.counts_in_total:
         subtotal += product.price * item.quantity
         total += product.effective_price * item.quantity
         selected_quantity += item.quantity

   return render(request, './main/cart.html', {
      'items': items,
      'subtotal': subtotal,
      'discount': subtotal - total,
      'total': total,
      'selected_quantity': selected_quantity,
   })


@require_GET
def cart_summary(request):
   if not request.user.is_authenticated:
      return JsonResponse({'items': [], 'total_quantity': 0})

   return JsonResponse(_cart_data(request.user))


@require_POST
def add_to_cart(request, product_id):
   if not request.user.is_authenticated:
      return JsonResponse({'error': 'Please sign in to add products to your cart.'}, status=401)

   try:
      requested_quantity = max(1, int(request.POST.get('quantity', 1)))
   except (TypeError, ValueError):
      requested_quantity = 1

   with transaction.atomic():
      product = get_object_or_404(Product.objects.published().select_for_update(), pk=product_id)
      if not product.has_stock or product.stock < 1:
         return JsonResponse({'error': 'This product is currently out of stock.'}, status=409)
      if requested_quantity > product.stock:
         return JsonResponse({'error': f'Only {product.stock} item(s) available.'}, status=409)

      cart, _ = Cart.objects.get_or_create(user=request.user, status=Cart.Status.ACTIVE)
      item, created = CartItem.objects.select_for_update().get_or_create(
         cart=cart,
         product=product,
         defaults={'quantity': requested_quantity},
      )

      if not created:
         new_quantity = item.quantity + requested_quantity
         if new_quantity > product.stock:
            return JsonResponse({'error': f'Only {product.stock} item(s) available.'}, status=409)
         item.quantity = new_quantity
         item.save(update_fields=['quantity', 'updated_at'])

   return JsonResponse(_cart_data(request.user))


@require_POST
def remove_from_cart(request, product_id):
   if not request.user.is_authenticated:
      return JsonResponse({'error': 'Please sign in to manage your cart.'}, status=401)

   with transaction.atomic():
      item = get_object_or_404(
         CartItem.objects.select_for_update(),
         cart__user=request.user,
         cart__status=Cart.Status.ACTIVE,
         product_id=product_id,
      )
      item.delete()

   return JsonResponse(_cart_data(request.user))


@require_POST
def update_cart_item(request, product_id):
   if not request.user.is_authenticated:
      return JsonResponse({'error': 'Please sign in to manage your cart.'}, status=401)

   try:
      quantity = int(request.POST.get('quantity', ''))
   except ValueError:
      quantity = 0
   if quantity < 1:
      return JsonResponse({'error': 'Please choose a valid quantity.'}, status=400)

   with transaction.atomic():
      product = get_object_or_404(Product.objects.published().select_for_update(), pk=product_id)
      item = get_object_or_404(
         CartItem.objects.select_for_update(),
         cart__user=request.user,
         cart__status=Cart.Status.ACTIVE,
         product=product,
      )
      if not product.is_in_stock:
         return JsonResponse({'error': 'This product is currently out of stock.'}, status=409)
      if quantity > product.stock:
         return JsonResponse({'error': f'Only {product.stock} item(s) available.'}, status=409)
      item.quantity = quantity
      item.save(update_fields=['quantity', 'updated_at'])

   return JsonResponse(_cart_data(request.user))


@require_POST
def select_cart_item(request, product_id):
   if not request.user.is_authenticated:
      return JsonResponse({'error': 'Please sign in to manage your cart.'}, status=401)

   selected = request.POST.get('selected')
   if selected not in ('true', 'false'):
      return JsonResponse({'error': 'Please choose a valid selection.'}, status=400)

   with transaction.atomic():
      item = get_object_or_404(
         CartItem.objects.select_for_update(),
         cart__user=request.user,
         cart__status=Cart.Status.ACTIVE,
         product_id=product_id,
      )
      item.is_selected = selected == 'true'
      item.save(update_fields=['is_selected', 'updated_at'])

   return JsonResponse(_cart_data(request.user))


def calculate_rating(all_products):
    for prod in all_products:
        rate = prod.rating
        full_star = int(rate)
        half_star = rate - full_star > 0.4

        prod.full_star = full_star
        prod.half_star = half_star
        prod.star_range = range(5)
