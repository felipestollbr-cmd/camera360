from django.contrib import admin

from .models import Order, Price, ResellerLead


@admin.register(Price)
class PriceAdmin(admin.ModelAdmin):
    list_display = ("package", "plan_type", "amount", "active")
    list_filter = ("package", "active")


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("short_id", "user", "package", "plan_type", "amount", "status", "created_at", "paid_at")
    list_filter = ("status", "package", "plan_type")
    search_fields = ("public_id", "user__email", "payment_id")
    readonly_fields = ("public_id", "license", "renews", "preference_id", "payment_id", "created_at", "paid_at")


@admin.register(ResellerLead)
class ResellerLeadAdmin(admin.ModelAdmin):
    list_display = ("name", "company", "email", "phone", "city", "handled", "created_at")
    list_filter = ("handled",)
