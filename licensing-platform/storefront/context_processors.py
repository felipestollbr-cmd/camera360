from django.conf import settings


def site_info(request):
    """Dados do site FestaBooth disponíveis em todas as páginas."""
    return {
        "site_name": "FestaBooth",
        "contact_email": settings.CONTACT_EMAIL,
        "contact_whatsapp": settings.CONTACT_WHATSAPP,
    }
