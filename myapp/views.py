from decimal import Decimal, InvalidOperation
import json
import functools

from django.apps import apps
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import FieldDoesNotExist
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from rest_framework_simplejwt.tokens import RefreshToken


# ─── Helpers: Model resolution ───────────────────────────────────────────────

CUSTOM_LOGIN_URL = "/login/"

MODEL_CANDIDATES = {
    "vendor": [
        ("myapp", "Vendor"), ("myapp", "VendorProfile"), ("myapp", "VendorKYC"),
        ("vendors", "Vendor"), ("vendors", "VendorProfile"),
        ("accounts", "Vendor"), ("accounts", "VendorProfile"),
    ],
    "product": [("myapp", "Product"), ("products", "Product")],
    "order":   [("myapp", "Order"),   ("orders",  "Order")],
    "refund":  [
        ("myapp",    "RefundRequest"), ("myapp",    "ReturnRequest"), ("myapp",  "Refund"),
        ("returns",  "RefundRequest"), ("returns",  "ReturnRequest"), ("orders", "RefundRequest"),
    ],
    "trade":  [
        ("myapp",        "TradeListing"), ("myapp",        "SmartTradeListing"), ("myapp",       "Trade"),
        ("smart_trade",  "TradeListing"), ("smart_trade",  "SmartTradeListing"),
    ],
    "wallet": [
        ("myapp",    "Wallet"), ("myapp",    "VendorWallet"),
        ("wallets",  "Wallet"), ("payments", "Wallet"),
    ],
    "payout": [
        ("myapp",    "Payout"), ("myapp",    "PayoutTransaction"),
        ("wallets",  "Payout"), ("payments", "Payout"),
    ],
}


def get_model(key):
    for app_label, model_name in MODEL_CANDIDATES.get(key, []):
        try:
            return apps.get_model(app_label, model_name)
        except LookupError:
            continue
    return None


def has_field(model, field_name):
    if not model:
        return False
    try:
        model._meta.get_field(field_name)
        return True
    except FieldDoesNotExist:
        return False


def field(obj, *names, default="-"):
    for name in names:
        try:
            value = getattr(obj, name)
            if callable(value):
                value = value()
            if value not in [None, ""]:
                return value
        except Exception:
            continue
    return default


def related_text(obj, related_name, *names, default="-"):
    related = getattr(obj, related_name, None)
    if not related:
        return default
    return field(related, *names, default=default)


def file_url(obj, name):
    value = getattr(obj, name, None)
    if not value:
        return ""
    try:
        return value.url
    except Exception:
        return str(value)


def set_first_existing_field(obj, names, value):
    for name in names:
        if hasattr(obj, name):
            setattr(obj, name, value)
            return True
    return False


def filter_status(queryset, model, status_fields, values):
    query = Q()
    used = False
    for name in status_fields:
        if has_field(model, name):
            query |= Q(**{f"{name}__in": values})
            used = True
    return queryset.filter(query) if used else queryset


def safe_money(value):
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, ValueError):
        return Decimal("0")


# ─── JWT helpers ─────────────────────────────────────────────────────────────

def get_tokens_for_user(user):
    """Generate a pair of JWT access/refresh tokens for a user."""
    refresh = RefreshToken.for_user(user)
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


def get_user_role(user):
    if user.is_staff or user.is_superuser:
        return "ADMIN"

    Vendor = get_model("vendor")
    if Vendor:
        try:
            if Vendor.objects.filter(user=user).exists():
                return "VENDOR"
        except Exception:
            pass

    try:
        if hasattr(user, "customer_profile") and user.customer_profile is not None:
            return "CUSTOMER"
    except Exception:
        pass

    return "CUSTOMER"


def user_payload(user):
    return {
        "id":       user.id,
        "username": user.username,
        "email":    user.email,
        "is_staff": user.is_staff,
        "role":     get_user_role(user),
    }


# ─── JSON decorator for staff-only API views ─────────────────────────────────

def api_staff_required(view_func):
    """Decorator: requires valid JWT + is_staff. Returns 401/403 JSON on failure."""
    @functools.wraps(view_func)
    def wrapper(request, *args, **kwargs):
        from rest_framework_simplejwt.authentication import JWTAuthentication
        from rest_framework.exceptions import AuthenticationFailed
        try:
            auth = JWTAuthentication()
            result = auth.authenticate(request)
            if result is None:
                return JsonResponse({"detail": "Authentication required."}, status=401)
            user, _ = result
            if not user.is_staff:
                return JsonResponse({"detail": "Admin access required."}, status=403)
            request.user = user
        except Exception:
            return JsonResponse({"detail": "Invalid or expired token."}, status=401)
        return view_func(request, *args, **kwargs)
    return wrapper


# ─── Row serialisers ─────────────────────────────────────────────────────────

def vendor_rows(queryset):
    rows = []
    for vendor in queryset:
        user = getattr(vendor, "user", None)
        rows.append({
            "id": vendor.pk,
            "business_name": field(vendor, "business_name", "shop_name", "company_name",
                                   default=f"Vendor #{vendor.pk}"),
            "username":      field(user, "username", default="") if user else field(vendor, "username", default=""),
            "user_email":    field(user, "email", default="") if user else field(vendor, "user_email", "email", default=""),
            "phone":         field(vendor, "phone", "mobile", "contact_number"),
            "mobile_money_number": field(vendor, "mobile_money_number", "momo_number", "payment_number"),
            "created_at":    field(vendor, "created_at", "submitted_at", default=""),
            "kyc_status":    field(vendor, "kyc_status", "status", default="PENDING"),
            "national_id_document": file_url(vendor, "national_id_document") or file_url(vendor, "national_id"),
            "business_registration_document": file_url(vendor, "business_registration_document") or file_url(vendor, "business_document"),
        })
    return rows


def product_rows(queryset):
    rows = []
    for product in queryset:
        vendor   = getattr(product, "vendor", None)
        category = getattr(product, "category", None)
        rows.append({
            "id":   product.pk,
            "name": field(product, "name", "title", default=f"Product #{product.pk}"),
            "vendor_name": related_text(product, "vendor", "business_name", "shop_name", "company_name",
                                        default=f"Vendor #{field(product, 'vendor_id', default='-')}") if vendor
                           else field(product, "vendor_name", default="-"),
            "category_name": related_text(product, "category", "name", "title", default="-") if category
                             else field(product, "category_name", default="-"),
            "price":    field(product, "price", "selling_price", default=0),
            "stock":    field(product, "stock", "quantity", default=0),
            "vehicle_compatibility": field(product, "vehicle_compatibility", "compatibility",
                                           default="No vehicle compatibility added"),
            "created_at": field(product, "created_at", default=""),
            "status":     field(product, "status", "approval_status", default="PENDING"),
        })
    return rows


def order_rows(queryset):
    rows = []

    for order in queryset:
        customer = getattr(order, "customer", None) or getattr(order, "user", None)

        if customer:
            customer_name = field(
                customer,
                "username",
                "email",
                default=f"User #{field(order, 'customer_id', 'user_id', default='-')}",
            )
        else:
            customer_name = field(
                order,
                "customer_name",
                "customer_phone",
                default=f"Guest Order #{order.pk}",
            )

        rows.append({
            "id": order.pk,
            "customer": customer_name,
            "customer_name": field(order, "customer_name", default=""),
            "customer_phone": field(order, "customer_phone", default=""),
            "customer_city": field(order, "customer_city", default=""),
            "created_at": field(order, "created_at", "ordered_at", default=""),
            "total_amount": field(order, "total_amount", "total", "amount", default=0),
            "delivery_fee": field(order, "delivery_fee", default=0),
            "payment_provider": field(order, "payment_provider", default=""),
            "payment_status": field(order, "payment_status", default="PENDING"),
            "order_status": field(order, "order_status", "status", default="PLACED"),
            "courier": field(order, "courier", "shipping_partner", default="-"),
            "tracking_number": field(order, "tracking_number", "tracking_id", default="-"),
        })

    return rows


def refund_rows(queryset):
    rows = []
    for refund in queryset:
        customer = getattr(refund, "customer", None) or getattr(refund, "user", None)
        order    = getattr(refund, "order", None)
        rows.append({
            "id":     refund.pk,
            "order":  field(order, "id", default=field(refund, "order_id", default="-")) if order
                      else field(refund, "order_id", default="-"),
            "customer": field(customer, "username", "email",
                              default=f"User #{field(refund, 'customer_id', 'user_id', default='-')}") if customer
                        else f"User #{field(refund, 'customer_id', 'user_id', default='-')}",
            "reason":     field(refund, "reason", default="-"),
            "comment":    field(refund, "comment", "description", default="-"),
            "created_at": field(refund, "created_at", default=""),
            "status":     field(refund, "status", default="PENDING"),
        })
    return rows


def trade_rows(queryset):
    rows = []
    for trade in queryset:
        seller = getattr(trade, "seller", None) or getattr(trade, "user", None)
        rows.append({
            "id":          trade.pk,
            "title":       field(trade, "title", "name", default=f"Listing #{trade.pk}"),
            "description": field(trade, "description", default="No description"),
            "seller": field(seller, "username", "email",
                            default=f"User #{field(trade, 'seller_id', 'user_id', default='-')}") if seller
                      else f"User #{field(trade, 'seller_id', 'user_id', default='-')}",
            "price":      field(trade, "price", "expected_price", default=0),
            "status":     field(trade, "status", default="PENDING"),
            "created_at": field(trade, "created_at", default=""),
        })
    return rows


def wallet_rows(queryset):
    rows = []
    for wallet in queryset:
        vendor = getattr(wallet, "vendor", None)
        rows.append({
            "id":        wallet.pk,
            "vendor_id": field(wallet, "vendor_id", default=""),
            "vendor_name": related_text(wallet, "vendor", "business_name", "shop_name", "company_name",
                                        default=f"Vendor #{field(wallet, 'vendor_id', default='-')}") if vendor
                           else field(wallet, "vendor_name", default=f"Vendor #{field(wallet, 'vendor_id', default='-')}"),
            "current_balance":  field(wallet, "current_balance", "balance", default=0),
            "pending_earnings": field(wallet, "pending_earnings", default=0),
            "paid_earnings":    field(wallet, "paid_earnings", default=0),
        })
    return rows



def api_health(request):
    """GET /api/health/ - quick frontend/backend connectivity test."""
    return JsonResponse({"status": "ok", "message": "Backend connected"})

# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API VIEWS
# ═══════════════════════════════════════════════════════════════════════════════

@csrf_exempt
@require_http_methods(["POST", "OPTIONS"])
def register_api(request):
    """POST /api/auth/register/"""
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        data = request.POST

    username = data.get("username", "").strip()
    email = data.get("email", "").strip()
    password = data.get("password", "").strip()
    role = (data.get("role") or "CUSTOMER").strip().upper()

    if not username or not email or not password:
        return JsonResponse(
            {"detail": "Username, email and password are required."},
            status=400,
        )

    if User.objects.filter(username=username).exists():
        return JsonResponse({"detail": "Username already exists."}, status=400)

    if User.objects.filter(email=email).exists():
        return JsonResponse({"detail": "Email already exists."}, status=400)

    full_name = (data.get("full_name") or username).strip()
    first_name = full_name.split(" ", 1)[0] if full_name else ""
    last_name = full_name.split(" ", 1)[1] if " " in full_name else ""

    # Vendor KYC file validation before creating user
    if role == "VENDOR":
        Vendor = get_model("vendor")

        if not Vendor:
            return JsonResponse({"detail": "Vendor model not found."}, status=404)

        national_doc = (
            request.FILES.get("national_id_document")
            or request.FILES.get("national_id")
        )

        business_doc = (
            request.FILES.get("business_registration_document")
            or request.FILES.get("business_document")
        )

        if not national_doc:
            return JsonResponse(
                {"detail": "National ID document is required."},
                status=400,
            )

        if not business_doc:
            return JsonResponse(
                {"detail": "Business registration document is required."},
                status=400,
            )

    with transaction.atomic():
        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
        )

        if role == "VENDOR":
            Vendor = get_model("vendor")

            business_name = (
                data.get("business_name")
                or data.get("shop_name")
                or data.get("company_name")
                or username
            )

            vendor = Vendor(user=user)

            set_first_existing_field(
                vendor,
                ["business_name", "shop_name", "company_name"],
                business_name,
            )

            set_first_existing_field(
                vendor,
                ["phone", "mobile", "contact_number"],
                data.get("phone", ""),
            )

            set_first_existing_field(
                vendor,
                ["user_email", "email"],
                email,
            )

            set_first_existing_field(
                vendor,
                ["mobile_money_number", "momo_number", "payment_number"],
                data.get("mobile_money_number", ""),
            )

            set_first_existing_field(
                vendor,
                ["kyc_status", "status"],
                "SUBMITTED",
            )

            if hasattr(vendor, "submitted_at"):
                vendor.submitted_at = timezone.now()

            national_doc = (
                request.FILES.get("national_id_document")
                or request.FILES.get("national_id")
            )

            business_doc = (
                request.FILES.get("business_registration_document")
                or request.FILES.get("business_document")
            )

            if hasattr(vendor, "national_id_document"):
                vendor.national_id_document = national_doc
            elif hasattr(vendor, "national_id"):
                vendor.national_id = national_doc

            if hasattr(vendor, "business_registration_document"):
                vendor.business_registration_document = business_doc
            elif hasattr(vendor, "business_document"):
                vendor.business_document = business_doc

            vendor.save()

            Wallet = get_model("wallet")
            if Wallet:
                Wallet.objects.get_or_create(vendor=vendor)

            # IMPORTANT: no auto-login token for vendor
            return JsonResponse(
                {
                    "detail": "Vendor registered successfully. KYC submitted for admin approval.",
                    "kyc_status": "SUBMITTED",
                },
                status=201,
            )

        # Customer registration
        try:
            CustomerProfile = apps.get_model("myapp", "CustomerProfile")

            CustomerProfile.objects.create(
                user=user,
                full_name=full_name,
                phone=data.get("phone", ""),
                address=data.get("address", ""),
                city=data.get("city", ""),
            )
        except LookupError:
            pass

    tokens = get_tokens_for_user(user)

    return JsonResponse(
        {
            "access": tokens["access"],
            "refresh": tokens["refresh"],
            "user": user_payload(user),
        },
        status=201,
    )


@csrf_exempt
@require_http_methods(["POST", "OPTIONS"])
def login_api(request):
    """
    POST /api/auth/login/
    Body: { email, password } or { username, password }
    """
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        data = request.POST

    identifier = (data.get("email") or data.get("username") or "").strip()
    password = data.get("password", "").strip()

    if not identifier or not password:
        return JsonResponse(
            {"detail": "Email/username and password are required."},
            status=400,
        )

    username = identifier

    if "@" in identifier:
        try:
            username = User.objects.get(email=identifier).username
        except User.DoesNotExist:
            return JsonResponse(
                {"detail": "Invalid email or password."},
                status=401,
            )

    user = authenticate(request, username=username, password=password)

    if user is None:
        return JsonResponse({"detail": "Invalid credentials."}, status=401)

    role = get_user_role(user)

    # Vendor login allowed only after admin KYC approval
    if role == "VENDOR":
        Vendor = get_model("vendor")
        vendor = Vendor.objects.filter(user=user).first() if Vendor else None

        if not vendor:
            return JsonResponse(
                {"detail": "Vendor profile not found. Please contact admin."},
                status=403,
            )

        kyc_status = field(vendor, "kyc_status", "status", default="PENDING")

        if kyc_status != "APPROVED":
            return JsonResponse(
                {
                    "detail": "Your KYC is not approved yet. Please wait for admin approval.",
                    "kyc_status": kyc_status,
                },
                status=403,
            )

    tokens = get_tokens_for_user(user)

    return JsonResponse(
        {
            "access": tokens["access"],
            "refresh": tokens["refresh"],
            "user": user_payload(user),
        }
    )


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
def me_api(request):
    """GET /api/auth/me/  – requires Bearer token."""
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    from rest_framework_simplejwt.authentication import JWTAuthentication
    try:
        auth   = JWTAuthentication()
        result = auth.authenticate(request)
        if result is None:
            return JsonResponse({"detail": "Authentication required."}, status=401)
        user, _ = result
    except Exception:
        return JsonResponse({"detail": "Invalid or expired token."}, status=401)

    return JsonResponse({"user": user_payload(user)})


# ═══════════════════════════════════════════════════════════════════════════════
# JSON ADMIN API VIEWS  (require Bearer token + is_staff)
# ═══════════════════════════════════════════════════════════════════════════════

def _parse_body(request):
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}


@api_staff_required
def api_admin_dashboard(request):
    Vendor  = get_model("vendor")
    Product = get_model("product")
    Order   = get_model("order")
    Refund  = get_model("refund")

    pending_vendors  = filter_status(Vendor.objects.all(),  Vendor,  ["kyc_status", "status"], ["PENDING", "SUBMITTED"]).count() if Vendor  else 0
    pending_products = filter_status(Product.objects.all(), Product, ["status", "approval_status"], ["PENDING", "SUBMITTED"]).count() if Product else 0
    total_orders     = Order.objects.count()  if Order  else 0
    refund_requests  = filter_status(Refund.objects.all(),  Refund,  ["status"], ["PENDING", "OPEN"]).count() if Refund else 0

    return JsonResponse({
        "pending_vendors":  pending_vendors,
        "pending_products": pending_products,
        "total_orders":     total_orders,
        "refund_requests":  refund_requests,
    })


@api_staff_required
def api_admin_vendors(request):
    Vendor    = get_model("vendor")
    queryset  = []
    if Vendor:
        qs = filter_status(Vendor.objects.all(), Vendor, ["kyc_status", "status"], ["PENDING", "SUBMITTED"])
        queryset = qs.order_by("-pk")
    return JsonResponse({"vendors": vendor_rows(queryset)})


@csrf_exempt
@api_staff_required
def api_approve_vendor(request, pk):
    Vendor = get_model("vendor")
    if not Vendor:
        return JsonResponse({"detail": "Vendor model not found."}, status=404)
    vendor = get_object_or_404(Vendor, pk=pk)
    set_first_existing_field(vendor, ["kyc_status", "status"], "APPROVED")
    set_first_existing_field(vendor, ["admin_remarks", "remarks", "rejection_reason"], "")
    vendor.save()
    return JsonResponse({"detail": "Vendor approved."})


@csrf_exempt
@api_staff_required
def api_reject_vendor(request, pk):
    Vendor = get_model("vendor")
    if not Vendor:
        return JsonResponse({"detail": "Vendor model not found."}, status=404)
    vendor  = get_object_or_404(Vendor, pk=pk)
    remarks = _parse_body(request).get("remarks", "")
    set_first_existing_field(vendor, ["kyc_status", "status"], "REJECTED")
    set_first_existing_field(vendor, ["admin_remarks", "remarks", "rejection_reason"], remarks)
    vendor.save()
    return JsonResponse({"detail": "Vendor rejected."})


@api_staff_required
def api_admin_products(request):
    Product = get_model("product")
    status = request.GET.get("status", "")

    queryset = []

    if Product:
        qs = Product.objects.all().order_by("-pk")

        if status:
            if has_field(Product, "status"):
                qs = qs.filter(status=status)
            elif has_field(Product, "approval_status"):
                qs = qs.filter(approval_status=status)

        queryset = qs

    return JsonResponse({"products": product_rows(queryset)})


@csrf_exempt
@api_staff_required
def api_approve_product(request, pk):
    Product = get_model("product")
    if not Product:
        return JsonResponse({"detail": "Product model not found."}, status=404)
    product = get_object_or_404(Product, pk=pk)
    set_first_existing_field(product, ["status", "approval_status"], "LIVE")
    set_first_existing_field(product, ["rejection_reason", "admin_remarks"], "")
    product.save()
    return JsonResponse({"detail": "Product approved."})


@csrf_exempt
@api_staff_required
def api_reject_product(request, pk):
    Product = get_model("product")
    if not Product:
        return JsonResponse({"detail": "Product model not found."}, status=404)
    product = get_object_or_404(Product, pk=pk)
    reason  = _parse_body(request).get("reason", "")
    set_first_existing_field(product, ["status", "approval_status"], "REJECTED")
    set_first_existing_field(product, ["rejection_reason", "admin_remarks"], reason)
    product.save()
    return JsonResponse({"detail": "Product rejected."})


@api_staff_required
def api_admin_orders(request):
    Order       = get_model("order")
    queryset    = Order.objects.all().order_by("-pk") if Order else []
    order_status   = request.GET.get("status", "")
    payment_status = request.GET.get("payment", "")
    if Order and order_status:
        sf = "order_status" if has_field(Order, "order_status") else "status"
        queryset = queryset.filter(**{sf: order_status})
    if Order and payment_status and has_field(Order, "payment_status"):
        queryset = queryset.filter(payment_status=payment_status)
    return JsonResponse({"orders": order_rows(queryset)})


@api_staff_required
def api_admin_refunds(request):
    Refund   = get_model("refund")
    queryset = Refund.objects.all().order_by("-pk") if Refund else []
    return JsonResponse({"refunds": refund_rows(queryset)})


@csrf_exempt
@api_staff_required
def api_approve_refund(request, pk):
    Refund = get_model("refund")
    if not Refund:
        return JsonResponse({"detail": "Refund model not found."}, status=404)
    refund = get_object_or_404(Refund, pk=pk)
    set_first_existing_field(refund, ["status"], "APPROVED")
    refund.save()
    return JsonResponse({"detail": "Refund approved."})


@csrf_exempt
@api_staff_required
def api_reject_refund(request, pk):
    Refund = get_model("refund")
    if not Refund:
        return JsonResponse({"detail": "Refund model not found."}, status=404)
    refund = get_object_or_404(Refund, pk=pk)
    set_first_existing_field(refund, ["status"], "REJECTED")
    refund.save()
    return JsonResponse({"detail": "Refund rejected."})


@api_staff_required
def api_admin_wallets(request):
    Wallet   = get_model("wallet")
    queryset = Wallet.objects.all().order_by("-pk") if Wallet else []
    return JsonResponse({"wallets": wallet_rows(queryset)})


@csrf_exempt
@api_staff_required
@transaction.atomic
def api_admin_payouts(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed."}, status=405)

    Wallet = get_model("wallet")
    if not Wallet:
        return JsonResponse({"detail": "Wallet model not found."}, status=404)

    data      = _parse_body(request)
    wallet_pk = data.get("wallet_id")
    amount    = safe_money(data.get("amount", 0))

    if not wallet_pk:
        return JsonResponse({"detail": "wallet_id is required."}, status=400)
    if amount <= 0:
        return JsonResponse({"detail": "Enter a valid payout amount."}, status=400)

    wallet = get_object_or_404(Wallet, pk=wallet_pk)
    balance_field = "current_balance" if has_field(Wallet, "current_balance") else "balance" if has_field(Wallet, "balance") else None
    if not balance_field:
        return JsonResponse({"detail": "Wallet balance field not found."}, status=400)

    current_balance = safe_money(getattr(wallet, balance_field, 0))
    if amount > current_balance:
        return JsonResponse({"detail": "Payout amount exceeds current balance."}, status=400)

    Payout = get_model("payout")
    if Payout:
        create_kwargs = {}
        if has_field(Payout, "vendor") and hasattr(wallet, "vendor"):
            create_kwargs["vendor"] = wallet.vendor
        if has_field(Payout, "wallet"):
            create_kwargs["wallet"] = wallet
        if has_field(Payout, "amount"):
            create_kwargs["amount"] = amount
        if has_field(Payout, "status"):
            create_kwargs["status"] = "PENDING"
        if has_field(Payout, "created_by"):
            create_kwargs["created_by"] = request.user
        Payout.objects.create(**create_kwargs)

    setattr(wallet, balance_field, current_balance - amount)
    if hasattr(wallet, "paid_earnings"):
        wallet.paid_earnings = safe_money(wallet.paid_earnings) + amount
    wallet.save()

    return JsonResponse({"detail": "Payout created successfully."}, status=201)


@api_staff_required
def api_admin_trade(request):
    Trade    = get_model("trade")
    queryset = Trade.objects.all().order_by("-pk") if Trade else []
    return JsonResponse({"trades": trade_rows(queryset)})



# ═══════════════════════════════════════════════════════════════════════════════
# AUTHENTICATED CUSTOMER + VENDOR API VIEWS
# ═══════════════════════════════════════════════════════════════════════════════

def authenticated_user(request, required=True):
    """Return a Django user from session or Bearer JWT. Return None when optional."""
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return user

    auth_header = request.META.get("HTTP_AUTHORIZATION", "")
    if auth_header:
        from rest_framework_simplejwt.authentication import JWTAuthentication
        try:
            result = JWTAuthentication().authenticate(request)
            if result:
                user, _ = result
                request.user = user
                return user
        except Exception:
            if required:
                raise
            return None

    if required:
        raise PermissionError("Authentication required.")
    return None


def api_login_required(view_func):
    @functools.wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.method == "OPTIONS":
            return JsonResponse({"message": "OK"})
        try:
            request.user = authenticated_user(request, required=True)
        except Exception:
            return JsonResponse({"detail": "Authentication required or token expired."}, status=401)
        return view_func(request, *args, **kwargs)
    return wrapper


def _request_data(request):
    """Parse JSON or multipart/form data."""
    if request.content_type and request.content_type.startswith("multipart/form-data"):
        return request.POST
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return request.POST or {}


def current_vendor_for_user(user, create=False, data=None):
    Vendor = get_model("vendor")
    if not Vendor:
        return None

    vendor = Vendor.objects.filter(user=user).first()
    if vendor or not create:
        return vendor

    data = data or {}
    business_name = (
        data.get("business_name")
        or data.get("shop_name")
        or data.get("company_name")
        or user.username
    )
    vendor = Vendor.objects.create(
        user=user,
        business_name=business_name,
        shop_name=business_name,
        company_name=business_name,
        phone=data.get("phone", ""),
        mobile=data.get("phone", ""),
        contact_number=data.get("phone", ""),
        user_email=user.email,
        email=user.email,
        kyc_status="PENDING",
        status="PENDING",
    )

    Wallet = get_model("wallet")
    if Wallet:
        Wallet.objects.get_or_create(vendor=vendor)

    return vendor


def vendor_required_response(request):
    vendor = current_vendor_for_user(request.user, create=True)
    if not vendor:
        return None, JsonResponse({"detail": "Vendor model not found."}, status=404)
    return vendor, None


def order_detail_payload(order):
    items = []
    try:
        for item in order.items.select_related("product"):
            product = item.product
            items.append({
                "id": item.id,
                "product_id": product.id if product else None,
                "name": field(product, "name", "title", default="Product") if product else "Product",
                "qty": item.quantity,
                "price": float(item.price or 0),
                "total": float((item.price or 0) * item.quantity),
            })
    except Exception:
        pass

    return {
        "id": order.id,
        "order_id": order.id,
        "date": str(field(order, "created_at", "ordered_at", default="")),
        "created_at": str(field(order, "created_at", "ordered_at", default="")),
        "customer": related_text(order, "customer", "username", "email", default=field(order, "customer_name", default="Customer")),
        "customer_name": field(order, "customer_name", default=""),
        "customer_phone": field(order, "customer_phone", default=""),
        "customer_address": field(order, "customer_address", default=""),
        "customer_city": field(order, "customer_city", default=""),
        "total": float(field(order, "total_amount", "total", "amount", default=0)),
        "total_amount": float(field(order, "total_amount", "total", "amount", default=0)),
        "delivery_fee": float(field(order, "delivery_fee", default=0)),
        "payment_status": field(order, "payment_status", default="PENDING"),
        "status": field(order, "order_status", "status", default="PLACED"),
        "order_status": field(order, "order_status", "status", default="PLACED"),
        "courier": field(order, "courier", "shipping_partner", default=""),
        "tracking_number": field(order, "tracking_number", "tracking_id", default=""),
        "payment_provider": field(order, "payment_provider", default=""),
        "payment_momo": field(order, "payment_momo", default=""),
        "order_note": field(order, "order_note", default=""),
        "items": items,
    }


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
@api_login_required
def api_customer_orders(request):
    Order = get_model("order")
    if not Order:
        return JsonResponse({"orders": []})

    if request.user.is_staff:
        queryset = Order.objects.all().order_by("-pk")
    else:
        queryset = Order.objects.filter(customer=request.user).order_by("-pk")

    return JsonResponse({"orders": [order_detail_payload(order) for order in queryset]})


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
@api_login_required
def api_customer_order_detail(request, pk):
    Order = get_model("order")
    if not Order:
        return JsonResponse({"detail": "Order model not found."}, status=404)

    if request.user.is_staff:
        queryset = Order.objects.all()
    else:
        vendor = current_vendor_for_user(request.user, create=False)
        if vendor:
            queryset = Order.objects.filter(Q(customer=request.user) | Q(items__product__vendor=vendor)).distinct()
        else:
            queryset = Order.objects.filter(customer=request.user)

    order = get_object_or_404(queryset, pk=pk)
    return JsonResponse({"order": order_detail_payload(order)})


@csrf_exempt
@require_http_methods(["POST", "OPTIONS"])
@api_login_required
def api_create_return_request(request, order_id):
    data = _request_data(request)
    Order = get_model("order")
    Refund = get_model("refund")
    if not Order or not Refund:
        return JsonResponse({"detail": "Order or refund model not found."}, status=404)

    queryset = Order.objects.all() if request.user.is_staff else Order.objects.filter(customer=request.user)
    order = get_object_or_404(queryset, pk=order_id)

    refund = Refund.objects.create(
        order=order,
        customer=request.user if not request.user.is_staff else getattr(order, "customer", None),
        reason=data.get("reason", ""),
        comment=data.get("comment", ""),
        description=data.get("comment", ""),
        status="PENDING",
    )
    return JsonResponse({"detail": "Return request submitted.", "refund_id": refund.id, "status": refund.status}, status=201)


@csrf_exempt
@require_http_methods(["POST", "OPTIONS"])
def api_initiate_payment(request):
    """Demo payment endpoint. Real MTN/Airtel/Flutterwave webhooks can update this later."""
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})
    data = _request_data(request)
    order_id = data.get("order_id") or data.get("id")
    Order = get_model("order")
    if not Order:
        return JsonResponse({"detail": "Order model not found."}, status=404)
    order = get_object_or_404(Order, pk=order_id)
    return JsonResponse({
        "detail": "Payment prompt initiated in demo mode.",
        "order_id": order.id,
        "payment_status": field(order, "payment_status", default="PENDING"),
    })


@csrf_exempt
@require_http_methods(["GET", "POST", "OPTIONS"])
@api_login_required
def api_vendor_kyc(request):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    if request.method == "GET":
        return JsonResponse({"vendor": vendor_rows([vendor])[0]})

    data = _request_data(request)

    for attr, keys in {
        "business_name": ["business_name", "shop_name", "company_name"],
        "shop_name": ["business_name", "shop_name", "company_name"],
        "company_name": ["business_name", "shop_name", "company_name"],
        "phone": ["phone", "mobile", "contact_number"],
        "mobile": ["phone", "mobile", "contact_number"],
        "contact_number": ["phone", "mobile", "contact_number"],
        "mobile_money_number": ["mobile_money_number", "momo_number", "payment_number"],
        "momo_number": ["mobile_money_number", "momo_number", "payment_number"],
        "payment_number": ["mobile_money_number", "momo_number", "payment_number"],
    }.items():
        for key in keys:
            value = data.get(key)
            if value:
                setattr(vendor, attr, value)
                break

    national_doc = request.FILES.get("national_id_document") or request.FILES.get("national_id")
    business_doc = request.FILES.get("business_registration_document") or request.FILES.get("business_document")
    if national_doc:
        vendor.national_id_document = national_doc
    if business_doc:
        vendor.business_registration_document = business_doc

    vendor.user_email = vendor.user.email if vendor.user else vendor.user_email
    vendor.email = vendor.user.email if vendor.user else vendor.email
    vendor.kyc_status = "SUBMITTED"
    vendor.status = "SUBMITTED"
    vendor.submitted_at = timezone.now()
    vendor.save()

    return JsonResponse({"detail": "KYC submitted successfully.", "vendor": vendor_rows([vendor])[0]})


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
@api_login_required
def api_vendor_dashboard(request):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    Product = get_model("product")
    Order = get_model("order")
    Wallet = get_model("wallet")
    products = Product.objects.filter(vendor=vendor) if Product else []

    total_products = products.count() if Product else 0
    live_products = products.filter(Q(status="LIVE") | Q(approval_status="LIVE") | Q(approval_status="APPROVED")).count() if Product else 0
    pending_products = products.filter(Q(status="PENDING") | Q(status="SUBMITTED") | Q(approval_status="PENDING") | Q(approval_status="SUBMITTED")).count() if Product else 0
    low_stock = products.filter(stock__lt=10).count() if Product and has_field(Product, "stock") else 0

    total_orders = 0
    pending_orders = 0
    if Order and Product:
        vendor_product_ids = list(products.values_list("id", flat=True))
        total_orders = Order.objects.filter(items__product_id__in=vendor_product_ids).distinct().count() if vendor_product_ids else 0
        pending_orders = Order.objects.filter(items__product_id__in=vendor_product_ids, order_status__in=["PLACED", "PAID", "PACKED"]).distinct().count() if vendor_product_ids else 0

    wallet = Wallet.objects.filter(vendor=vendor).first() if Wallet else None
    if not wallet and Wallet:
        wallet = Wallet.objects.create(vendor=vendor)

    return JsonResponse({
        "vendor": vendor_rows([vendor])[0],
        "stats": {
            "total_products": total_products,
            "live_products": live_products,
            "pending_products": pending_products,
            "low_stock": low_stock,
            "total_orders": total_orders,
            "pending_orders": pending_orders,
            "wallet_balance": float(field(wallet, "current_balance", "balance", default=0)) if wallet else 0,
        },
        "recent_products": [product_public_row(product, request) for product in list(products[:5])] if Product else [],
    })


def _category_from_name(category_name):
    if not category_name:
        return None
    try:
        Category = apps.get_model("myapp", "Category")
    except LookupError:
        return None
    category, _ = Category.objects.get_or_create(name=category_name)
    return category


def _save_product_from_request(product, vendor, request):
    data = _request_data(request)
    product.vendor = vendor
    product.name = data.get("name", data.get("title", product.name or "Untitled Product"))
    product.title = product.name
    product.description = data.get("description", getattr(product, "description", "") or "")

    category_name = data.get("category") or data.get("category_name")
    category = _category_from_name(category_name)
    if category:
        product.category = category

    price = data.get("price") or data.get("selling_price") or 0
    stock = data.get("stock") or data.get("quantity") or 0
    try:
        price_value = Decimal(str(price))
    except Exception:
        price_value = Decimal("0")
    try:
        stock_value = int(stock)
    except Exception:
        stock_value = 0

    product.price = price_value
    product.selling_price = price_value
    product.stock = max(0, stock_value)
    product.quantity = max(0, stock_value)
    product.vehicle_compatibility = data.get("vehicle_compatibility", data.get("vehicle", getattr(product, "vehicle_compatibility", "") or ""))
    product.compatibility = product.vehicle_compatibility

    status = (data.get("status") or "PENDING").upper()
    if status in ["LIVE", "APPROVED"] and not request.user.is_staff:
        status = "PENDING"
    if status == "SUBMIT":
        status = "PENDING"
    product.status = status
    product.approval_status = "LIVE" if status == "LIVE" else status

    image = request.FILES.get("image")
    if image:
        product.image = image

    product.save()
    return product


@csrf_exempt
@require_http_methods(["GET", "POST", "OPTIONS"])
@api_login_required
def api_vendor_products(request):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    Product = get_model("product")
    if not Product:
        return JsonResponse({"detail": "Product model not found."}, status=404)

    if request.method == "GET":
        products = Product.objects.filter(vendor=vendor).order_by("-pk")
        return JsonResponse({"products": [product_public_row(product, request) for product in products]})

    product = Product(vendor=vendor, name="Untitled Product")
    product = _save_product_from_request(product, vendor, request)
    return JsonResponse({"detail": "Product saved successfully.", "product": product_public_row(product, request)}, status=201)


@csrf_exempt
@require_http_methods(["GET", "PUT", "POST", "DELETE", "OPTIONS"])
@api_login_required
def api_vendor_product_detail(request, pk):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    Product = get_model("product")
    if not Product:
        return JsonResponse({"detail": "Product model not found."}, status=404)

    product = get_object_or_404(Product, pk=pk, vendor=vendor)

    if request.method == "GET":
        return JsonResponse({"product": product_public_row(product, request)})

    if request.method == "DELETE":
        product.delete()
        return JsonResponse({"detail": "Product deleted successfully."})

    product = _save_product_from_request(product, vendor, request)
    return JsonResponse({"detail": "Product updated successfully.", "product": product_public_row(product, request)})


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
@api_login_required
def api_vendor_orders(request):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    Product = get_model("product")
    Order = get_model("order")
    if not Product or not Order:
        return JsonResponse({"orders": []})

    product_ids = Product.objects.filter(vendor=vendor).values_list("id", flat=True)
    orders = Order.objects.filter(items__product_id__in=product_ids).distinct().order_by("-pk")
    status = request.GET.get("status", "")
    if status:
        orders = orders.filter(Q(order_status=status) | Q(status=status))
    return JsonResponse({"orders": [order_detail_payload(order) for order in orders]})


@csrf_exempt
@require_http_methods(["PUT", "POST", "OPTIONS"])
@api_login_required
def api_vendor_order_status(request, pk):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    Product = get_model("product")
    Order = get_model("order")
    if not Product or not Order:
        return JsonResponse({"detail": "Order model not found."}, status=404)

    product_ids = Product.objects.filter(vendor=vendor).values_list("id", flat=True)
    order = get_object_or_404(Order.objects.filter(items__product_id__in=product_ids).distinct(), pk=pk)
    data = _request_data(request)
    status = (data.get("status") or data.get("order_status") or "").upper()
    allowed = ["PLACED", "PAID", "PACKED", "SHIPPED", "DELIVERED", "CANCELLED"]
    if status not in allowed:
        return JsonResponse({"detail": "Invalid order status."}, status=400)
    order.order_status = status
    order.status = status
    order.save()
    return JsonResponse({"detail": "Order status updated.", "order": order_detail_payload(order)})


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
@api_login_required
def api_vendor_wallet(request):
    vendor, error = vendor_required_response(request)
    if error:
        return error

    Wallet = get_model("wallet")
    Payout = get_model("payout")
    if not Wallet:
        return JsonResponse({"detail": "Wallet model not found."}, status=404)

    wallet, _ = Wallet.objects.get_or_create(vendor=vendor)
    transactions = []
    if Payout:
        for payout in Payout.objects.filter(wallet=wallet).order_by("-pk")[:20]:
            transactions.append({
                "date": str(field(payout, "created_at", default="")),
                "type": "PAYOUT",
                "amount": float(field(payout, "amount", default=0)),
                "status": field(payout, "status", default="PENDING"),
                "desc": f"Payout #{payout.id}",
            })

    return JsonResponse({"wallet": wallet_rows([wallet])[0], "transactions": transactions})

# ═══════════════════════════════════════════════════════════════════════════════
# TEMPLATE-BASED ADMIN PANEL (session auth)
# ═══════════════════════════════════════════════════════════════════════════════

@never_cache
def backend_login_view(request):
    next_url = request.GET.get("next") or request.POST.get("next") or reverse("adminpanel:dashboard")

    if not url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = reverse("adminpanel:dashboard")

    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "").strip()

        if not username or not password:
            messages.error(request, "Username and password are required.")
            return render(request, "adminpanel/login.html", {"next_url": next_url})

        user = authenticate(request, username=username, password=password)

        if user is None:
            messages.error(request, "Invalid username or password.")
            return render(request, "adminpanel/login.html", {"next_url": next_url})

        if not user.is_staff:
            messages.error(request, "Only admin/staff users can login.")
            return render(request, "adminpanel/login.html", {"next_url": next_url})

        login(request, user)
        messages.success(request, "Login successful.")
        return redirect(next_url)

    return render(request, "adminpanel/login.html", {"next_url": next_url})


def backend_logout_view(request):
    logout(request)
    messages.success(request, "Logged out successfully.")
    return redirect("adminpanel:login")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def admin_dashboard(request):
    Vendor  = get_model("vendor")
    Product = get_model("product")
    Order   = get_model("order")
    Refund  = get_model("refund")

    pending_vendors  = filter_status(Vendor.objects.all(),  Vendor,  ["kyc_status", "status"], ["PENDING", "SUBMITTED"]).count() if Vendor  else 0
    pending_products = filter_status(Product.objects.all(), Product, ["status", "approval_status"], ["PENDING", "SUBMITTED"]).count() if Product else 0
    total_orders     = Order.objects.count()  if Order  else 0
    refund_requests  = filter_status(Refund.objects.all(),  Refund,  ["status"], ["PENDING", "OPEN"]).count() if Refund else 0

    stats = [
        {"label": "Pending Vendors",  "value": pending_vendors,  "sub": "KYC approvals waiting"},
        {"label": "Pending Products", "value": pending_products, "sub": "Products waiting review"},
        {"label": "Total Orders",     "value": total_orders,     "sub": "All order records"},
        {"label": "Refund Requests",  "value": refund_requests,  "sub": "Open refund queue"},
    ]
    return render(request, "adminpanel/dashboard.html", {"stats": stats, "active": "dashboard"})


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def vendor_approvals(request):
    Vendor   = get_model("vendor")
    queryset = []
    if Vendor:
        queryset = filter_status(Vendor.objects.all(), Vendor, ["kyc_status", "status"],
                                 ["PENDING", "SUBMITTED"]).order_by("-pk")
    return render(request, "adminpanel/vendors.html", {"vendors": vendor_rows(queryset), "active": "vendors"})


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def approve_vendor_view(request, pk):
    Vendor = get_model("vendor")
    if not Vendor:
        messages.error(request, "Vendor model not found.")
        return redirect("adminpanel:vendors")
    vendor = get_object_or_404(Vendor, pk=pk)
    set_first_existing_field(vendor, ["kyc_status", "status"], "APPROVED")
    set_first_existing_field(vendor, ["admin_remarks", "remarks", "rejection_reason"], "")
    vendor.save()
    messages.success(request, "Vendor approved successfully.")
    return redirect("adminpanel:vendors")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def reject_vendor_view(request, pk):
    Vendor = get_model("vendor")
    if not Vendor:
        messages.error(request, "Vendor model not found.")
        return redirect("adminpanel:vendors")
    vendor  = get_object_or_404(Vendor, pk=pk)
    remarks = request.POST.get("remarks", "")
    set_first_existing_field(vendor, ["kyc_status", "status"], "REJECTED")
    set_first_existing_field(vendor, ["admin_remarks", "remarks", "rejection_reason"], remarks)
    vendor.save()
    messages.success(request, "Vendor rejected successfully.")
    return redirect("adminpanel:vendors")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def product_approvals(request):
    Product = get_model("product")
    queryset = []

    if Product:
        queryset = Product.objects.all().order_by("-pk")

    return render(request, "adminpanel/products.html", {
        "products": product_rows(queryset),
        "active": "products",
    })


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def approve_product_view(request, pk):
    Product = get_model("product")
    if not Product:
        messages.error(request, "Product model not found.")
        return redirect("adminpanel:products")
    product = get_object_or_404(Product, pk=pk)
    set_first_existing_field(product, ["status", "approval_status"], "LIVE")
    set_first_existing_field(product, ["rejection_reason", "admin_remarks"], "")
    product.save()
    messages.success(request, "Product approved successfully.")
    return redirect("adminpanel:products")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def reject_product_view(request, pk):
    Product = get_model("product")
    if not Product:
        messages.error(request, "Product model not found.")
        return redirect("adminpanel:products")
    product = get_object_or_404(Product, pk=pk)
    reason  = request.POST.get("reason", "")
    set_first_existing_field(product, ["status", "approval_status"], "REJECTED")
    set_first_existing_field(product, ["rejection_reason", "admin_remarks"], reason)
    product.save()
    messages.success(request, "Product rejected successfully.")
    return redirect("adminpanel:products")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def orders_management(request):
    Order        = get_model("order")
    queryset     = Order.objects.all().order_by("-pk") if Order else []
    order_status   = request.GET.get("status", "")
    payment_status = request.GET.get("payment", "")
    if Order and order_status:
        sf = "order_status" if has_field(Order, "order_status") else "status"
        queryset = queryset.filter(**{sf: order_status})
    if Order and payment_status and has_field(Order, "payment_status"):
        queryset = queryset.filter(payment_status=payment_status)
    return render(request, "adminpanel/orders.html", {
        "orders": order_rows(queryset),
        "selected_status": order_status,
        "selected_payment": payment_status,
        "active": "orders",
    })


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def refund_management(request):
    Refund   = get_model("refund")
    queryset = Refund.objects.all().order_by("-pk") if Refund else []
    return render(request, "adminpanel/refunds.html", {"refunds": refund_rows(queryset), "active": "refunds"})


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def approve_refund_view(request, pk):
    Refund = get_model("refund")
    if not Refund:
        messages.error(request, "Refund model not found.")
        return redirect("adminpanel:refunds")
    refund = get_object_or_404(Refund, pk=pk)
    set_first_existing_field(refund, ["status"], "APPROVED")
    refund.save()
    messages.success(request, "Refund approved successfully.")
    return redirect("adminpanel:refunds")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def reject_refund_view(request, pk):
    Refund = get_model("refund")
    if not Refund:
        messages.error(request, "Refund model not found.")
        return redirect("adminpanel:refunds")
    refund = get_object_or_404(Refund, pk=pk)
    set_first_existing_field(refund, ["status"], "REJECTED")
    refund.save()
    messages.success(request, "Refund rejected successfully.")
    return redirect("adminpanel:refunds")


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def trade_overview(request):
    Trade    = get_model("trade")
    queryset = Trade.objects.all().order_by("-pk") if Trade else []
    return render(request, "adminpanel/trade.html", {"trades": trade_rows(queryset), "active": "trade"})


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
def wallet_payouts(request):
    Wallet   = get_model("wallet")
    queryset = Wallet.objects.all().order_by("-pk") if Wallet else []
    return render(request, "adminpanel/payouts.html", {"wallets": wallet_rows(queryset), "active": "payouts"})


@staff_member_required(login_url=CUSTOM_LOGIN_URL)
@transaction.atomic
def create_payout_view(request, pk):
    Wallet = get_model("wallet")
    if not Wallet:
        messages.error(request, "Wallet model not found.")
        return redirect("adminpanel:payouts")

    wallet = get_object_or_404(Wallet, pk=pk)
    amount = safe_money(request.POST.get("amount") or field(wallet, "current_balance", "balance", default=0))

    if has_field(Wallet, "current_balance"):
        balance_field = "current_balance"
    elif has_field(Wallet, "balance"):
        balance_field = "balance"
    else:
        messages.error(request, "Wallet balance field not found.")
        return redirect("adminpanel:payouts")

    if amount <= 0:
        messages.error(request, "Enter a valid payout amount.")
        return redirect("adminpanel:payouts")

    current_balance = safe_money(getattr(wallet, balance_field, 0))
    if amount > current_balance:
        messages.error(request, "Payout amount cannot be greater than current balance.")
        return redirect("adminpanel:payouts")

    Payout = get_model("payout")
    if Payout:
        create_kwargs = {}
        if has_field(Payout, "vendor") and hasattr(wallet, "vendor"):
            create_kwargs["vendor"] = wallet.vendor
        if has_field(Payout, "wallet"):
            create_kwargs["wallet"] = wallet
        if has_field(Payout, "amount"):
            create_kwargs["amount"] = amount
        if has_field(Payout, "status"):
            create_kwargs["status"] = "PENDING"
        if has_field(Payout, "created_by"):
            create_kwargs["created_by"] = request.user
        Payout.objects.create(**create_kwargs)

    setattr(wallet, balance_field, current_balance - amount)
    if hasattr(wallet, "paid_earnings"):
        wallet.paid_earnings = safe_money(wallet.paid_earnings) + amount
    wallet.save()

    messages.success(request, "Payout created successfully.")
    return redirect("adminpanel:payouts")


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC PRODUCT + ORDER API FOR REACT FRONTEND
# ═══════════════════════════════════════════════════════════════════════════════

def _product_price(product):
    try:
        if product.selling_price and product.selling_price > 0:
            return product.selling_price
    except Exception:
        pass

    return product.price or Decimal("0")


def _product_stock(product):
    try:
        if product.stock is not None:
            return product.stock
    except Exception:
        pass

    try:
        return product.quantity or 0
    except Exception:
        return 0


def product_public_row(product, request=None):
    image_url = ""

    if product.image:
        try:
            image_url = product.image.url

            if request:
                image_url = request.build_absolute_uri(image_url)
        except Exception:
            image_url = ""

    vendor_name = "PHAMON Vendor"

    if product.vendor:
        vendor_name = field(
            product.vendor,
            "business_name",
            "shop_name",
            "company_name",
            default="PHAMON Vendor",
        )

    category_name = "-"

    if product.category:
        category_name = field(product.category, "name", default="-")

    return {
        "id": product.id,
        "name": field(product, "name", "title", default=f"Product #{product.id}"),
        "category": category_name,
        "category_name": category_name,
        "brand": "",
        "price": float(_product_price(product)),
        "stock": _product_stock(product),
        "vendor": vendor_name,
        "vehicle_compatibility": field(
            product,
            "vehicle_compatibility",
            "compatibility",
            default="",
        ),
        "description": field(product, "description", default=""),
        "status": field(product, "status", "approval_status", default="PENDING"),
        "image": image_url,
    }


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
def public_products_api(request):
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    Product = get_model("product")

    if not Product:
        return JsonResponse({"products": []})

    products = Product.objects.all().order_by("-id")

    # Vendor-created products should appear on the customer Home/Products pages
    # after submission. Drafts and rejected products stay hidden.
    products = filter_status(
        products,
        Product,
        ["status", "approval_status"],
        ["LIVE", "APPROVED", "PENDING", "SUBMITTED"],
    )

    search = request.GET.get("search", "").strip()
    category = request.GET.get("category", "").strip()

    if search:
        products = products.filter(
            Q(name__icontains=search)
            | Q(title__icontains=search)
            | Q(description__icontains=search)
            | Q(vehicle_compatibility__icontains=search)
            | Q(compatibility__icontains=search)
        )

    if category and has_field(Product, "category"):
        products = products.filter(category__name__icontains=category)

    return JsonResponse({
        "products": [product_public_row(product, request) for product in products]
    })


@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
def public_product_detail_api(request, pk):
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    Product = get_model("product")

    if not Product:
        return JsonResponse({"detail": "Product model not found."}, status=404)

    product = get_object_or_404(Product, pk=pk)

    product_status = field(product, "status", "approval_status", default="PENDING")

    if product_status not in ["LIVE", "APPROVED", "PENDING", "SUBMITTED"]:
        return JsonResponse({"detail": "Product not available."}, status=404)

    return JsonResponse({
        "product": product_public_row(product, request)
    })


@csrf_exempt
@require_http_methods(["POST", "OPTIONS"])
@api_login_required
def create_order_api(request):
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    try:
        data = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"detail": "Invalid JSON data."}, status=400)

    items = data.get("items", [])

    if not items:
        return JsonResponse({"detail": "Cart is empty."}, status=400)

    Product = get_model("product")
    Order = get_model("order")

    try:
        OrderItem = apps.get_model("myapp", "OrderItem")
    except LookupError:
        return JsonResponse({"detail": "OrderItem model not found."}, status=404)

    if not Product:
        return JsonResponse({"detail": "Product model not found."}, status=404)

    if not Order:
        return JsonResponse({"detail": "Order model not found."}, status=404)

    prepared_items = []
    total_amount = Decimal("0")

    for item in items:
        product_id = item.get("id") or item.get("product_id")
        qty = item.get("qty") or item.get("quantity") or 1

        try:
            qty = int(qty)
        except Exception:
            qty = 1

        if qty < 1:
            qty = 1

        if not product_id:
            return JsonResponse({"detail": "Product id is required."}, status=400)

        product = Product.objects.filter(pk=product_id).first()

        if not product:
            return JsonResponse({
                "detail": f"Product with id {product_id} not found in backend database. Clear cart and add product again from backend products page."
            }, status=404)

        product_status = field(product, "status", "approval_status", default="PENDING")

        if product_status not in ["LIVE", "APPROVED", "PENDING", "SUBMITTED"]:
            return JsonResponse({
                "detail": f"{product.name} is not available for sale. Submit the product before checkout."
            }, status=400)

        price = product.selling_price if getattr(product, "selling_price", 0) else product.price
        stock = product.stock if product.stock is not None else product.quantity

        if stock < qty:
            return JsonResponse({
                "detail": f"{product.name} has only {stock} stock available."
            }, status=400)

        total_amount += price * qty

        prepared_items.append({
            "product": product,
            "qty": qty,
            "price": price,
        })

    # Login user only
    user = request.user

    customer_info = data.get("customer", {}) or {}
    payment_info = data.get("payment", {}) or {}
    delivery_fee_raw = data.get("delivery_fee", 0)

    try:
        delivery_fee_val = Decimal(str(delivery_fee_raw))
    except (InvalidOperation, ValueError):
        delivery_fee_val = Decimal("0")

    momo_number = (
        payment_info.get("momo") or
        payment_info.get("momo_number") or
        customer_info.get("momo") or ""
    )

    order_total = total_amount + delivery_fee_val

    with transaction.atomic():
        order = Order.objects.create(
            customer=user,
            total_amount=order_total,
            total=order_total,
            amount=order_total,
            payment_status="PENDING",
            order_status="PLACED",
            status="PLACED",
            customer_name=customer_info.get("name", ""),
            customer_phone=customer_info.get("phone", ""),
            customer_address=customer_info.get("address", ""),
            customer_city=customer_info.get("city", ""),
            payment_provider=payment_info.get("provider", ""),
            payment_momo=momo_number,
            delivery_fee=delivery_fee_val,
            order_note=data.get("note", ""),
        )

        for prepared in prepared_items:
            product = prepared["product"]
            qty = prepared["qty"]
            price = prepared["price"]

            OrderItem.objects.create(
                order=order,
                product=product,
                quantity=qty,
                price=price,
            )

            product.stock = max(0, int(product.stock or 0) - qty)
            product.quantity = max(0, int(product.quantity or 0) - qty)
            product.save()

    return JsonResponse({
        "detail": "Order created successfully.",
        "order_id": order.id,
        "total_amount": float(order.total_amount),
        "delivery_fee": float(order.delivery_fee),
        "payment_status": order.payment_status,
        "order_status": order.order_status,
        "customer_name": order.customer_name or "",
        "customer_phone": order.customer_phone or "",
        "payment_provider": order.payment_provider or "",
        "payment_momo": order.payment_momo or "",
    }, status=201)
    
    
@csrf_exempt
@require_http_methods(["GET", "OPTIONS"])
def api_payment_status(request, order_id):
    if request.method == "OPTIONS":
        return JsonResponse({"message": "OK"})

    Order = get_model("order")

    if not Order:
        return JsonResponse({"detail": "Order model not found."}, status=404)

    order = get_object_or_404(Order, pk=order_id)

    return JsonResponse({
        "order_id":        order.id,
        "payment_status":  field(order, "payment_status", default="PENDING"),
        "order_status":    field(order, "order_status", "status", default="PLACED"),
        "total_amount":    float(field(order, "total_amount", "total", "amount", default=0)),
        "delivery_fee":    float(field(order, "delivery_fee", default=0)),
        "customer_name":   field(order, "customer_name",    default=""),
        "customer_phone":  field(order, "customer_phone",   default=""),
        "customer_address":field(order, "customer_address", default=""),
        "customer_city":   field(order, "customer_city",    default=""),
        "payment_provider":field(order, "payment_provider", default=""),
        "payment_momo":    field(order, "payment_momo",     default=""),
        "order_note":      field(order, "order_note",       default=""),
        "created_at":      str(order.created_at) if order.created_at else "",
    })