"""
Venda direta no site FestaBooth: preços (editados pelo super admin), pedidos
pagos pelo Mercado Pago e contatos de quem quer revender.
"""
import uuid

from django.conf import settings
from django.db import models

from licensing.models import PLAN_CHOICES

# O que se vende no site: cada programa sozinho ou o pacote com os três.
PACKAGES = [
    ("360", "Giro360"),
    ("photobooth", "FotoCabine"),
    ("mosaic", "PixelBloco"),
    ("360,photobooth,mosaic", "Pacote completo (3 programas)"),
]
PACKAGE_LABELS = dict(PACKAGES)


class Price(models.Model):
    package = models.CharField(max_length=60, choices=PACKAGES)
    plan_type = models.CharField(max_length=10, choices=PLAN_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["package", "plan_type"], name="one_price_per_package_plan")]

    def __str__(self):
        return f"{self.get_package_display()} - {self.get_plan_type_display()}: R$ {self.amount}"


class Order(models.Model):
    STATUS_CHOICES = [
        ("pending", "Aguardando pagamento"),
        ("paid", "Pago"),
        ("canceled", "Não aprovado"),
        ("refunded", "Estornado"),
    ]

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders")
    package = models.CharField(max_length=60, choices=PACKAGES)
    plan_type = models.CharField(max_length=10, choices=PLAN_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)   # preço no momento da compra
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")

    # licença renovada por este pedido (vazio = compra de licença nova)
    renews = models.ForeignKey("licensing.License", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="renewal_orders")
    license = models.ForeignKey("licensing.License", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="orders")
    preference_id = models.CharField(max_length=255, blank=True)
    payment_id = models.CharField(max_length=64, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Pedido {self.short_id} - {self.get_package_display()} ({self.get_status_display()})"

    @property
    def short_id(self):
        return str(self.public_id)[:8].upper()


class ResellerLead(models.Model):
    """Interessado em revender (formulário do site) - o super admin aprova
    criando o vendedor no painel."""
    name = models.CharField("nome", max_length=120)
    company = models.CharField("empresa", max_length=120, blank=True)
    email = models.EmailField("e-mail")
    phone = models.CharField("WhatsApp", max_length=30)
    city = models.CharField("cidade/UF", max_length=80, blank=True)
    message = models.TextField("mensagem", blank=True, max_length=2000)
    handled = models.BooleanField("atendido", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} <{self.email}>"
