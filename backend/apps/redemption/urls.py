"""Redemption routes (4.12a plan section 8.1): the participant's, the stall's and the staff's."""

from django.urls import path

from . import admin_views, operator_views, settlement_views, views

urlpatterns = [
    path("redemptions/scan", views.ScanView.as_view(), name="redemptions-scan"),
    path("redemptions", views.RedemptionsView.as_view(), name="redemptions"),
    path("redemptions/<str:ref>", views.RedemptionDetailView.as_view(), name="redemption-detail"),
    path("vendor/stall", views.StallView.as_view(), name="vendor-stall"),
    path("vendor/stall/qr.svg", views.StallQrView.as_view(), name="vendor-stall-qr"),
    path("vendor/holds", views.HoldsView.as_view(), name="vendor-holds"),
    path("vendor/redemptions/lookup", views.LookupView.as_view(), name="vendor-redemption-lookup"),
    path("vendor/redemptions/confirm", views.ConfirmView.as_view(), name="vendor-redemption-confirm"),
    path("vendor/redemptions", views.VendorRedemptionsView.as_view(), name="vendor-redemptions"),
    path("vendor/inventory", views.InventoryView.as_view(), name="vendor-inventory"),
    path("vendor/settlement", settlement_views.VendorSettlementView.as_view(), name="vendor-settlement"),
    path(
        "admin/redemption/settlement",
        settlement_views.AdminSettlementView.as_view(),
        name="admin-redemption-settlement",
    ),
    path(
        "admin/redemption/reconciliation",
        settlement_views.ReconciliationView.as_view(),
        name="admin-redemption-reconciliation",
    ),
    path(
        "admin/redemption/export/settlement",
        settlement_views.SettlementExportView.as_view(),
        name="admin-redemption-export-settlement",
    ),
    path(
        "admin/redemption/export/inventory",
        settlement_views.InventoryExportView.as_view(),
        name="admin-redemption-export-inventory",
    ),
    path("admin/vendors", admin_views.VendorsView.as_view(), name="admin-vendors"),
    path("admin/vendors/<str:ref>", admin_views.VendorView.as_view(), name="admin-vendor"),
    path("admin/vendors/<str:ref>/state", admin_views.VendorStateView.as_view(), name="admin-vendor-state"),
    path(
        "admin/vendors/<str:ref>/qr/rotate",
        admin_views.VendorQrRotateView.as_view(),
        name="admin-vendor-qr-rotate",
    ),
    path(
        "admin/vendors/<str:ref>/operators",
        operator_views.AdminVendorOperatorsView.as_view(),
        name="admin-vendor-operators",
    ),
    path(
        "admin/vendors/<str:ref>/operators/<str:operator_ref>/end",
        operator_views.AdminVendorOperatorEndView.as_view(),
        name="admin-vendor-operator-end",
    ),
    path("admin/inventory/items", admin_views.ItemsView.as_view(), name="admin-inventory-items"),
    path("admin/inventory/items/<str:ref>", admin_views.ItemView.as_view(), name="admin-inventory-item"),
    path(
        "admin/inventory/items/<str:ref>/vendors",
        admin_views.ItemVendorsView.as_view(),
        name="admin-inventory-item-vendors",
    ),
    path(
        "admin/inventory/items/<str:ref>/adjustments",
        admin_views.ItemAdjustmentsView.as_view(),
        name="admin-inventory-item-adjustments",
    ),
    path("admin/inventory/stock", admin_views.StockView.as_view(), name="admin-inventory-stock"),
]
