from . import address_views, role_views, views
from django.urls import path
from django.contrib.auth import views as auth_views
from .authentication import views as authentication_views

app_name = 'shop'

urlpatterns = [
   path('', views.home, name='home'),
   path('about/', views.about, name='about'),
   path('products/', views.products, name='products'),
   path('products/<int:product_id>/', views.product_detail, name='product_detail'),
   path('products/<int:product_id>/reviews/', views.submit_review, name='submit_review'),
   path('cart/', views.cart, name='cart'),
   path('cart/summary/', views.cart_summary, name='cart_summary'),
   path('cart/add/<int:product_id>/', views.add_to_cart, name='add_to_cart'),
   path('cart/remove/<int:product_id>/', views.remove_from_cart, name='remove_from_cart'),
   path('cart/update/<int:product_id>/', views.update_cart_item, name='update_cart_item'),
   path('cart/select/<int:product_id>/', views.select_cart_item, name='select_cart_item'),

   path('register/', authentication_views.register, name='register'),
   path('login/', authentication_views.login_view, name='login'),
   path('logout/', authentication_views.logout_view, name='logout'),
   path('verify-email/', authentication_views.verify_email, name='verify_email'),
   path('verify-email/resend/', authentication_views.resend_verification, name='resend_verification'),

   path('password/reset/', authentication_views.password_reset_request, name='password_reset'),
   path('password/change/', authentication_views.password_change, name='password_change'),
   path(
      'password/reset/<uidb64>/<token>/',
      authentication_views.ValidatedPasswordResetConfirmView.as_view(),
      name='password_reset_confirm',
   ),
   path(
      'password/reset/complete/',
      auth_views.PasswordResetCompleteView.as_view(template_name='auth/password_reset_complete.html'),
      name='password_reset_complete',
   ),

   path('dashboard/', authentication_views.dashboard, name='dashboard'),
   path('dashboard/account_security', authentication_views.account_security, name='account_security'),
   path('dashboard/admin/', authentication_views.admin_panel, name='admin_panel'),
   path('dashboard/admin/orders/', authentication_views.admin_orders, name='admin_orders'),
   path('dashboard/admin/reviews/', authentication_views.admin_reviews, name='admin_reviews'),
   path('dashboard/admin/reviews/<int:review_id>/', authentication_views.admin_review_detail, name='admin_review_detail'),
   path('dashboard/admin/reviews/<int:review_id>/action/', authentication_views.admin_review_action, name='admin_review_action'),
   path('dashboard/admin/products/', authentication_views.admin_products, name='admin_products'),
   path('dashboard/admin/categories/', authentication_views.admin_categories, name='admin_categories'),
   path('dashboard/admin/users/', authentication_views.admin_users, name='admin_users'),
   path('dashboard/admin/roles/', role_views.admin_roles, name='admin_roles'),

   path('dashboard/addresses/', address_views.addresses, name='addresses'),
   path('dashboard/addresses/new/', address_views.address_form, name='address_new'),
   path('dashboard/addresses/<int:address_id>/edit/', address_views.address_form, name='address_edit'),
   path('dashboard/addresses/<int:address_id>/default/', address_views.address_default, name='address_default'),
   path('dashboard/addresses/<int:address_id>/delete/', address_views.address_delete, name='address_delete'),

   path('email/change/', authentication_views.email_change, name='email_change'),
   path('email/change/verify/', authentication_views.verify_email_change, name='verify_email_change'),
]
