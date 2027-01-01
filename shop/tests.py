from datetime import timedelta
import re

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.text import Truncator

from .authentication.authorization import get_owned_object_or_404, require_permission
from .authentication.services import ChallengeError, issue_email_challenge, verify_email_challenge
from .models import (
   Address,
   Cart,
   CartItem,
   Category,
   EmailVerificationChallenge,
   InventoryReservation,
   Order,
   OrderItem,
   PaymentAttempt,
   Product,
   ProductImage,
   Review,
   Refund,
   StockMovement,
)
from .signals import create_business_groups


class DomainConstraintTests(TestCase):
   def setUp(self):
      self.user = get_user_model().objects.create_user(username='domain-user', password='test-password')
      self.category = Category.objects.create(title='Test', slug='test', category_image='upload/category/test.jpg')
      self.product = Product.objects.create(
         title='Test product',
         slug='test-product',
         category_title=self.category,
         price=1000,
         discounted_price=900,
         stock=10,
      )

   def assert_integrity_error(self, callback):
      with self.assertRaises(IntegrityError):
         with transaction.atomic():
            callback()

   def order(self):
      return Order.objects.create(
         user=self.user,
         buyer_name='Test User',
         buyer_email='test@example.com',
         buyer_phone='09120000000',
         recipient_name='Test User',
         recipient_phone='09120000000',
         shipping_country='IR',
         shipping_province='Tehran',
         shipping_city='Tehran',
         shipping_address='Main street',
         shipping_postal_code='1234567890',
         subtotal_amount=900,
         total_amount=900,
      )

   def test_address_limit_and_one_default(self):
      Address.objects.create(
         user=self.user,
         title='Home',
         recipient_name='Test User',
         recipient_phone='09120000000',
         province='Tehran',
         city='Tehran',
         street_address='Main street',
         postal_code='1234567890',
         is_default=True,
      )
      self.assert_integrity_error(lambda: Address.objects.create(
         user=self.user,
         title='Second default',
         recipient_name='Test User',
         recipient_phone='09120000000',
         province='Tehran',
         city='Tehran',
         street_address='Second street',
         postal_code='1234567890',
         is_default=True,
      ))
      for number in (2, 3):
         Address.objects.create(
            user=self.user,
            title=f'Address {number}',
            recipient_name='Test User',
            recipient_phone='09120000000',
            province='Tehran',
            city='Tehran',
            street_address=f'Street {number}',
            postal_code='1234567890',
         )
      with self.assertRaises(ValidationError):
         Address.objects.create(
            user=self.user,
            title='Fourth',
            recipient_name='Test User',
            recipient_phone='09120000000',
            province='Tehran',
            city='Tehran',
            street_address='Fourth street',
            postal_code='1234567890',
         )

   def test_category_hierarchy_cycle_is_rejected_by_validation(self):
      parent = Category.objects.create(title='Parent', slug='parent', category_image='upload/category/parent.jpg')
      child = Category.objects.create(title='Child', slug='child', parent=parent, category_image='upload/category/child.jpg')
      parent.parent = child
      with self.assertRaises(ValidationError):
         parent.full_clean()

   def test_cart_has_one_active_instance_and_unique_product_lines(self):
      Cart.objects.create(user=self.user)
      self.assert_integrity_error(lambda: Cart.objects.create(user=self.user))
      cart = Cart.objects.get(user=self.user, status=Cart.Status.ACTIVE)
      CartItem.objects.create(cart=cart, product=self.product, quantity=1)
      self.assert_integrity_error(lambda: CartItem.objects.create(cart=cart, product=self.product, quantity=1))

   def test_product_image_has_one_primary_image(self):
      ProductImage.objects.create(product=self.product, image='upload/product/one.jpg', is_primary=True)

      self.assert_integrity_error(lambda: ProductImage.objects.create(
         product=self.product,
         image='upload/product/two.jpg',
         is_primary=True,
      ))

   def test_order_item_keeps_product_snapshot(self):
      order = self.order()

      item = OrderItem.objects.create(
         order=order,
         product=self.product,
         product_title=self.product.title,
         unit_price=900,
         original_unit_price=1000,
         quantity=1,
         line_total=900,
      )

      self.product.title = 'Changed product'
      self.product.save(update_fields=['title'])
      item.refresh_from_db()
      self.assertEqual(item.product_title, 'Test product')

   def test_payment_attempt_and_refund_idempotency(self):
      order = self.order()

      attempt = PaymentAttempt.objects.create(order=order, gateway='test', amount=900, idempotency_key='payment-1')
      self.assert_integrity_error(lambda: PaymentAttempt.objects.create(
         order=order, gateway='test', amount=900, idempotency_key='payment-1'
      ))

      self.assert_integrity_error(lambda: Refund.objects.create(
         payment_attempt=attempt, amount=0, idempotency_key='refund-1'
      ))

   def test_stock_movement_and_reservation_quantities_are_valid(self):
      self.assert_integrity_error(lambda: StockMovement.objects.create(
         product=self.product,
         quantity_delta=0,
         movement_type=StockMovement.MovementType.ADJUSTMENT,
         idempotency_key='movement-1',
      ))
      item = OrderItem.objects.create(
         order=self.order(),
         product=self.product,
         product_title=self.product.title,
         unit_price=900,
         original_unit_price=1000,
         quantity=1,
         line_total=900,
      )
      self.assert_integrity_error(lambda: InventoryReservation.objects.create(
         order_item=item,
         product=self.product,
         quantity=0,
         expires_at=timezone.now() + timedelta(minutes=10),
      ))


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AuthenticationTests(TestCase):
   password = 'A-strong-password-987!'

   def setUp(self):
      cache.clear()

   def _register(self, **overrides):
      data = {
         'first_name': 'Ada',
         'last_name': 'Lovelace',
         'email': 'ada@example.com',
         'password': self.password,
         'password_confirmation': self.password,
      }
      data.update(overrides)
      return self.client.post('/register/', data)

   def _code(self):
      match = re.search(r'\b(\d{6})\b', mail.outbox[-1].body)
      self.assertIsNotNone(match)
      return match.group(1)

   def _active_user(self, email='active@example.com'):
      return get_user_model().objects.create_user(
         username=f'user-{email}', email=email, password=self.password, is_active=True,
      )

   def test_registration_hashes_password_and_creates_inactive_user(self):
      response = self._register()
      self.assertEqual(response.status_code, 302)
      user = get_user_model().objects.get(email='ada@example.com')
      self.assertFalse(user.is_active)
      self.assertTrue(user.check_password(self.password))
      self.assertNotEqual(user.password, self.password)
      challenge = EmailVerificationChallenge.objects.get(user=user)
      self.assertNotIn(self._code(), challenge.code_digest)

   def test_registration_invalid_email_returns_form_error_instead_of_server_error(self):
      response = self._register(email='not-an-email')
      self.assertEqual(response.status_code, 400)
      self.assertContains(response, 'Enter a valid email address.', status_code=400)

   def test_registration_rejects_case_insensitive_duplicate_email(self):
      self._active_user('Ada@Example.com')
      response = self._register(email='ada@example.com')
      self.assertEqual(response.status_code, 302)
      self.assertEqual(get_user_model().objects.filter(email__iexact='ada@example.com').count(), 1)

   def test_database_rejects_case_insensitive_duplicate_email(self):
      self._active_user('unique@example.com')
      with self.assertRaises(IntegrityError):
         with transaction.atomic():
            self._active_user('UNIQUE@example.com')

   def test_email_verification_activates_user_and_prevents_replay(self):
      self._register()
      code = self._code()
      response = self.client.post('/verify-email/', {'email': 'ADA@example.com', 'code': code})
      self.assertEqual(response.status_code, 302)
      user = get_user_model().objects.get(email='ada@example.com')
      self.assertTrue(user.is_active)
      challenge = EmailVerificationChallenge.objects.get(user=user)
      self.assertIsNotNone(challenge.consumed_at)
      self.client.logout()
      replay = self.client.post('/verify-email/', {'email': 'ada@example.com', 'code': code})
      self.assertEqual(replay.status_code, 400)

   def test_expired_or_exhausted_code_is_rejected(self):
      self._register()
      user = get_user_model().objects.get(email='ada@example.com')
      challenge = EmailVerificationChallenge.objects.get(user=user)
      challenge.expires_at = timezone.now() - timedelta(seconds=1)
      challenge.save(update_fields=['expires_at'])
      self.assertEqual(self.client.post('/verify-email/', {'email': user.email, 'code': self._code()}).status_code, 400)
      self.assertFalse(user.is_active)

      challenge.expires_at = timezone.now() + timedelta(minutes=5)
      challenge.save(update_fields=['expires_at', 'consumed_at'])
      for _ in range(5):
         with self.assertRaises(ChallengeError):
            verify_email_challenge(
               email=user.email,
               code='000000',
               purpose=EmailVerificationChallenge.Purpose.REGISTRATION,
            )
      challenge.refresh_from_db()
      self.assertEqual(challenge.attempts, 5)
      self.assertIsNotNone(challenge.consumed_at)

   def test_resend_cooldown_does_not_issue_a_second_code(self):
      self._register()
      self.assertEqual(EmailVerificationChallenge.objects.count(), 1)
      response = self.client.post('/verify-email/resend/', {'email': 'ada@example.com'})
      self.assertEqual(response.status_code, 302)
      self.assertEqual(EmailVerificationChallenge.objects.count(), 1)

   def test_login_rejects_unverified_or_disabled_users_and_rotates_session(self):
      self._register()
      self.assertEqual(self.client.post('/login/', {'email': 'ada@example.com', 'password': self.password}).status_code, 400)
      active_user = self._active_user()
      active_user.is_active = False
      active_user.save(update_fields=['is_active'])
      self.assertEqual(self.client.post('/login/', {'email': active_user.email, 'password': self.password}).status_code, 400)
      active_user.is_active = True
      active_user.save(update_fields=['is_active'])
      session = self.client.session
      session['pre_login'] = 'value'
      session.save()
      old_session_key = session.session_key
      response = self.client.post('/login/', {'email': active_user.email, 'password': self.password})
      self.assertEqual(response.status_code, 302)
      self.assertNotEqual(self.client.session.session_key, old_session_key)

   def _ban(self, user):
      user.is_active = False
      user.save(update_fields=['is_active'])
      # Move past the resend cooldown so it cannot hide the behaviour under test.
      EmailVerificationChallenge.objects.filter(user=user).update(sent_at=timezone.now() - timedelta(minutes=2))
      mail.outbox.clear()

   def test_banned_verified_user_cannot_reactivate_with_resend(self):
      self._register()
      self.client.post('/verify-email/', {'code': self._code()})
      user = get_user_model().objects.get(email='ada@example.com')
      self.assertTrue(user.is_active)
      self.client.logout()
      self._ban(user)

      response = self.client.post('/verify-email/resend/', {'email': user.email})
      self.assertRedirects(response, '/verify-email/')
      self.assertEqual(mail.outbox, [])
      user.refresh_from_db()
      self.assertFalse(user.is_active)

   def test_banned_user_created_outside_registration_cannot_reactivate(self):
      user = self._active_user()
      self._ban(user)
      self.client.post('/verify-email/resend/', {'email': user.email})
      self.assertEqual(mail.outbox, [])

   def test_banned_user_cannot_use_an_outstanding_code(self):
      user = self._active_user()
      issue_email_challenge(user=user, purpose=EmailVerificationChallenge.Purpose.REGISTRATION)
      code = self._code()
      self._ban(user)
      with self.assertRaises(ChallengeError):
         verify_email_challenge(
            email=user.email, code=code, purpose=EmailVerificationChallenge.Purpose.REGISTRATION,
         )
      user.refresh_from_db()
      self.assertFalse(user.is_active)

   def test_user_activated_by_admin_then_banned_cannot_reactivate(self):
      self._register()
      user = get_user_model().objects.get(email='ada@example.com')
      user.is_active = True
      user.save()
      self._ban(user)
      self.client.post('/verify-email/resend/', {'email': user.email})
      self.assertEqual(mail.outbox, [])

   def test_unverified_user_can_still_resend_and_activate(self):
      self._register()
      user = get_user_model().objects.get(email='ada@example.com')
      EmailVerificationChallenge.objects.filter(user=user).update(sent_at=timezone.now() - timedelta(minutes=2))
      mail.outbox.clear()
      self.client.post('/verify-email/resend/', {'email': user.email})
      self.assertEqual(len(mail.outbox), 1)
      self.client.post('/verify-email/', {'code': self._code()})
      user.refresh_from_db()
      self.assertTrue(user.is_active)

   def test_password_change_updates_password_and_keeps_current_session(self):
      user = self._active_user()
      self.client.force_login(user)
      response = self.client.post('/password/change/', {
         'old_password': self.password,
         'new_password1': 'Another-strong-password-123!',
         'new_password2': 'Another-strong-password-123!',
      })
      self.assertEqual(response.status_code, 302)
      user.refresh_from_db()
      self.assertTrue(user.check_password('Another-strong-password-123!'))
      self.assertIn('_auth_user_id', self.client.session)

   def test_password_reset_uses_django_single_use_token_flow(self):
      user = self._active_user()
      response = self.client.post('/password/reset/', {'email': user.email})
      self.assertEqual(response.status_code, 302)
      self.assertEqual(len(mail.outbox), 1)
      reset_path = re.search(r'https?://testserver([^\s]+)', mail.outbox[0].body).group(1)
      response = self.client.get(reset_path, follow=True)
      self.assertEqual(response.status_code, 200)
      response = self.client.post(response.request['PATH_INFO'], {
         'new_password1': 'Reset-strong-password-123!',
         'new_password2': 'Reset-strong-password-123!',
      }, follow=True)
      self.assertEqual(response.status_code, 200)
      user.refresh_from_db()
      self.assertTrue(user.check_password('Reset-strong-password-123!'))

   def test_email_change_requires_a_verified_otp(self):
      user = self._active_user()
      self.client.force_login(user)
      response = self.client.post('/email/change/', {
         'email': 'changed@example.com', 'current_password': self.password,
      })
      self.assertEqual(response.status_code, 302)
      response = self.client.post('/email/change/verify/', {
         'email': 'changed@example.com', 'code': self._code(),
      })
      self.assertEqual(response.status_code, 302)
      user.refresh_from_db()
      self.assertEqual(user.email, 'changed@example.com')

   def test_csrf_is_required_for_login_post(self):
      user = self._active_user()
      csrf_client = Client(enforce_csrf_checks=True)
      response = csrf_client.post('/login/', {'email': user.email, 'password': self.password})
      self.assertEqual(response.status_code, 403)

   def test_login_rate_limit_and_pydantic_unexpected_field(self):
      for _ in range(5):
         self.client.post('/login/', {'email': 'nobody@example.com', 'password': self.password})
      response = self.client.post('/login/', {'email': 'nobody@example.com', 'password': self.password})
      self.assertEqual(response.status_code, 429)
      invalid = self.client.post('/register/', {
         'first_name': 'Ada', 'last_name': 'Lovelace', 'email': 'new@example.com',
         'password': self.password, 'password_confirmation': self.password, 'unexpected': 'no',
      })
      self.assertEqual(invalid.status_code, 400)

   def test_permission_and_ownership_helpers_deny_by_default(self):
      owner = self._active_user('owner@example.com')
      other = self._active_user('other@example.com')
      address = Address.objects.create(
         user=owner, title='Home', recipient_name='Owner', recipient_phone='09120000000',
         province='Tehran', city='Tehran', street_address='Street', postal_code='1234567890',
      )
      with self.assertRaises(Exception):
         require_permission(other, 'shop.change_order')
      with self.assertRaises(Http404):
         get_owned_object_or_404(Address, user=other, pk=address.pk)

   def test_business_groups_are_created_without_assigning_them_to_users(self):
      self.assertEqual(
         set(Group.objects.filter(name__in={'Admin', 'Manager', 'Product Creator', 'Order Manager', 'Support'}).values_list('name', flat=True)),
         {'Admin', 'Manager', 'Product Creator', 'Order Manager', 'Support'},
      )
      self.assertTrue(Group.objects.get(name='Admin').permissions.filter(content_type__app_label='shop').exists())
      self.assertTrue(Group.objects.get(name='Manager').permissions.filter(codename='change_order').exists())


class ReviewTests(TestCase):
   def setUp(self):
      self.user = get_user_model().objects.create_user(
         username='review-user', email='review@example.com', password='Review-password-123!', is_active=True,
      )
      self.staff = get_user_model().objects.create_user(
         username='review-staff', email='staff@example.com', password='Review-password-123!', is_staff=True,
      )
      self.staff.groups.add(Group.objects.get(name='Manager'))
      self.category = Category.objects.create(
         title='Review category', slug='review-category', category_image='upload/category/reviews.jpg',
      )
      self.product = Product.objects.create(
         title='Review product', slug='review-product', category_title=self.category, price=1000, stock=4,
         status='PUBLISHED',
      )

   def test_authenticated_submission_is_pending_and_visible_only_to_admin(self):
      self.client.force_login(self.user)
      response = self.client.post(
         f'/products/{self.product.pk}/reviews/',
         {'content': 'This is a useful product review.'},
      )
      self.assertEqual(response.status_code, 302)
      review = Review.objects.get()
      self.assertEqual(review.status, Review.Status.PENDING)
      self.assertNotContains(self.client.get(f'/products/{self.product.pk}/'), review.content)

      self.client.force_login(self.staff)
      response = self.client.get('/dashboard/admin/reviews/')
      self.assertEqual(response.status_code, 200)
      # The list shows only the start of the text; the detail page shows all of it.
      self.assertContains(response, Truncator(review.content).chars(20))
      self.assertContains(self.client.get(f'/dashboard/admin/reviews/{review.pk}/'), review.content)

   def test_duplicate_active_submission_is_rejected(self):
      self.client.force_login(self.user)
      payload = {'content': 'This is a useful product review.'}
      self.client.post(f'/products/{self.product.pk}/reviews/', payload)
      response = self.client.post(f'/products/{self.product.pk}/reviews/', payload)
      self.assertEqual(response.status_code, 302)
      self.assertEqual(Review.objects.filter(product=self.product, user=self.user).count(), 1)

   def test_staff_can_approve_and_customers_can_then_see_review(self):
      review = Review.objects.create(product=self.product, user=self.user, content='Approved product review.')
      self.client.force_login(self.staff)
      response = self.client.post(
         f'/dashboard/admin/reviews/{review.pk}/action/',
         {'action': 'approve', 'next': '/dashboard/admin/reviews/'},
      )
      self.assertEqual(response.status_code, 302)
      review.refresh_from_db()
      self.assertEqual(review.status, Review.Status.APPROVED)

      response = self.client.get(f'/products/{self.product.pk}/')
      self.assertContains(response, review.content)

   def test_non_staff_cannot_manage_reviews(self):
      review = Review.objects.create(product=self.product, user=self.user, content='Private pending review.')
      self.client.force_login(self.user)
      self.assertEqual(self.client.get('/dashboard/admin/reviews/').status_code, 403)
      self.assertEqual(
         self.client.post(f'/dashboard/admin/reviews/{review.pk}/action/', {'action': 'approve'}).status_code,
         403,
      )


class AdminPanelPermissionTests(TestCase):
   """The panel must follow each group's permissions, not only `is_staff`."""

   sections = ('orders', 'products', 'categories', 'reviews', 'users')
   allowed_sections = {
      'Admin': {'orders', 'products', 'categories', 'reviews', 'users'},
      'Manager': {'orders', 'products', 'categories', 'reviews', 'users'},
      'Product Creator': {'products', 'categories'},
      'Order Manager': {'orders'},
      'Support': {'orders'},
      None: set(),
   }

   def setUp(self):
      self.customer = get_user_model().objects.create_user(
         username='customer', email='customer@example.com', password='Panel-password-123!',
      )
      category = Category.objects.create(title='Panel category', slug='panel', category_image='upload/category/p.jpg')
      self.product = Product.objects.create(title='Panel product', category_title=category, price=1000)
      self.review = Review.objects.create(product=self.product, user=self.customer, content='Secret pending text')

   def _login_staff(self, group):
      user = get_user_model().objects.create_user(
         username=f'staff-{group}', email=f'{group or "none"}@example.com'.replace(' ', '-'),
         password='Panel-password-123!', is_staff=True,
      )
      if group:
         user.groups.add(Group.objects.get(name=group))
      self.client.force_login(user)
      return user

   def _act(self, action):
      return self.client.post(f'/dashboard/admin/reviews/{self.review.pk}/action/', {'action': action})

   def test_each_group_opens_only_its_sections(self):
      for group, allowed in self.allowed_sections.items():
         self._login_staff(group)
         for section in self.sections:
            with self.subTest(group=group, section=section):
               response = self.client.get(f'/dashboard/admin/{section}/')
               self.assertEqual(response.status_code, 200 if section in allowed else 403)

   def test_panel_shows_only_permitted_links_and_data(self):
      for group, allowed in self.allowed_sections.items():
         self._login_staff(group)
         response = self.client.get('/dashboard/admin/')
         self.assertEqual(response.status_code, 200)
         html = response.content.decode()
         for section in self.sections:
            with self.subTest(group=group, section=section):
               self.assertEqual(f'/dashboard/admin/{section}/' in html, section in allowed)
         with self.subTest(group=group):
            self.assertEqual(self.review.content in html, 'reviews' in allowed)

   def test_support_cannot_change_or_read_reviews(self):
      self._login_staff('Support')
      self.assertEqual(self.client.get(f'/dashboard/admin/reviews/{self.review.pk}/').status_code, 403)
      for action in ('approve', 'reject', 'delete'):
         self.assertEqual(self._act(action).status_code, 403)
      self.review.refresh_from_db()
      self.assertEqual(self.review.status, Review.Status.PENDING)

   def test_manager_can_reject_but_not_delete(self):
      self._login_staff('Manager')
      page = self.client.get(f'/dashboard/admin/reviews/{self.review.pk}/')
      self.assertContains(page, 'value="reject"')
      self.assertNotContains(page, 'value="delete"')
      self.assertEqual(self._act('delete').status_code, 403)
      self.assertEqual(self._act('reject').status_code, 302)
      self.review.refresh_from_db()
      self.assertEqual(self.review.status, Review.Status.REJECTED)

   def test_admin_group_and_superuser_can_delete(self):
      self._login_staff('Admin')
      self.assertEqual(self._act('delete').status_code, 302)
      self.assertFalse(Review.objects.exists())
      self.review = Review.objects.create(product=self.product, user=self.customer, content='Another')
      self.client.force_login(get_user_model().objects.create_superuser('root', 'root@example.com', 'Panel-password-123!'))
      self.assertEqual(self._act('delete').status_code, 302)
      self.assertFalse(Review.objects.exists())

   def test_migrate_keeps_manual_group_changes(self):
      support = Group.objects.get(name='Support')
      support.permissions.add(Permission.objects.get(codename='view_product'))
      support.permissions.remove(Permission.objects.get(codename='view_address'))
      create_business_groups(sender=apps.get_app_config('shop'))
      codenames = set(support.permissions.values_list('codename', flat=True))
      self.assertIn('view_product', codenames)
      self.assertNotIn('view_address', codenames)


class ProductVisibilityTests(TestCase):
   """Customers may only reach products that are published and not deleted."""

   def setUp(self):
      self.user = get_user_model().objects.create_user(
         username='shopper', email='shopper@example.com', password='Shopper-password-123!',
      )
      self.client.force_login(self.user)
      self.category = Category.objects.create(title='Visible', slug='visible', category_image='upload/category/v.jpg')
      self.published = self._product('Published item', status='PUBLISHED')
      self.hidden = [
         self._product('Draft item', status='DRAFT'),
         self._product('Archived item', status='ARCHIVED'),
         self._product('Deleted item', status='PUBLISHED', deleted_at=timezone.now()),
      ]

   def _product(self, title, **fields):
      return Product.objects.create(
         title=title, category_title=self.category, price=1000, stock=5, has_stock=True, **fields,
      )

   def test_home_and_list_show_only_published_products(self):
      for url in ('/', '/products/'):
         response = self.client.get(url)
         self.assertContains(response, self.published.title)
         for product in self.hidden:
            with self.subTest(url=url, product=product.title):
               self.assertNotContains(response, product.title)

   def test_hidden_products_cannot_be_opened_reviewed_or_added_to_cart(self):
      for product in self.hidden:
         with self.subTest(product=product.title):
            self.assertEqual(self.client.get(f'/products/{product.pk}/').status_code, 404)
            self.assertEqual(self.client.post(f'/products/{product.pk}/reviews/', {'content': 'A valid review.'}).status_code, 404)
            self.assertEqual(self.client.post(f'/cart/add/{product.pk}/').status_code, 404)
      self.assertFalse(Review.objects.exists())
      self.assertFalse(CartItem.objects.exists())

   def test_published_product_can_be_opened_and_added_to_cart(self):
      self.assertEqual(self.client.get(f'/products/{self.published.pk}/').status_code, 200)
      self.assertEqual(self.client.post(f'/cart/add/{self.published.pk}/').json()['total_quantity'], 1)

   def test_cart_hides_a_product_while_it_is_unpublished(self):
      self.client.post(f'/cart/add/{self.published.pk}/')
      Product.objects.filter(pk=self.published.pk).update(status='DRAFT')
      self.assertEqual(self.client.get('/cart/summary/').json(), {'items': [], 'total_quantity': 0})
      Product.objects.filter(pk=self.published.pk).update(status='PUBLISHED')
      self.assertEqual(self.client.get('/cart/summary/').json()['total_quantity'], 1)

   def test_admin_panel_still_lists_hidden_products(self):
      self.client.force_login(get_user_model().objects.create_superuser('root', 'root@example.com', 'Root-password-123!'))
      response = self.client.get('/dashboard/admin/products/')
      for product in self.hidden:
         self.assertContains(response, product.title)


class ProductPriceTests(TestCase):
   """List, detail page, cart and admin panel must agree on the price."""

   def setUp(self):
      self.user = get_user_model().objects.create_superuser('buyer', 'buyer@example.com', 'Buyer-password-123!')
      self.client.force_login(self.user)
      self.category = Category.objects.create(title='Priced', slug='priced', category_image='upload/category/p.jpg')

   def _check(self, *, is_sale, discounted_price, expected, on_sale):
      product = Product.objects.create(
         title='Priced item', category_title=self.category, price=7531, discounted_price=discounted_price,
         is_sale=is_sale, stock=5, has_stock=True, status='PUBLISHED',
      )
      self.assertEqual(product.effective_price, expected)
      shown = f'{expected:,}'
      # Only the detail page puts a dollar sign before the price.
      for url, sign in (('/', ''), ('/products/', ''), (f'/products/{product.pk}/', '$')):
         with self.subTest(url=url):
            response = self.client.get(url)
            self.assertContains(response, f'>{sign}{shown}<')
            self.assertNotContains(response, 'Toman')
            self.assertNotContains(response, '>None<')
            self.assertEqual('Discounted' in response.content.decode(), on_sale)
            if not on_sale:
               self.assertNotContains(response, '6,420')
      self.assertContains(self.client.get('/dashboard/admin/products/'), f'<td>${expected}</td>', html=True)
      cart = self.client.post(f'/cart/add/{product.pk}/').json()
      self.assertEqual(cart['items'][0]['price'], str(expected))

   def test_discount_applies_when_sale_is_on(self):
      self._check(is_sale=True, discounted_price=6420, expected=6420, on_sale=True)

   def test_discount_is_ignored_when_sale_is_off(self):
      self._check(is_sale=False, discounted_price=6420, expected=7531, on_sale=False)

   def test_sale_without_discounted_price_shows_normal_price(self):
      self._check(is_sale=True, discounted_price=None, expected=7531, on_sale=False)

   def test_product_without_sale_shows_normal_price(self):
      self._check(is_sale=False, discounted_price=None, expected=7531, on_sale=False)


class ReviewConflictTests(TestCase):
   """Approving an old review must not crash when a newer one is active."""

   def setUp(self):
      self.author = get_user_model().objects.create_user('author', 'author@example.com', 'Author-password-123!')
      self.client.force_login(
         get_user_model().objects.create_superuser('root', 'root@example.com', 'Root-password-123!')
      )
      category = Category.objects.create(title='Conflict', slug='conflict', category_image='upload/category/c.jpg')
      self.product = Product.objects.create(title='Conflict item', category_title=category, price=1000, status='PUBLISHED')
      self.old = self._review('Old review', Review.Status.REJECTED)

   def _review(self, content, status):
      return Review.objects.create(product=self.product, user=self.author, content=content, status=status)

   def _approve(self, review):
      return self.client.post(f'/dashboard/admin/reviews/{review.pk}/action/', {'action': 'approve'}, follow=True)

   def test_panel_reports_conflict_and_changes_nothing(self):
      for status in (Review.Status.PENDING, Review.Status.APPROVED):
         with self.subTest(newer=status):
            newer = self._review('New review', status)
            response = self._approve(self.old)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
               [str(message) for message in response.context['messages']],
               ['This customer already has another active review for this product.'],
            )
            self.assertContains(response, Review.ACTIVE_CONFLICT_MESSAGE)
            self.old.refresh_from_db()
            newer.refresh_from_db()
            self.assertEqual((self.old.status, newer.status), (Review.Status.REJECTED, status))
            newer.delete()

   def test_rejected_review_can_be_approved_without_a_conflict(self):
      self.assertEqual(self._approve(self.old).status_code, 200)
      self.old.refresh_from_db()
      self.assertEqual(self.old.status, Review.Status.APPROVED)

   def test_django_admin_reports_conflict(self):
      self._review('New review', Review.Status.PENDING)
      response = self.client.post(f'/admin/shop/review/{self.old.pk}/change/', {'status': 'APPROVED'})
      self.assertEqual(response.status_code, 200)
      self.assertContains(response, 'This customer already has another active review for this product.')
      self.old.refresh_from_db()
      self.assertEqual(self.old.status, Review.Status.REJECTED)


class CustomerCountTests(TestCase):
   def test_orders_and_reviews_are_counted_independently(self):
      User = get_user_model()
      buyer = User.objects.create_user('buyer', 'buyer@example.com', 'Buyer-password-123!')
      newcomer = User.objects.create_user('newcomer', 'newcomer@example.com', 'Buyer-password-123!')
      category = Category.objects.create(title='Counted', slug='counted', category_image='upload/category/c.jpg')
      for _ in range(3):
         Order.objects.create(
            user=buyer, buyer_name='Buyer', buyer_email=buyer.email, buyer_phone='09120000000',
            recipient_name='Buyer', recipient_phone='09120000000', shipping_country='IR',
            shipping_province='Tehran', shipping_city='Tehran', shipping_address='Street',
            shipping_postal_code='1234567890', subtotal_amount=1000, total_amount=1000,
         )
      for number in range(2):
         product = Product.objects.create(title=f'Counted {number}', category_title=category, price=1000)
         Review.objects.create(product=product, user=buyer, content='A counted review.')

      self.client.force_login(User.objects.create_superuser('root', 'root@example.com', 'Root-password-123!'))
      records = {user.pk: user for user in self.client.get('/dashboard/admin/users/').context['records']}
      self.assertEqual((records[buyer.pk].order_count, records[buyer.pk].review_count), (3, 2))
      self.assertEqual((records[newcomer.pk].order_count, records[newcomer.pk].review_count), (0, 0))

   def test_panel_counts_every_pending_order_although_it_lists_five(self):
      User = get_user_model()
      root = User.objects.create_superuser('root', 'root@example.com', 'Root-password-123!')
      for _ in range(7):
         Order.objects.create(
            user=root, buyer_name='Buyer', buyer_email=root.email, buyer_phone='09120000000',
            recipient_name='Buyer', recipient_phone='09120000000', shipping_country='IR',
            shipping_province='Tehran', shipping_city='Tehran', shipping_address='Street',
            shipping_postal_code='1234567890', subtotal_amount=1000, total_amount=1000,
         )
      self.client.force_login(root)
      response = self.client.get('/dashboard/admin/')
      self.assertEqual(len(response.context['pending_orders']), 5)
      self.assertEqual(response.context['pending_order_count'], 7)

   def test_order_facts_are_the_same_for_admin_and_support(self):
      User = get_user_model()
      buyer = User.objects.create_user('facts-buyer', 'facts-buyer@example.com', 'Facts-password-123!')
      now = timezone.now()
      for status, age in (
         ('PENDING', timedelta(0)), ('PENDING', timedelta(days=3, hours=2)), ('CONFIRMED', timedelta(days=5)),
         ('PROCESSING', timedelta(days=5)), ('COMPLETED', timedelta(days=9)), ('CANCELED', timedelta(days=9)),
      ):
         order = Order.objects.create(
            user=buyer, buyer_name='Buyer', buyer_email='buyer@example.com', buyer_phone='09120000000',
            recipient_name='Buyer', recipient_phone='09120000000', shipping_country='IR',
            shipping_province='Tehran', shipping_city='Tehran', shipping_address='Street',
            shipping_postal_code='1234567890', subtotal_amount=1000, total_amount=1000, status=status,
         )
         Order.objects.filter(pk=order.pk).update(created_at=now - age)

      for group in ('Admin', 'Support', 'Product Creator'):
         staff = User.objects.create_user(f'facts-{group}', f'{group[:3]}@example.com', 'Facts-password-123!', is_staff=True)
         staff.groups.add(Group.objects.get(name=group))
         self.client.force_login(staff)
         response = self.client.get('/dashboard/admin/')
         with self.subTest(group=group):
            if group == 'Product Creator':
               self.assertNotContains(response, 'admin-facts')
               continue
            facts = [response.context[key] for key in ('orders_today_count', 'pending_order_count', 'active_order_count')]
            self.assertEqual(facts, [1, 2, 2])
            self.assertContains(response, '<dd>3\xa0days</dd>', html=True)


class LoginThrottleTests(TestCase):
   password = 'Login-password-123!'

   def setUp(self):
      cache.clear()
      get_user_model().objects.create_user('member', 'member@example.com', self.password)

   def _login(self, password, email='member@example.com'):
      status = self.client.post('/login/', {'email': email, 'password': password}).status_code
      self.client.logout()
      return status

   def test_successful_logins_are_never_throttled(self):
      self.assertEqual([self._login(self.password) for _ in range(8)], [302] * 8)

   def test_failed_logins_are_throttled_even_with_the_right_password_afterwards(self):
      self.assertEqual([self._login('wrong') for _ in range(5)], [400] * 5)
      self.assertEqual(self._login(self.password), 429)

   def test_successful_login_does_not_erase_earlier_failures(self):
      get_user_model().objects.create_user('attacker', 'attacker@example.com', self.password)
      for _ in range(4):
         self._login('wrong')
      # Same IP address, but the attacker's own account logs in successfully.
      self.assertEqual(self._login(self.password, email='attacker@example.com'), 302)
      self.assertEqual(self._login('wrong'), 400)
      self.assertEqual(self._login('wrong'), 429)


class CartSummaryTests(TestCase):
   def setUp(self):
      self.user = get_user_model().objects.create_user('cart', 'cart@example.com', 'Cart-password-123!')
      self.client.force_login(self.user)
      self.category = Category.objects.create(title='Cart', slug='cart', category_image='upload/category/c.jpg')
      self.cart = Cart.objects.create(user=self.user)

   def _add(self, number):
      product = Product.objects.create(
         title=f'Cart item {number}', category_title=self.category, price=1250000, stock=5,
         has_stock=True, status='PUBLISHED',
      )
      CartItem.objects.create(cart=self.cart, product=product, quantity=1)
      return product

   def _query_count(self):
      with CaptureQueriesContext(connection) as queries:
         self.client.get('/cart/summary/')
      return len(queries)

   def test_query_count_does_not_grow_with_items(self):
      self._add(1)
      one_item = self._query_count()
      for number in range(2, 8):
         self._add(number)
      self.assertEqual(self._query_count(), one_item)

   def test_primary_image_is_preferred_then_the_first_image(self):
      with_primary, without_primary, without_images = self._add(1), self._add(2), self._add(3)
      ProductImage.objects.create(product=with_primary, image='a-first.jpg', sort_order=0)
      ProductImage.objects.create(product=with_primary, image='a-primary.jpg', sort_order=1, is_primary=True)
      ProductImage.objects.create(product=without_primary, image='b-second.jpg', sort_order=2)
      ProductImage.objects.create(product=without_primary, image='b-first.jpg', sort_order=1)
      images = {item['product_id']: item['image_url'] for item in self.client.get('/cart/summary/').json()['items']}
      self.assertTrue(images[with_primary.pk].endswith('a-primary.jpg'))
      self.assertTrue(images[without_primary.pk].endswith('b-first.jpg'))
      self.assertEqual(images[without_images.pk], '')


class CartPageTests(TestCase):
   def setUp(self):
      self.user = get_user_model().objects.create_user('buyer', 'buyer@example.com', 'Buyer-password-123!')
      self.client.force_login(self.user)
      self.category = Category.objects.create(title='Page', slug='page', category_image='upload/category/c.jpg')
      self.cart = Cart.objects.create(user=self.user)

   def _add(self, title='Hoodie', quantity=1, cart=None, **fields):
      values = {'price': 100, 'stock': 5, 'has_stock': True, 'status': 'PUBLISHED', **fields}
      product = Product.objects.create(title=title, category_title=self.category, **values)
      return CartItem.objects.create(cart=cart or self.cart, product=product, quantity=quantity)

   def _totals(self):
      context = self.client.get('/cart/').context
      return tuple(int(context[key]) for key in ('subtotal', 'discount', 'total', 'selected_quantity'))

   def _update(self, item, quantity):
      return self.client.post(f'/cart/update/{item.product_id}/', {'quantity': quantity})

   def _select(self, item, selected):
      return self.client.post(f'/cart/select/{item.product_id}/', {'selected': selected})

   def test_page_needs_login_and_handles_an_empty_cart(self):
      self.assertContains(self.client.get('/cart/'), 'Your cart is empty')
      self.assertRedirects(Client().get('/cart/'), '/login/?next=/cart/')

   def test_discount_is_counted_once_and_only_while_the_sale_is_on(self):
      self._add('On sale', quantity=2, price=100, discounted_price=80, is_sale=True)
      self._add('Sale is off', price=50, discounted_price=10, is_sale=False)
      self.assertEqual(self._totals(), (250, 40, 210, 3))
      response = self.client.get('/cart/')
      self.assertContains(response, '-20%', count=1)

   def test_only_selected_products_count_and_the_choice_is_saved(self):
      first, _ = self._add('First', price=100), self._add('Second', price=30)
      self.assertEqual(self._select(first, 'false').status_code, 200)
      self.assertEqual(self._totals(), (30, 0, 30, 1))
      self._select(first, 'true')
      self.assertEqual(self._totals(), (130, 0, 130, 2))
      self.assertEqual(self._select(first, 'maybe').status_code, 400)

   def test_quantity_must_be_positive_and_within_stock(self):
      item = self._add(stock=3)
      self.assertEqual(self._update(item, 3).json()['total_quantity'], 3)
      for quantity, status in ((4, 409), (0, 400), (-1, 400), ('abc', 400), ('', 400)):
         with self.subTest(quantity=quantity):
            self.assertEqual(self._update(item, quantity).status_code, status)
      item.refresh_from_db()
      self.assertEqual(item.quantity, 3)

   def test_sold_out_product_is_shown_but_never_counted(self):
      item = self._add('Sold out', stock=0, has_stock=False)
      self.assertContains(self.client.get('/cart/'), 'Out of Stock')
      self.assertEqual(self._totals(), (0, 0, 0, 0))
      self.assertEqual(self._update(item, 1).status_code, 409)

   def test_when_stock_drops_decrease_goes_straight_to_the_available_amount(self):
      self._add(quantity=5, stock=2)
      response = self.client.get('/cart/')
      self.assertContains(response, 'Only 2 available')
      self.assertContains(response, 'data-cart-quantity="2"')

   def test_another_users_cart_cannot_be_changed(self):
      other = get_user_model().objects.create_user('other', 'other@example.com', 'Other-password-123!')
      item = self._add(cart=Cart.objects.create(user=other))
      self.assertEqual(self._update(item, 2).status_code, 404)
      self.assertEqual(self._select(item, 'false').status_code, 404)
      item.refresh_from_db()
      self.assertEqual((item.quantity, item.is_selected), (1, True))

   def test_changes_need_post_login_and_a_csrf_token(self):
      item = self._add()
      strict = Client(enforce_csrf_checks=True)
      strict.force_login(self.user)
      for action, data in (('update', {'quantity': 2}), ('select', {'selected': 'false'})):
         url = f'/cart/{action}/{item.product_id}/'
         with self.subTest(action=action):
            self.assertEqual(self.client.get(url).status_code, 405)
            self.assertEqual(Client().post(url, data).status_code, 401)
            self.assertEqual(strict.post(url, data).status_code, 403)

   def test_query_count_does_not_grow_with_items(self):
      self._add('One')
      with CaptureQueriesContext(connection) as one:
         self.client.get('/cart/')
      for number in range(5):
         self._add(f'More {number}')
      with CaptureQueriesContext(connection) as many:
         self.client.get('/cart/')
      self.assertEqual(len(many), len(one))


class AddressPageTests(TestCase):
   def setUp(self):
      self.user = get_user_model().objects.create_user('home', 'home@example.com', 'Home-password-123!')
      self.client.force_login(self.user)

   def _data(self, **changes):
      return {
         'title': 'Home', 'recipient_name': 'Sara Demo', 'recipient_phone': '0912 000 0000',
         'province': 'Tehran', 'city': 'Tehran', 'street_address': 'Main street',
         'postal_code': '1234567890', **changes,
      }

   def _add(self, **changes):
      response = self.client.post('/dashboard/addresses/new/', self._data(**changes))
      self.assertRedirects(response, '/dashboard/addresses/')
      return self.user.addresses.latest('pk')

   def _defaults(self):
      return list(self.user.addresses.filter(is_default=True).values_list('title', flat=True))

   def test_first_address_is_the_main_one_and_shown_on_the_profile(self):
      self.assertContains(self.client.get('/dashboard/'), 'Add Address')
      address = self._add()
      self.assertTrue(address.is_default)
      self.assertEqual(address.recipient_phone, '09120000000')
      self.assertContains(self.client.get('/dashboard/'), 'Main street')

   def test_there_is_always_exactly_one_main_address(self):
      home = self._add()
      work = self._add(title='Work', is_default='on')
      self.assertEqual(self._defaults(), ['Work'])
      self.client.post(f'/dashboard/addresses/{home.pk}/default/')
      self.assertEqual(self._defaults(), ['Home'])
      self.client.post(f'/dashboard/addresses/{home.pk}/edit/', self._data(city='Shiraz'))
      self.assertEqual(self._defaults(), ['Home'])
      self.client.post(f'/dashboard/addresses/{home.pk}/delete/')
      self.assertEqual(self._defaults(), ['Work'])
      self.client.post(f'/dashboard/addresses/{work.pk}/delete/')
      self.assertFalse(self.user.addresses.exists())

   def test_only_three_addresses_can_be_saved(self):
      for title in ('One', 'Two', 'Three'):
         self._add(title=title)
      self.assertRedirects(self.client.post('/dashboard/addresses/new/', self._data()), '/dashboard/addresses/')
      self.assertEqual(self.user.addresses.count(), 3)

   def test_wrong_details_are_refused_and_persian_digits_are_converted(self):
      for change in ({'recipient_phone': 'abc'}, {'postal_code': '!'}, {'city': ' '}):
         with self.subTest(change=change):
            self.assertEqual(self.client.post('/dashboard/addresses/new/', self._data(**change)).status_code, 400)
      address = self._add(recipient_phone='۰۹۱۲۰۰۰۰۰۰۰', postal_code='۱۲۳۴۵۶۷۸۹۰')
      self.assertEqual((address.recipient_phone, address.postal_code), ('09120000000', '1234567890'))

   def test_postal_code_is_optional(self):
      address = self._add(postal_code='')
      self.assertEqual(address.postal_code, '')
      self.assertContains(self.client.get('/dashboard/addresses/'), 'Tehran, Tehran</p>')

   def test_another_users_address_cannot_be_reached(self):
      address = self._add()
      other = Client()
      other.force_login(get_user_model().objects.create_user('other', 'other@example.com', 'Other-password-123!'))
      for action in ('edit', 'default', 'delete'):
         with self.subTest(action=action):
            self.assertEqual(other.post(f'/dashboard/addresses/{address.pk}/{action}/', self._data()).status_code, 404)
      self.assertEqual(Client().get('/dashboard/addresses/').status_code, 302)
      self.assertTrue(Address.objects.filter(pk=address.pk).exists())


class ProductSearchTests(TestCase):
   def setUp(self):
      shoes = Category.objects.create(title='Shoes', slug='shoes', category_image='upload/category/s.jpg')
      for title, description, status in (
         ('Red Runner', 'Light and soft', 'PUBLISHED'),
         ('Blue Boot', 'Warm winter pair', 'PUBLISHED'),
         ('Red Draft', '', 'DRAFT'),
      ):
         Product.objects.create(title=title, description=description, category_title=shoes, price=10, status=status)

   def _titles(self, query):
      response = self.client.get('/products/', {'q': query})
      self.assertEqual(response.status_code, 200)
      return sorted(product.title for product in response.context['products'])

   def test_words_match_title_description_and_category(self):
      self.assertEqual(self._titles('RED'), ['Red Runner'])
      self.assertEqual(self._titles('winter'), ['Blue Boot'])
      self.assertEqual(self._titles('shoes'), ['Blue Boot', 'Red Runner'])
      self.assertEqual(self._titles('shoes soft'), ['Red Runner'])
      self.assertEqual(self._titles('  '), ['Blue Boot', 'Red Runner'])
      self.assertEqual(self._titles('red\x00'), ['Red Runner'])

   def test_no_result_is_explained_and_the_query_is_escaped(self):
      response = self.client.get('/products/', {'q': '<b>none</b>'})
      self.assertContains(response, 'Nothing matches your search')
      self.assertNotContains(response, '<b>none</b>')


class RolePageTests(TestCase):
   url = '/dashboard/admin/roles/'

   def setUp(self):
      User = get_user_model()
      self.owner = User.objects.create_superuser('owner', 'owner@example.com', 'Role-password-123!')
      self.user = User.objects.create_user('sara', 'sara@example.com', 'Role-password-123!')
      self.client.force_login(self.owner)

   def _save(self, role, user_id=None):
      response = self.client.post(self.url, {'user_id': user_id or self.user.pk, 'role': role})
      self.user.refresh_from_db()
      return response

   def _roles(self):
      return list(self.user.groups.values_list('name', flat=True))

   def test_role_opens_the_panel_and_replaces_the_old_one(self):
      with self.assertLogs('shop.security', 'INFO') as logs:
         self.assertRedirects(self._save('Manager'), self.url)
      self.assertIn(f'role_changed_to_manager_by_user_{self.owner.pk} user_id={self.user.pk}', ' '.join(logs.output))
      self._save('Support')
      self.assertEqual(self._roles(), ['Support'])
      self.assertTrue(self.user.is_staff)
      self.client.force_login(self.user)
      self.assertEqual(self.client.get('/dashboard/admin/orders/').status_code, 200)
      self.assertEqual(self.client.get('/dashboard/admin/users/').status_code, 403)

   def test_customer_loses_the_panel(self):
      self._save('Admin')
      self._save('Customer')
      self.assertEqual(self._roles(), [])
      self.assertFalse(self.user.is_staff)

   def test_only_the_owner_gives_roles(self):
      self._save('Admin')
      self.client.force_login(self.user)
      self.assertEqual(self.client.get(self.url).status_code, 403)
      self.assertEqual(self._save('Manager').status_code, 403)
      self.assertEqual(self._roles(), ['Admin'])
      self.assertNotContains(self.client.get('/dashboard/admin/'), self.url)

   def test_wrong_input_changes_nothing(self):
      for user_id, role in ((999999, 'Admin'), (10 ** 30, 'Admin'), ('abc', 'Admin'), (self.owner.pk, 'Customer'),
                            (self.user.pk, ''), (self.user.pk, 'Boss')):
         with self.subTest(user_id=user_id, role=role):
            self.assertEqual(self._save(role, user_id).status_code, 400)
      self.owner.refresh_from_db()
      self.assertTrue(self.owner.is_staff)
      self.assertEqual(self._roles(), [])

   def test_inactive_account_cannot_get_a_role(self):
      get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
      self.assertEqual(self._save('Admin').status_code, 400)
      self.assertFalse(self.user.is_staff)
      self.assertEqual(self._roles(), [])

   def test_users_tab_shows_the_id(self):
      self.assertContains(self.client.get('/dashboard/admin/users/'), f'<td>{self.user.pk}</td>', html=True)


class SmallFixTests(TestCase):
   def setUp(self):
      self.category = Category.objects.create(title='Shoes', category_image='upload/category/s.jpg')
      self.user = get_user_model().objects.create_superuser('root', 'root@example.com', 'Root-password-123!')

   def _product(self, **values):
      return Product.objects.create(**{
         'title': 'Runner', 'category_title': self.category, 'price': 50, 'stock': 3, 'has_stock': True,
         'status': 'PUBLISHED', **values,
      })

   def test_category_without_a_parent_is_valid(self):
      Category(title='New', category_image='upload/category/n.jpg').full_clean()
      self.category.parent = self.category
      with self.assertRaises(ValidationError):
         self.category.full_clean()

   def test_form_errors_are_readable_and_keep_what_was_typed(self):
      response = self.client.post('/register/', {
         'first_name': 'Sara', 'last_name': '', 'email': 'bad', 'password': 'short', 'password_confirmation': 'other',
      })
      for text in ('value="Sara"', 'value="bad"', 'This field is required.', 'Use at least 12 characters.', '>Enter a valid email address.'):
         self.assertContains(response, text, status_code=400)
      self.assertNotContains(response, 'Value error', status_code=400)
      self.assertNotContains(response, 'short"', status_code=400)
      self.assertContains(self.client.post('/login/', {'email': 'a@b.co', 'password': 'x'}), 'value="a@b.co"', status_code=400)

   def test_new_email_with_a_plus_sign_survives(self):
      self.client.force_login(self.user)
      email = 'sara+shop@example.com'
      response = self.client.post('/email/change/', {'email': email, 'current_password': 'Root-password-123!'}, follow=True)
      self.assertContains(response, f'value="{email}"')
      response = self.client.post('/email/change/verify/', {'email': email, 'code': 'abcdef'})
      self.assertContains(response, f'value="{email}"', status_code=400)
      code = mail.outbox[-1].body.split('code is: ')[1][:6]
      self.client.post('/email/change/verify/', {'email': email, 'code': code})
      self.user.refresh_from_db()
      self.assertEqual(self.user.email, email)

   def test_admin_search_survives_a_null_character(self):
      self.client.force_login(self.user)
      for section in ('orders', 'products', 'categories', 'users', 'reviews'):
         with self.subTest(section=section):
            self.assertEqual(self.client.get(f'/dashboard/admin/{section}/?q=%00').status_code, 200)

   def test_empty_stock_is_sold_out_everywhere(self):
      product = self._product(stock=0)
      self.assertNotContains(self.client.get('/products/'), 'data-add-to-cart')
      self.assertContains(self.client.get(f'/products/{product.pk}/'), 'Out of Stock')

   def test_detail_page_details(self):
      product = self._product(rating='3.5')
      ProductImage.objects.create(product=product, image='first.png')
      ProductImage.objects.create(product=product, image='main.png', sort_order=1, is_primary=True)
      Review.objects.create(product=product, user=self.user, content='A very good pair', status=Review.Status.APPROVED)
      response = self.client.get(f'/products/{product.pk}/')
      self.assertContains(response, 'id="product-main-image" src="/media/main.png"')
      self.assertContains(response, 'bi-star-half')
      self.assertNotContains(response, 'root@example.com')

   def test_home_links_categories_and_hides_deleted_ones(self):
      Category.objects.create(title='Gone', category_image='upload/category/g.jpg', deleted_at=timezone.now())
      response = self.client.get('/')
      self.assertContains(response, 'href="/products/?q=Shoes"')
      self.assertNotContains(response, 'Gone')
