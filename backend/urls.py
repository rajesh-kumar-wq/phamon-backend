from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from rest_framework_simplejwt.views import TokenRefreshView

from myapp import views


api_auth_patterns = [
    path("register/", views.register_api, name="register"),
    path("login/", views.login_api, name="login"),
    path("me/", views.me_api, name="me"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
]


api_admin_patterns = [
    path("dashboard/", views.api_admin_dashboard, name="dashboard"),

    path("vendors/pending/", views.api_admin_vendors, name="vendors"),
    path("vendors/<int:pk>/approve/", views.api_approve_vendor, name="approve_vendor"),
    path("vendors/<int:pk>/reject/", views.api_reject_vendor, name="reject_vendor"),

    path("products/", views.api_admin_products, name="products"),
    path("products/<int:pk>/approve/", views.api_approve_product, name="approve_product"),
    path("products/<int:pk>/reject/", views.api_reject_product, name="reject_product"),

    path("orders/", views.api_admin_orders, name="orders"),

    path("refunds/", views.api_admin_refunds, name="refunds"),
    path("refunds/<int:pk>/approve/", views.api_approve_refund, name="approve_refund"),
    path("refunds/<int:pk>/reject/", views.api_reject_refund, name="reject_refund"),

    path("wallets/", views.api_admin_wallets, name="wallets"),
    path("payouts/", views.api_admin_payouts, name="payouts"),

    path("trade/", views.api_admin_trade, name="trade"),
]


api_product_patterns = [
    path("", views.public_products_api, name="products"),
    path("<int:pk>/", views.public_product_detail_api, name="product_detail"),
]


api_order_patterns = [
    path("", views.api_customer_orders, name="orders"),
    path("create/", views.create_order_api, name="create_order"),
    path("<int:pk>/", views.api_customer_order_detail, name="order_detail"),
    path("<int:order_id>/returns/", views.api_create_return_request, name="create_return"),
]


api_payment_patterns = [
    path("initiate/", views.api_initiate_payment, name="initiate_payment"),
    path("status/<int:order_id>/", views.api_payment_status, name="payment_status"),
]


api_vendor_patterns = [
    path("kyc/", views.api_vendor_kyc, name="kyc"),
    path("dashboard/", views.api_vendor_dashboard, name="dashboard"),
    path("products/", views.api_vendor_products, name="products"),
    path("products/<int:pk>/", views.api_vendor_product_detail, name="product_detail"),
    path("orders/", views.api_vendor_orders, name="orders"),
    path("orders/<int:pk>/status/", views.api_vendor_order_status, name="order_status"),
    path("wallet/", views.api_vendor_wallet, name="wallet"),
]


adminpanel_patterns = [
    path("login/", views.backend_login_view, name="login"),
    path("logout/", views.backend_logout_view, name="logout"),

    path("", views.backend_login_view, name="home_login"),
    path("dashboard/", views.admin_dashboard, name="dashboard"),

    path("vendors/", views.vendor_approvals, name="vendors"),
    path("vendors/<int:pk>/approve/", views.approve_vendor_view, name="approve_vendor"),
    path("vendors/<int:pk>/reject/", views.reject_vendor_view, name="reject_vendor"),

    path("products/", views.product_approvals, name="products"),
    path("products/<int:pk>/approve/", views.approve_product_view, name="approve_product"),
    path("products/<int:pk>/reject/", views.reject_product_view, name="reject_product"),

    path("orders/", views.orders_management, name="orders"),

    path("refunds/", views.refund_management, name="refunds"),
    path("refunds/<int:pk>/approve/", views.approve_refund_view, name="approve_refund"),
    path("refunds/<int:pk>/reject/", views.reject_refund_view, name="reject_refund"),

    path("trade/", views.trade_overview, name="trade"),

    path("payouts/", views.wallet_payouts, name="payouts"),
    path("payouts/<int:pk>/create/", views.create_payout_view, name="create_payout"),
]


urlpatterns = [
    path("admin/", admin.site.urls),

    path("api/health/", views.api_health, name="api_health"),
    path("api/auth/", include((api_auth_patterns, "api_auth"), namespace="api_auth")),
    path("api/admin/", include((api_admin_patterns, "api_admin"), namespace="api_admin")),
    path("api/products/", include((api_product_patterns, "api_products"), namespace="api_products")),
    path("api/orders/", include((api_order_patterns, "api_orders"), namespace="api_orders")),
    path("api/payments/", include((api_payment_patterns, "api_payments"), namespace="api_payments")),
    path("api/vendor/", include((api_vendor_patterns, "api_vendor"), namespace="api_vendor")),

    path("", include((adminpanel_patterns, "adminpanel"), namespace="adminpanel")),
]


if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)