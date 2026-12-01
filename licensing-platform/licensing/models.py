import secrets
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def generate_license_key():
    """Ex.: CAM3-A1B2-C3D4-E5F6 - fácil de digitar/ler em voz alta no
    suporte, colisão praticamente impossível pro volume desse negócio."""
    groups = ["".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(4))
              for _ in range(3)]
    return "CAM3-" + "-".join(groups)


PLAN_DURATIONS = {
    "day": relativedelta(days=1),
    "month": relativedelta(months=1),
    "year": relativedelta(years=1),
    # "lifetime" não entra aqui - de propósito, vitalícia nunca expira.
}

PLAN_CHOICES = [
    ("day", "Diária"),
    ("month", "Mensal"),
    ("year", "Anual"),
    ("lifetime", "Vitalícia"),
]

# Produtos que podem ser licenciados (cada um é um programa separado no desktop).
# Uma licença libera um ou vários: `License.modules` guarda as chaves separadas
# por vírgula, ex.: "360,photobooth".
MODULES = [
    ("360", "Giro 360°"),
    ("photobooth", "FotoCabine"),
    ("mosaic", "PixelBloco"),
]
MODULE_LABELS = dict(MODULES)

# Id de módulo que o app desktop recebe na API.
MODULE_FEATURES = {"360": "video360", "photobooth": "photobooth", "mosaic": "mosaic"}

# Valor antigo ("os dois"), anterior ao terceiro produto.
LEGACY_MODULES = {"both": ["360", "photobooth"]}


def parse_modules(values):
    """Aceita "360,photobooth", ["360", "mosaic"] ou o antigo "both" e devolve as
    chaves válidas, sem repetição, na ordem de MODULES."""
    if isinstance(values, str):
        values = values.split(",")
    wanted = set()
    for value in values or []:
        value = value.strip()
        wanted.update(LEGACY_MODULES.get(value, [value]))
    return [key for key, _label in MODULES if key in wanted]


class Vendor(models.Model):
    """Um revendedor com marca própria (logo/cor/nome) - vende e controla
    as licenças dos seus próprios clientes finais."""
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    logo = models.ImageField(upload_to="vendor_logos/", null=True, blank=True)
    primary_color = models.CharField(max_length=7, default="#00e0a0")
    is_active = models.BooleanField(default=True)
    # Módulos que esse vendedor comprou do super admin - e portanto os únicos
    # que ele pode licenciar pros clientes finais dele.
    sells_360 = models.BooleanField(default=True)
    sells_photobooth = models.BooleanField(default=True)
    sells_mosaic = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="vendors_created")
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.name) or "vendedor"
            slug = base_slug
            i = 1
            while Vendor.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                i += 1
                slug = f"{base_slug}-{i}"
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    def allowed_modules(self):
        """Chaves de módulo que esse vendedor pode licenciar."""
        flags = {"360": self.sells_360, "photobooth": self.sells_photobooth, "mosaic": self.sells_mosaic}
        return [key for key, _label in MODULES if flags[key]]

    def module_choices(self):
        return [(key, MODULE_LABELS[key]) for key in self.allowed_modules()]

    @property
    def modules_label(self):
        return " · ".join(MODULE_LABELS[key] for key in self.allowed_modules())

    def resolve_modules(self, requested):
        """Valor de License.modules pra uma licença nova: os pedidos, se todos
        permitidos; sem pedido, tudo o que o vendedor pode. None se não pode
        emitir."""
        allowed = self.allowed_modules()
        if not allowed:
            return None
        requested = [value for value in (requested or []) if value]
        if not requested:
            return ",".join(allowed)
        wanted = parse_modules(requested)
        unknown = [v for v in requested if v not in MODULE_LABELS and v not in LEGACY_MODULES]
        if unknown or not wanted or any(key not in allowed for key in wanted):
            return None
        return ",".join(wanted)


class Customer(models.Model):
    """Cliente final de um vendedor - quem efetivamente roda o Camera360."""
    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="customers")
    name = models.CharField(max_length=120)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class License(models.Model):
    STATUS_CHOICES = [("active", "Ativa"), ("revoked", "Revogada")]

    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="licenses")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="licenses")
    license_key = models.CharField(max_length=32, unique=True, default=generate_license_key)
    plan_type = models.CharField(max_length=10, choices=PLAN_CHOICES)
    # padrão: licenças emitidas antes dos módulos existirem liberam 360° + FotoCabine
    modules = models.CharField(max_length=60, default="360,photobooth")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")

    hardware_id = models.CharField(max_length=128, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)  # null = ainda não ativada OU vitalícia
    last_validated_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)  # última troca de computador pelo cliente

    created_at = models.DateTimeField(auto_now_add=True)

    RELEASE_INTERVAL_DAYS = 30

    def __str__(self):
        return f"{self.license_key} ({self.customer.name})"

    def can_release_machine(self):
        if not self.hardware_id or not self.is_valid():
            return False
        return (self.released_at is None
                or timezone.now() - self.released_at >= timedelta(days=self.RELEASE_INTERVAL_DAYS))

    def release_machine(self):
        """Solta o vínculo com o computador atual (o prazo continua correndo)."""
        if not self.can_release_machine():
            return False
        self.hardware_id = ""
        self.released_at = timezone.now()
        self.save(update_fields=["hardware_id", "released_at"])
        return True

    @property
    def module_keys(self):
        return parse_modules(self.modules)

    @property
    def features(self):
        """Módulos liberados, como o app desktop os conhece."""
        return [MODULE_FEATURES[key] for key in self.module_keys]

    @property
    def modules_label(self):
        return " + ".join(MODULE_LABELS[key] for key in self.module_keys)

    @property
    def is_activated(self):
        return self.activated_at is not None

    @property
    def is_expired(self):
        if self.plan_type == "lifetime":
            return False
        if not self.is_activated:
            return False  # ainda não começou a contar
        return self.expires_at is not None and self.expires_at <= timezone.now()

    def is_valid(self):
        return self.status == "active" and not self.is_expired

    def activate(self, hardware_id):
        """Primeira ativação numa máquina: vincula o hardware_id e começa a
        contar o prazo do plano A PARTIR DE AGORA (não da data em que o
        vendedor emitiu a licença - assim o cliente não perde dias/meses só
        porque demorou pra instalar)."""
        now = timezone.now()
        self.hardware_id = hardware_id
        if self.activated_at is not None:      # computador trocado: mantém o prazo já em curso
            self.last_validated_at = now
            self.save()
            return
        self.activated_at = now
        duration = PLAN_DURATIONS.get(self.plan_type)
        self.expires_at = (now + duration) if duration else None
        self.last_validated_at = now
        self.save()

    def renew(self, plan_type=None):
        """Estende a licença: soma a duração do plano ao prazo atual (se
        ainda não venceu) ou a partir de agora (se já tinha vencido) - assim
        uma renovação feita antes do vencimento não desperdiça o tempo que
        ainda restava."""
        plan_type = plan_type or self.plan_type
        self.plan_type = plan_type
        duration = PLAN_DURATIONS.get(plan_type)
        if duration is None:
            self.expires_at = None  # virou/é vitalícia
        else:
            now = timezone.now()
            base = self.expires_at if (self.expires_at and self.expires_at > now) else now
            self.expires_at = base + duration
        self.status = "active"
        self.save()


class Sale(models.Model):
    METHOD_CHOICES = [("manual", "Manual"), ("stripe", "Stripe"), ("mercadopago", "Mercado Pago")]
    STATUS_CHOICES = [("pending", "Pendente"), ("paid", "Paga"), ("canceled", "Cancelada")]

    vendor = models.ForeignKey(Vendor, on_delete=models.CASCADE, related_name="sales")
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="sales")
    license = models.ForeignKey(License, on_delete=models.SET_NULL, null=True, blank=True, related_name="sales")

    plan_type = models.CharField(max_length=10, choices=PLAN_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="BRL")
    method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")

    stripe_checkout_session_id = models.CharField(max_length=255, blank=True)
    stripe_payment_intent_id = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Venda #{self.pk} - {self.customer.name} - {self.get_status_display()}"

    def mark_paid(self):
        """Confirma o pagamento e ativa/renova a licença vinculada -
        chamado tanto pelo fluxo manual (vendedor clica 'marcar como paga')
        quanto pelo webhook do Stripe."""
        if self.status == "paid":
            return  # já processada - webhook pode chegar duplicado
        self.status = "paid"
        self.paid_at = timezone.now()
        self.save()
        if self.license:
            if self.license.is_activated:
                self.license.renew(self.plan_type)
            else:
                self.license.plan_type = self.plan_type
                self.license.status = "active"
                self.license.save()
