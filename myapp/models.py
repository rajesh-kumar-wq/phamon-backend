from decimal import Decimal

from django.conf import settings
from django.db import models


# =========================
# CATEGORY
# =========================
class Category(models.Model):
    name = models.CharField(max_length=150, unique=True)
    description = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


# =========================
# CUSTOMER PROFILE
# =========================
class CustomerProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="customer_profile",
    )

    full_name = models.CharField(max_length=200, blank=True, null=True)
    phone = models.CharField(max_length=50, blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    city = models.CharField(max_length=100, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.full_name or self.user.username


# =========================
# VENDOR / KYC
# =========================
class Vendor(models.Model):
    KYC_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("SUBMITTED", "Submitted"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="vendor_profile",
        null=True,
        blank=True,
    )

    business_name = models.CharField(max_length=200)
    shop_name = models.CharField(max_length=200, blank=True, null=True)
    company_name = models.CharField(max_length=200, blank=True, null=True)

    phone = models.CharField(max_length=30, blank=True, null=True)
    mobile = models.CharField(max_length=30, blank=True, null=True)
    contact_number = models.CharField(max_length=30, blank=True, null=True)

    user_email = models.EmailField(blank=True, null=True)
    email = models.EmailField(blank=True, null=True)

    mobile_money_number = models.CharField(max_length=50, blank=True, null=True)
    momo_number = models.CharField(max_length=50, blank=True, null=True)
    payment_number = models.CharField(max_length=50, blank=True, null=True)

    national_id_document = models.FileField(
        upload_to="vendor_docs/national_ids/",
        blank=True,
        null=True,
    )
    business_registration_document = models.FileField(
        upload_to="vendor_docs/business_registration/",
        blank=True,
        null=True,
    )

    kyc_status = models.CharField(
        max_length=20,
        choices=KYC_STATUS_CHOICES,
        default="PENDING",
    )
    status = models.CharField(
        max_length=20,
        choices=KYC_STATUS_CHOICES,
        default="PENDING",
    )

    admin_remarks = models.TextField(blank=True, null=True)
    remarks = models.TextField(blank=True, null=True)
    rejection_reason = models.TextField(blank=True, null=True)

    submitted_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.business_name


# =========================
# PRODUCT
# =========================
class Product(models.Model):
    PRODUCT_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("SUBMITTED", "Submitted"),
        ("LIVE", "Live"),
        ("REJECTED", "Rejected"),
    ]

    vendor = models.ForeignKey(
        Vendor,
        on_delete=models.CASCADE,
        related_name="products",
        null=True,
        blank=True,
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        related_name="products",
        null=True,
        blank=True,
    )

    name = models.CharField(max_length=200)
    title = models.CharField(max_length=200, blank=True, null=True)

    description = models.TextField(blank=True, null=True)

    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    stock = models.PositiveIntegerField(default=0)
    quantity = models.PositiveIntegerField(default=0)

    vehicle_compatibility = models.CharField(max_length=255, blank=True, null=True)
    compatibility = models.CharField(max_length=255, blank=True, null=True)

    image = models.ImageField(upload_to="products/", blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=PRODUCT_STATUS_CHOICES,
        default="PENDING",
    )
    approval_status = models.CharField(
        max_length=20,
        choices=PRODUCT_STATUS_CHOICES,
        default="PENDING",
    )

    rejection_reason = models.TextField(blank=True, null=True)
    admin_remarks = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.name


# =========================
# ORDER
# =========================
class Order(models.Model):
    ORDER_STATUS_CHOICES = [
        ("PLACED", "Placed"),
        ("PAID", "Paid"),
        ("PACKED", "Packed"),
        ("SHIPPED", "Shipped"),
        ("DELIVERED", "Delivered"),
        ("CANCELLED", "Cancelled"),
    ]

    PAYMENT_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("PAID", "Paid"),
        ("FAILED", "Failed"),
    ]

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="orders",
        null=True,
        blank=True,
    )

    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    payment_status = models.CharField(
        max_length=20,
        choices=PAYMENT_STATUS_CHOICES,
        default="PENDING",
    )

    order_status = models.CharField(
        max_length=20,
        choices=ORDER_STATUS_CHOICES,
        default="PLACED",
    )

    status = models.CharField(
        max_length=20,
        choices=ORDER_STATUS_CHOICES,
        default="PLACED",
    )

    courier = models.CharField(max_length=150, blank=True, null=True)
    shipping_partner = models.CharField(max_length=150, blank=True, null=True)

    tracking_number = models.CharField(max_length=150, blank=True, null=True)
    tracking_id = models.CharField(max_length=150, blank=True, null=True)

    customer_name = models.CharField(max_length=200, blank=True, null=True)
    customer_phone = models.CharField(max_length=50, blank=True, null=True)
    customer_address = models.TextField(blank=True, null=True)
    customer_city = models.CharField(max_length=100, blank=True, null=True)

    payment_provider = models.CharField(max_length=100, blank=True, null=True)
    payment_momo = models.CharField(max_length=50, blank=True, null=True)

    delivery_fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    order_note = models.TextField(blank=True, null=True)

    ordered_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Order #{self.id}"


# =========================
# ORDER ITEM
# =========================
class OrderItem(models.Model):
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )

    quantity = models.PositiveIntegerField(default=1)
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    def __str__(self):
        return f"Order #{self.order_id} Item"


# =========================
# REFUND / RETURN REQUEST
# =========================
class RefundRequest(models.Model):
    REFUND_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("OPEN", "Open"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    ]

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="refund_requests",
        null=True,
        blank=True,
    )

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="refund_requests",
        null=True,
        blank=True,
    )

    reason = models.CharField(max_length=255, blank=True, null=True)
    comment = models.TextField(blank=True, null=True)
    description = models.TextField(blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=REFUND_STATUS_CHOICES,
        default="PENDING",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Refund Request #{self.id}"


# =========================
# SMART TRADE
# =========================
class TradeListing(models.Model):
    TRADE_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("LIVE", "Live"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
        ("CANCELLED", "Cancelled"),
    ]

    seller = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="trade_listings",
        null=True,
        blank=True,
    )

    title = models.CharField(max_length=200)
    name = models.CharField(max_length=200, blank=True, null=True)

    description = models.TextField(blank=True, null=True)

    price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    expected_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    image = models.ImageField(upload_to="trade/", blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=TRADE_STATUS_CHOICES,
        default="PENDING",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.title


# =========================
# WALLET
# =========================
class Wallet(models.Model):
    vendor = models.OneToOneField(
        Vendor,
        on_delete=models.CASCADE,
        related_name="wallet",
        null=True,
        blank=True,
    )

    current_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    pending_earnings = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    paid_earnings = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        if self.vendor:
            return f"{self.vendor.business_name} Wallet"
        return f"Wallet #{self.id}"


# =========================
# PAYOUT
# =========================
class Payout(models.Model):
    PAYOUT_STATUS_CHOICES = [
        ("PENDING", "Pending"),
        ("PROCESSING", "Processing"),
        ("PAID", "Paid"),
        ("FAILED", "Failed"),
    ]

    vendor = models.ForeignKey(
        Vendor,
        on_delete=models.SET_NULL,
        related_name="payouts",
        null=True,
        blank=True,
    )

    wallet = models.ForeignKey(
        Wallet,
        on_delete=models.SET_NULL,
        related_name="payouts",
        null=True,
        blank=True,
    )

    amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    status = models.CharField(
        max_length=20,
        choices=PAYOUT_STATUS_CHOICES,
        default="PENDING",
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name="created_payouts",
        null=True,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"Payout #{self.id} - {self.amount}"