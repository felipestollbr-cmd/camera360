from django.urls import path

from . import views

app_name = "site"

urlpatterns = [
    path("", views.home, name="home"),
    path("produtos/<slug:slug>/", views.product, name="product"),
    path("precos/", views.pricing, name="pricing"),
    path("baixar/", views.downloads, name="downloads"),
    path("revenda/", views.reseller, name="reseller"),
    path("ajuda/", views.help_page, name="help"),
    path("termos/", views.terms, name="terms"),
    path("privacidade/", views.privacy, name="privacy"),

    path("criar-conta/", views.signup, name="signup"),
    path("comprar/<int:price_id>/", views.buy, name="buy"),
    path("pedido/<uuid:public_id>/", views.order_status, name="order"),
    path("pedido/<uuid:public_id>/simular/", views.fake_payment, name="fake-payment"),
    path("minha-conta/", views.account, name="account"),
    path("minha-conta/licencas/<int:license_id>/liberar/", views.release_machine, name="release"),
    path("pagamentos/mercadopago/webhook", views.mercadopago_webhook, name="mp-webhook"),

    path("gestao/precos/", views.manage_prices, name="manage-prices"),
    path("gestao/revendedores/", views.leads, name="leads"),
]
