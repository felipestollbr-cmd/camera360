import hashlib
import hmac
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from licensing.models import License, Sale, Vendor

from . import mercadopago
from .models import Order, Price, ResellerLead
from .services import STORE_SLUG, fulfill_order

User = get_user_model()

FAKE = dict(DEBUG=True, STORE_ALLOW_FAKE_PAYMENT=True, MERCADOPAGO_ACCESS_TOKEN="", MERCADOPAGO_WEBHOOK_SECRET="")
LIVE = dict(STORE_ALLOW_FAKE_PAYMENT=False, MERCADOPAGO_ACCESS_TOKEN="TEST-token", MERCADOPAGO_WEBHOOK_SECRET="s3cr3t")
PASSWORD = "uma-senha-bem-forte-42"


class Base(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user("ana@example.com", "ana@example.com", PASSWORD)
        self.price = Price.objects.create(package="photobooth", plan_type="month", amount=Decimal("99.90"))

    def order(self, **extra):
        data = dict(user=self.buyer, package=self.price.package, plan_type=self.price.plan_type,
                    amount=self.price.amount)
        data.update(extra)
        return Order.objects.create(**data)

    def activate(self, license_, machine):
        return self.client.post("/api/v1/license/activate",
                                {"license_key": license_.license_key, "hardware_id": machine},
                                content_type="application/json")


class PublicPagesTests(Base):
    def test_public_pages_open_without_login(self):
        for url in ["/", "/precos/", "/baixar/", "/revenda/", "/ajuda/", "/termos/", "/privacidade/",
                    "/produtos/giro360/", "/produtos/fotocabine/", "/produtos/pixelbloco/",
                    "/criar-conta/", "/accounts/login/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/produtos/inexistente/").status_code, 404)

    def test_trial_is_announced(self):
        expected = {"/": "Teste grátis", "/produtos/giro360/": "Teste grátis",
                    "/baixar/": "Testar grátis", "/ajuda/": "Existe teste grátis?"}
        for url, phrase in expected.items():
            self.assertContains(self.client.get(url), phrase, msg_prefix=url)

    def test_price_shows_only_when_published(self):
        page = self.client.get("/precos/").content.decode()
        self.assertIn("R$ 99,90", page)
        self.assertIn("Em breve", page)

    def test_reseller_lead_saved_once_and_bot_ignored(self):
        data = {"name": "Bia", "email": "bia@example.com", "phone": "11999999999"}
        self.client.post("/revenda/", data)
        self.client.post("/revenda/", data)
        self.assertEqual(ResellerLead.objects.count(), 1)
        self.client.post("/revenda/", dict(data, email="bot@example.com", website="http://spam"))
        self.assertEqual(ResellerLead.objects.count(), 1)


class SignupTests(Base):
    def test_signup_creates_buyer_and_follows_safe_next_only(self):
        data = {"name": "Carla Souza", "email": "Carla@Example.com", "password": PASSWORD,
                "password_again": PASSWORD, "accept": "on", "next": "https://golpe.example"}
        response = self.client.post("/criar-conta/", data)
        self.assertRedirects(response, "/minha-conta/", fetch_redirect_response=False)
        user = User.objects.get(username="carla@example.com")
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertIsNone(user.vendor_id)

    def test_duplicate_email_and_weak_password_rejected(self):
        base = {"name": "X", "accept": "on"}
        r = self.client.post("/criar-conta/", dict(base, email="ana@example.com", password=PASSWORD,
                                                  password_again=PASSWORD))
        self.assertContains(r, "Já existe uma conta")
        self.client.post("/criar-conta/", dict(base, email="n@example.com", password="123", password_again="123"))
        self.assertFalse(User.objects.filter(username="n@example.com").exists())


@override_settings(**FAKE)
class PurchaseFlowTests(Base):
    def test_buy_requires_login(self):
        response = self.client.get(f"/comprar/{self.price.id}/")
        self.assertIn("/accounts/login/", response.url)

    def test_full_purchase_delivers_license_and_email(self):
        self.client.force_login(self.buyer)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f"/comprar/{self.price.id}/")
            order = Order.objects.get()
            self.assertRedirects(response, f"/pedido/{order.public_id}/", fetch_redirect_response=False)
            self.client.post(f"/pedido/{order.public_id}/simular/")
        order.refresh_from_db()
        self.assertEqual(order.status, "paid")
        self.assertEqual(order.license.features, ["photobooth"])
        self.assertEqual(order.license.vendor.slug, STORE_SLUG)
        self.assertEqual(Sale.objects.get().method, "mercadopago")
        self.assertIn(order.license.license_key, mail.outbox[0].body)
        self.assertContains(self.client.get("/minha-conta/"), order.license.license_key)
        api = self.activate(order.license, "PC-1").json()
        self.assertTrue(api["valid"])
        self.assertEqual(api["modules"], ["photobooth"])

    def test_fulfill_is_idempotent(self):
        order = self.order()
        fulfill_order(order.pk, "1")
        fulfill_order(order.pk, "1")
        self.assertEqual(License.objects.count(), 1)
        self.assertEqual(Sale.objects.count(), 1)

    def test_other_user_cannot_see_or_pay_my_order(self):
        order = self.order()
        other = User.objects.create_user("eve@example.com", "eve@example.com", PASSWORD)
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"/pedido/{order.public_id}/").status_code, 404)
        self.assertEqual(self.client.post(f"/pedido/{order.public_id}/simular/").status_code, 404)

    def test_vendor_cannot_buy_and_buyer_cannot_open_panel(self):
        vendor = Vendor.objects.create(name="Revenda")
        seller = User.objects.create_user("rev", password=PASSWORD, vendor=vendor)
        self.client.force_login(seller)
        self.client.post(f"/comprar/{self.price.id}/")
        self.assertEqual(Order.objects.count(), 0)
        self.client.force_login(self.buyer)
        self.assertRedirects(self.client.get("/painel/"), "/minha-conta/", fetch_redirect_response=False)
        for url in ["/painel/gestao-inexistente/", "/gestao/precos/", "/gestao/revendedores/"]:
            self.assertNotEqual(self.client.get(url).status_code, 200, url)

    def test_renewal_extends_same_license(self):
        first = self.order()
        fulfill_order(first.pk, "1")
        license_ = License.objects.get()
        license_.activate("PC-1")
        before = license_.expires_at
        self.client.force_login(self.buyer)
        self.client.post(f"/comprar/{self.price.id}/", {"renew": license_.id})
        renewal = Order.objects.exclude(pk=first.pk).get()
        fulfill_order(renewal.pk, "2")
        license_.refresh_from_db()
        self.assertEqual(License.objects.count(), 1)
        self.assertGreater(license_.expires_at, before + timedelta(days=25))

    def test_cannot_renew_someone_elses_license(self):
        first = self.order()
        fulfill_order(first.pk, "1")
        other = User.objects.create_user("eve@example.com", "eve@example.com", PASSWORD)
        self.client.force_login(other)
        self.client.post(f"/comprar/{self.price.id}/", {"renew": License.objects.get().id})
        self.assertEqual(Order.objects.count(), 1)


@override_settings(DEBUG=False, STORE_ALLOW_FAKE_PAYMENT=True, MERCADOPAGO_ACCESS_TOKEN="")
class ProductionSafetyTests(Base):
    def test_fake_payment_never_works_with_debug_off(self):
        self.client.force_login(self.buyer)
        order = self.order()
        self.assertEqual(self.client.post(f"/pedido/{order.public_id}/simular/").status_code, 404)
        self.client.post(f"/comprar/{self.price.id}/")
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(License.objects.count(), 0)


@override_settings(**LIVE)
class MercadoPagoTests(Base):
    def payment(self, order, **extra):
        data = {"id": 555, "status": "approved", "currency_id": "BRL",
                "transaction_amount": float(order.amount), "external_reference": str(order.public_id)}
        data.update(extra)
        return data

    def notify(self, secret="s3cr3t", payment_id="555"):
        manifest = f"id:{payment_id};request-id:req-1;ts:1700000000;"
        digest = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
        return self.client.post(f"{reverse('site:mp-webhook')}?type=payment&data.id={payment_id}",
                                data="{}", content_type="application/json",
                                HTTP_X_SIGNATURE=f"ts=1700000000,v1={digest}", HTTP_X_REQUEST_ID="req-1")

    def test_webhook_with_bad_signature_is_rejected(self):
        order = self.order()
        with mock.patch.object(mercadopago, "get_payment", return_value=self.payment(order)) as lookup:
            self.assertEqual(self.notify(secret="outra").status_code, 401)
            lookup.assert_not_called()
        self.assertEqual(License.objects.count(), 0)

    def test_approved_payment_delivers_once(self):
        order = self.order()
        with mock.patch.object(mercadopago, "get_payment", return_value=self.payment(order)):
            self.assertEqual(self.notify().status_code, 200)
            self.assertEqual(self.notify().status_code, 200)
        self.assertEqual(License.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.status, "paid")

    def test_wrong_amount_currency_status_or_reference_delivers_nothing(self):
        order = self.order()
        for change in ({"transaction_amount": 1.0}, {"currency_id": "USD"}, {"status": "pending"},
                       {"status": "rejected"}, {"external_reference": "lixo"}):
            with mock.patch.object(mercadopago, "get_payment", return_value=self.payment(order, **change)):
                self.assertEqual(self.notify().status_code, 200, change)
        self.assertEqual(License.objects.count(), 0)

    def test_refund_revokes_license(self):
        order = self.order()
        with mock.patch.object(mercadopago, "get_payment", return_value=self.payment(order)):
            self.notify()
        with mock.patch.object(mercadopago, "get_payment", return_value=self.payment(order, status="refunded")):
            self.notify()
        self.assertEqual(License.objects.get().status, "revoked")
        self.assertEqual(Sale.objects.get().status, "canceled")

    def test_return_page_cannot_use_another_orders_payment(self):
        mine, other = self.order(), self.order()
        self.client.force_login(self.buyer)
        with mock.patch.object(mercadopago, "get_payment", return_value=self.payment(other)):
            self.client.get(f"/pedido/{mine.public_id}/?payment_id=555")
        self.assertEqual(License.objects.count(), 0)

    def test_checkout_sends_server_price_to_mercadopago(self):
        self.client.force_login(self.buyer)
        with mock.patch.object(mercadopago, "_call",
                               return_value={"id": "pref-1", "init_point": "https://mp.example/pay"}) as call:
            response = self.client.post(f"/comprar/{self.price.id}/", {"amount": "0.01"})
        self.assertEqual(response.url, "https://mp.example/pay")
        self.assertEqual(call.call_args[0][2]["items"][0]["unit_price"], 99.9)


class MachineReleaseTests(Base):
    def test_release_keeps_expiry_and_is_rate_limited(self):
        order = self.order()
        fulfill_order(order.pk, "1")
        license_ = License.objects.get()
        self.assertTrue(self.activate(license_, "PC-1").json()["valid"])
        license_.refresh_from_db()
        expiry = license_.expires_at
        self.client.force_login(self.buyer)
        self.client.post(f"/minha-conta/licencas/{license_.id}/liberar/")
        self.assertTrue(self.activate(license_, "PC-2").json()["valid"])
        license_.refresh_from_db()
        self.assertEqual(license_.expires_at, expiry)           # trocar de PC não renova o prazo
        self.assertEqual(self.activate(license_, "PC-1").status_code, 403)
        self.client.post(f"/minha-conta/licencas/{license_.id}/liberar/")
        license_.refresh_from_db()
        self.assertEqual(license_.hardware_id, "PC-2")          # segunda troca no mês é recusada

    def test_expired_license_does_not_activate(self):
        order = self.order()
        fulfill_order(order.pk, "1")
        license_ = License.objects.get()
        license_.activate("PC-1")
        License.objects.filter(pk=license_.pk).update(expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.activate(license_, "PC-1").status_code, 403)
        License.objects.filter(pk=license_.pk).update(hardware_id="")
        self.assertEqual(self.activate(license_, "PC-2").status_code, 403)


class PriceAdminTests(Base):
    def test_superadmin_sets_and_removes_prices(self):
        admin = User.objects.create_superuser("chefe", "chefe@example.com", PASSWORD)
        self.client.force_login(admin)
        self.client.post("/gestao/precos/", {"p_360_year": "1.234,50", "p_mosaic_day": "abc",
                                             "p_photobooth_month": ""})
        self.assertEqual(Price.objects.get(package="360", plan_type="year").amount, Decimal("1234.50"))
        self.assertFalse(Price.objects.filter(package="mosaic").exists())
        self.assertFalse(Price.objects.get(pk=self.price.pk).active)
