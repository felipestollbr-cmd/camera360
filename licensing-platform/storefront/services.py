"""
Regras da venda direta: criar a licença quando o pagamento é confirmado
(uma única vez, mesmo que o aviso chegue repetido) e desfazer em estorno.
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from licensing.models import Customer, License, Sale, Vendor

from .models import Order

log = logging.getLogger(__name__)

STORE_SLUG = "loja-festabooth"


def store_vendor():
    """As vendas diretas pertencem a um "vendedor" da própria FestaBooth, pra
    aparecerem no mesmo sistema de licenças."""
    vendor, _ = Vendor.objects.get_or_create(
        slug=STORE_SLUG,
        defaults={"name": "FestaBooth (venda direta)", "primary_color": "#8b5cf6",
                  "sells_360": True, "sells_photobooth": True, "sells_mosaic": True})
    return vendor


def _customer_for(user):
    vendor = store_vendor()
    customer, _ = Customer.objects.get_or_create(
        vendor=vendor, email=user.email,
        defaults={"name": user.get_full_name() or user.email})
    return customer


@transaction.atomic
def fulfill_order(order_id, payment_id):
    """Marca o pedido como pago e entrega a licença. Idempotente: chamar de
    novo (webhook repetido + página de retorno) não cria outra licença."""
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status == "paid":
        return order
    if order.status == "refunded":
        return order

    if order.renews_id:
        license_ = License.objects.select_for_update().get(pk=order.renews_id)
        license_.renew(order.plan_type)
    else:
        customer = _customer_for(order.user)
        license_ = License.objects.create(
            vendor=customer.vendor, customer=customer, plan_type=order.plan_type, modules=order.package)

    now = timezone.now()
    Sale.objects.create(
        vendor=license_.vendor, customer=license_.customer, license=license_, plan_type=order.plan_type,
        amount=order.amount, method="mercadopago", status="paid", paid_at=now)
    order.license = license_
    order.status = "paid"
    order.payment_id = str(payment_id)
    order.paid_at = now
    order.save()
    transaction.on_commit(lambda: _email_license(order))
    return order


@transaction.atomic
def refund_order(order_id):
    """Estorno/chargeback: revoga a licença que o pedido entregou (renovação
    estornada não revoga a licença original - fica pro super admin decidir)."""
    order = Order.objects.select_for_update().get(pk=order_id)
    if order.status != "paid":
        return order
    order.status = "refunded"
    order.save(update_fields=["status"])
    if order.license_id and not order.renews_id:
        License.objects.filter(pk=order.license_id).update(status="revoked")
    Sale.objects.filter(license_id=order.license_id, method="mercadopago", amount=order.amount,
                        status="paid").update(status="canceled")
    return order


def _email_license(order):
    if not order.user.email or not order.license:
        return
    body = (f"Olá!\n\nSeu pagamento do pedido {order.short_id} foi confirmado.\n\n"
            f"Produto: {order.get_package_display()}\n"
            f"Plano: {order.get_plan_type_display()}\n"
            f"Chave de licença: {order.license.license_key}\n\n"
            f"Baixe o programa e informe a chave na primeira abertura:\n{settings.SITE_BASE_URL}/baixar/\n\n"
            f"Suas licenças ficam em {settings.SITE_BASE_URL}/minha-conta/\n\nEquipe FestaBooth")
    try:
        send_mail("Sua licença FestaBooth", body, settings.DEFAULT_FROM_EMAIL, [order.user.email])
    except Exception:
        # a venda já está registrada e a chave aparece em "Minha conta"
        log.exception("Falha ao enviar o e-mail da licença do pedido %s", order.pk)
