import logging
import uuid
from collections import OrderedDict

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from licensing.models import PLAN_CHOICES, License
from licensing.views import superadmin_required

from . import mercadopago
from .catalog import PRODUCTS, all_products
from .forms import ResellerLeadForm, SignupForm
from .models import PACKAGE_LABELS, PACKAGES, Order, Price, ResellerLead
from .services import STORE_SLUG, fulfill_order, refund_order

log = logging.getLogger(__name__)

PLAN_LABELS = dict(PLAN_CHOICES)


def _price_table(packages=None):
    """[(pacote, rótulo, [(plano, rótulo, Price ou None)])] na ordem do site."""
    prices = {(p.package, p.plan_type): p for p in Price.objects.filter(active=True)}
    table = []
    for package, label in PACKAGES:
        if packages and package not in packages:
            continue
        table.append((package, label, [(plan, plan_label, prices.get((package, plan)))
                                       for plan, plan_label in PLAN_CHOICES]))
    return table


# --- páginas públicas -------------------------------------------------------

def home(request):
    return render(request, "site/home.html", {"products": all_products()})


def product(request, slug):
    item = PRODUCTS.get(slug)
    if not item:
        raise Http404("Produto não encontrado")
    return render(request, "site/product.html", {
        "product": item, "products": all_products(),
        "prices": _price_table([item["package"]])[0][2],
        "download_url": settings.DOWNLOAD_URLS.get(slug, ""),
    })


def pricing(request):
    return render(request, "site/pricing.html", {"table": _price_table(), "plans": PLAN_CHOICES})


def downloads(request):
    items = [dict(p, download_url=settings.DOWNLOAD_URLS.get(p["slug"], "")) for p in all_products()]
    return render(request, "site/downloads.html", {"products": items})


def reseller(request):
    form = ResellerLeadForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not form.cleaned_data.get("website"):      # isca preenchida = robô: finge que deu certo
            if not ResellerLead.objects.filter(email__iexact=form.cleaned_data["email"], handled=False).exists():
                form.save()
        messages.success(request, "Recebemos o seu contato. Vamos falar com você em breve!")
        return redirect("site:reseller")
    return render(request, "site/reseller.html", {"form": form})


def help_page(request):
    return render(request, "site/help.html")


def terms(request):
    return render(request, "site/terms.html")


def privacy(request):
    return render(request, "site/privacy.html")


# --- conta e compra -----------------------------------------------------------

def signup(request):
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if not (next_url.startswith("/") and not next_url.startswith("//")):
        next_url = ""
    if request.user.is_authenticated:
        return redirect(next_url or "licensing:dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect(next_url or "site:account")
    return render(request, "site/signup.html", {"form": form, "next": next_url})


def _is_buyer(user):
    return not user.is_superuser and user.vendor_id is None


def _payment_mode():
    if mercadopago.configured():
        return "mercadopago"
    if settings.STORE_ALLOW_FAKE_PAYMENT and settings.DEBUG:
        return "fake"
    return "unavailable"


@login_required
def buy(request, price_id):
    price = get_object_or_404(Price, id=price_id, active=True)
    if not _is_buyer(request.user):
        messages.error(request, "A compra pelo site é para clientes. Revendedores e administradores usam o painel.")
        return redirect("site:pricing")
    renew_id = request.POST.get("renew") or request.GET.get("renew")
    renews = None
    if renew_id:
        renews = License.objects.filter(
            id=renew_id if str(renew_id).isdigit() else 0, customer__vendor__slug=STORE_SLUG,
            orders__user=request.user, modules=price.package, status="active").distinct().first()
        if renews is None:
            messages.error(request, "Essa licença não pode ser renovada com esse plano.")
            return redirect("site:account")

    if request.method == "POST":
        if _payment_mode() == "unavailable":
            messages.error(request, "O pagamento online ainda não está disponível. Fale com a gente.")
            return redirect("site:pricing")
        order = Order.objects.create(user=request.user, package=price.package, plan_type=price.plan_type,
                                     amount=price.amount, renews=renews)
        return _start_payment(request, order)
    return render(request, "site/buy.html", {"price": price, "renews": renews, "mode": _payment_mode()})


def _absolute(path):
    return settings.SITE_BASE_URL.rstrip("/") + path


def _start_payment(request, order):
    if _payment_mode() == "fake":
        return redirect("site:order", public_id=order.public_id)
    try:
        preference_id, link = mercadopago.create_preference(
            order,
            return_url=_absolute(reverse("site:order", args=[order.public_id])),
            notification_url=_absolute(reverse("site:mp-webhook")))
    except mercadopago.MercadoPagoError:
        log.exception("Falha ao criar a cobrança do pedido %s", order.pk)
        order.status = "canceled"
        order.save(update_fields=["status"])
        messages.error(request, "Não foi possível abrir o pagamento agora. Tente de novo em instantes.")
        return redirect("site:pricing")
    order.preference_id = preference_id
    order.save(update_fields=["preference_id"])
    return redirect(link)


def _apply_payment(payment):
    """Atualiza o pedido a partir de um pagamento CONSULTADO no Mercado Pago."""
    try:
        reference = uuid.UUID(str(payment.get("external_reference") or ""))
    except ValueError:                        # referência que não é um pedido nosso
        return None
    order = Order.objects.filter(public_id=reference).first()
    if order is None:
        return None
    status = payment.get("status")
    if status == "approved":
        paid = float(payment.get("transaction_amount") or 0)
        if payment.get("currency_id") != "BRL" or paid + 0.001 < float(order.amount):
            log.warning("Pagamento %s não confere com o pedido %s (%s %s)", payment.get("id"), order.pk,
                        payment.get("currency_id"), paid)
            return order
        return fulfill_order(order.pk, payment.get("id"))
    if status in ("refunded", "charged_back") and str(payment.get("id")) == order.payment_id:
        return refund_order(order.pk)
    return order


@login_required
def order_status(request, public_id):
    order = get_object_or_404(Order, public_id=public_id, user=request.user)
    # voltando do Mercado Pago a URL traz payment_id: confere na hora, sem depender do webhook
    payment_id = request.GET.get("payment_id") or request.GET.get("collection_id")
    if order.status == "pending" and payment_id and str(payment_id).isdigit() and mercadopago.configured():
        try:
            payment = mercadopago.get_payment(payment_id)
            if str(payment.get("external_reference")) == str(order.public_id):
                _apply_payment(payment)
        except mercadopago.MercadoPagoError:
            log.warning("Não foi possível conferir o pagamento %s no retorno", payment_id, exc_info=True)
        order.refresh_from_db()
    return render(request, "site/order.html", {"order": order, "mode": _payment_mode()})


@login_required
@require_POST
def fake_payment(request, public_id):
    """Só em desenvolvimento (DEBUG + STORE_ALLOW_FAKE_PAYMENT, sem token)."""
    if _payment_mode() != "fake":
        raise Http404()
    order = get_object_or_404(Order, public_id=public_id, user=request.user)
    fulfill_order(order.pk, f"TESTE-{order.pk}")
    return redirect("site:order", public_id=order.public_id)


@csrf_exempt
@require_POST
def mercadopago_webhook(request):
    if not mercadopago.configured():
        return HttpResponse(status=503)
    kind = request.GET.get("type") or request.GET.get("topic")
    data_id = request.GET.get("data.id") or request.GET.get("id")
    if not mercadopago.valid_signature(request.headers.get("x-signature"),
                                       request.headers.get("x-request-id"), request.GET.get("data.id")):
        return HttpResponse("assinatura inválida", status=401)
    if kind != "payment" or not data_id:
        return HttpResponse(status=200)
    try:
        _apply_payment(mercadopago.get_payment(data_id))
    except mercadopago.MercadoPagoError:
        log.warning("Webhook: não consegui consultar o pagamento %s", data_id, exc_info=True)
        return HttpResponse(status=502)        # o Mercado Pago tenta de novo
    return HttpResponse(status=200)


# --- minha conta -------------------------------------------------------------------

@login_required
def account(request):
    if not _is_buyer(request.user):
        return redirect("licensing:dashboard")
    orders = request.user.orders.select_related("license").order_by("-created_at")
    licenses = OrderedDict()
    for order in orders:
        if order.license and order.status == "paid" and order.license_id not in licenses:
            licenses[order.license_id] = order.license
    prices = {(p.package, p.plan_type): p for p in Price.objects.filter(active=True)}
    cards = []
    for license_ in licenses.values():
        renew_price = None
        if license_.status == "active" and license_.plan_type != "lifetime":
            renew_price = prices.get((license_.modules, license_.plan_type))
        cards.append({"license": license_, "renew_price": renew_price,
                      "label": PACKAGE_LABELS.get(license_.modules, license_.modules_label),
                      "can_release": license_.can_release_machine()})
    downloads_ = [dict(p, download_url=settings.DOWNLOAD_URLS.get(p["slug"], "")) for p in all_products()]
    return render(request, "site/account.html", {"cards": cards, "orders": orders[:20], "products": downloads_})


@login_required
@require_POST
def release_machine(request, license_id):
    """Libera a licença pra ativar em outro computador (limitado, veja License)."""
    license_ = get_object_or_404(License.objects.filter(orders__user=request.user, orders__status="paid").distinct(),
                                 id=license_id)
    if license_.release_machine():
        messages.success(request, "Computador liberado. Ative a mesma chave na máquina nova.")
    else:
        messages.error(request, "Não dá pra liberar agora: a troca é permitida uma vez a cada "
                                f"{license_.RELEASE_INTERVAL_DAYS} dias. Se precisar antes, fale com o suporte.")
    return redirect("site:account")


# --- super admin: preços e pedidos de revenda ------------------------------------------

@superadmin_required
def manage_prices(request):
    if request.method == "POST":
        errors = []
        for package, label in PACKAGES:
            for plan, plan_label in PLAN_CHOICES:
                raw = request.POST.get(f"p_{package}_{plan}", "").strip().replace("R$", "").strip()
                if "," in raw:
                    raw = raw.replace(".", "").replace(",", ".")
                if not raw:
                    Price.objects.filter(package=package, plan_type=plan).update(active=False)
                    continue
                try:
                    amount = round(float(raw), 2)
                    if not 1 <= amount <= 1_000_000:
                        raise ValueError
                except ValueError:
                    errors.append(f"{label} / {plan_label}")
                    continue
                Price.objects.update_or_create(package=package, plan_type=plan,
                                               defaults={"amount": amount, "active": True})
        if errors:
            messages.error(request, "Valores inválidos (mínimo R$ 1,00): " + ", ".join(errors))
        else:
            messages.success(request, "Preços salvos.")
        return redirect("site:manage-prices")
    return render(request, "site/manage_prices.html", {
        "table": _price_table(), "plans": PLAN_CHOICES, "payment_mode": _payment_mode()})


@superadmin_required
def leads(request):
    if request.method == "POST":
        lead = get_object_or_404(ResellerLead, id=request.POST.get("lead"))
        lead.handled = not lead.handled
        lead.save(update_fields=["handled"])
        return redirect("site:leads")
    return render(request, "site/leads.html", {"leads": ResellerLead.objects.order_by("handled", "-created_at")[:200]})
