"""
Integração mínima com o Mercado Pago (Checkout Pro) usando só a biblioteca
padrão: cria a preferência de pagamento, consulta um pagamento e confere a
assinatura do webhook.

Regra de segurança: o aviso do webhook (e o retorno do navegador) só dizem
QUAL pagamento olhar. Quem decide se o pedido foi pago é a consulta feita aqui
no servidor, com o nosso token.

Configuração (.env): MERCADOPAGO_ACCESS_TOKEN e MERCADOPAGO_WEBHOOK_SECRET.
"""
import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

API = "https://api.mercadopago.com"


class MercadoPagoError(Exception):
    pass


def configured():
    return bool(settings.MERCADOPAGO_ACCESS_TOKEN)


def _call(method, path, payload=None, idempotency_key=None):
    headers = {"Authorization": f"Bearer {settings.MERCADOPAGO_ACCESS_TOKEN}",
               "Content-Type": "application/json"}
    if idempotency_key:
        headers["X-Idempotency-Key"] = idempotency_key
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise MercadoPagoError(f"Mercado Pago respondeu HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise MercadoPagoError(f"Falha ao falar com o Mercado Pago: {e}") from e


def create_preference(order, return_url, notification_url):
    """Cria a cobrança do pedido; devolve (id da preferência, link de pagamento)."""
    payload = {
        "items": [{
            "title": f"{order.get_package_display()} - licença {order.get_plan_type_display().lower()}",
            "quantity": 1,
            "currency_id": "BRL",
            "unit_price": float(order.amount),
        }],
        "payer": {"email": order.user.email},
        "external_reference": str(order.public_id),
        "back_urls": {"success": return_url, "pending": return_url, "failure": return_url},
        "notification_url": notification_url,
        "statement_descriptor": "FESTABOOTH",
    }
    # o retorno automático e os avisos só funcionam com endereço público https
    if return_url.startswith("https://"):
        payload["auto_return"] = "approved"
    data = _call("POST", "/checkout/preferences", payload, idempotency_key=str(order.public_id))
    link = data.get("init_point")
    if not data.get("id") or not link:
        raise MercadoPagoError("O Mercado Pago não devolveu o link de pagamento")
    return data["id"], link


def get_payment(payment_id):
    if not str(payment_id).isdigit():
        raise MercadoPagoError("Identificador de pagamento inválido")
    return _call("GET", f"/v1/payments/{urllib.parse.quote(str(payment_id))}")


def valid_signature(x_signature, x_request_id, data_id):
    """Confere o cabeçalho x-signature ("ts=...,v1=<hmac>") do webhook."""
    secret = settings.MERCADOPAGO_WEBHOOK_SECRET
    if not secret:
        return False
    parts = dict(item.strip().split("=", 1) for item in (x_signature or "").split(",") if "=" in item)
    ts, received = parts.get("ts"), parts.get("v1")
    if not ts or not received:
        return False
    manifest = ""
    if data_id:
        manifest += f"id:{str(data_id).lower()};"
    if x_request_id:
        manifest += f"request-id:{x_request_id};"
    manifest += f"ts:{ts};"
    expected = hmac.new(secret.encode("utf-8"), manifest.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, received)
