from django.contrib import admin

from .models import (
    Category,
    CustomerProfile,
    Vendor,
    Product,
    Order,
    OrderItem,
    RefundRequest,
    TradeListing,
    Wallet,
    Payout,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "created_at")
    search_fields = ("name",)


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "full_name",
        "phone",
        "city",
        "created_at",
    )
    search_fields = (
        "user__username",
        "user__email",
        "full_name",
        "phone",
        "city",
    )
    list_filter = ("city", "created_at")


@admin.register(Vendor)
class VendorAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "business_name",
        "user",
        "phone",
        "email",
        "mobile_money_number",
        "kyc_status",
        "status",
        "created_at",
    )
    search_fields = (
        "business_name",
        "shop_name",
        "company_name",
        "phone",
        "mobile",
        "contact_number",
        "email",
        "user_email",
        "user__username",
        "user__email",
    )
    list_filter = (
        "kyc_status",
        "status",
        "created_at",
    )


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "name",
        "vendor",
        "category",
        "price",
        "selling_price",
        "stock",
        "quantity",
        "status",
        "approval_status",
        "created_at",
    )
    search_fields = (
        "name",
        "title",
        "description",
        "vehicle_compatibility",
        "compatibility",
        "vendor__business_name",
    )
    list_filter = (
        "status",
        "approval_status",
        "category",
        "created_at",
    )


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    fields = (
        "product",
        "quantity",
        "price",
    )


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "customer",
        "customer_name",
        "customer_phone",
        "customer_city",
        "total_amount",
        "delivery_fee",
        "payment_provider",
        "payment_status",
        "order_status",
        "created_at",
    )
    search_fields = (
        "id",
        "customer__username",
        "customer__email",
        "customer_name",
        "customer_phone",
        "customer_address",
        "customer_city",
        "payment_momo",
        "tracking_number",
        "tracking_id",
    )
    list_filter = (
        "payment_status",
        "order_status",
        "customer_city",
        "payment_provider",
        "created_at",
    )
    readonly_fields = (
        "created_at",
    )
    inlines = [OrderItemInline]


@admin.register(RefundRequest)
class RefundRequestAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "order",
        "customer",
        "reason",
        "status",
        "created_at",
    )
    list_filter = (
        "status",
        "created_at",
    )
    search_fields = (
        "reason",
        "comment",
        "description",
        "customer__username",
        "customer__email",
    )


@admin.register(TradeListing)
class TradeListingAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "seller",
        "price",
        "expected_price",
        "status",
        "created_at",
    )
    list_filter = (
        "status",
        "created_at",
    )
    search_fields = (
        "title",
        "name",
        "description",
        "seller__username",
        "seller__email",
    )


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "vendor",
        "current_balance",
        "balance",
        "pending_earnings",
        "paid_earnings",
        "created_at",
    )
    search_fields = (
        "vendor__business_name",
        "vendor__shop_name",
        "vendor__company_name",
    )


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "vendor",
        "wallet",
        "amount",
        "status",
        "created_by",
        "created_at",
    )
    list_filter = (
        "status",
        "created_at",
    )
    search_fields = (
        "vendor__business_name",
        "created_by__username",
        "created_by__email",
    )